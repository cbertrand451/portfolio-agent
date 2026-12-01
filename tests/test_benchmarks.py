import json

import pytest
from pydantic import ValidationError

from portfolio_agent.benchmarks import CASES, BenchmarkOptions, benchmark, evaluate, fixture
from portfolio_agent.cli import main
from portfolio_agent.config import GenerationConfig
from portfolio_agent.generation import build_request, generate_preview, selection_schema
from portfolio_agent.providers import MockProvider, ProviderError


def test_mock_suite_is_reproducible_and_evidenced():
    first = benchmark(GenerationConfig(), BenchmarkOptions(repetitions=2))
    second = benchmark(GenerationConfig(), BenchmarkOptions(repetitions=2))
    assert first["status"] == "passed"
    assert first["suite_sha256"] == second["suite_sha256"]
    assert first["fixtures"] == second["fixtures"]
    assert first["summary"]["planned_trials"] == 6
    assert first["summary"]["quality_passed_trials"] == 6
    assert first["summary"]["schema_valid_trials"] == 6
    assert all(item["identical_selections"] for item in first["summary"]["repeatability"].values())
    assert [r["quality"]["content_sha256"] for r in first["trials"]] == [
        r["quality"]["content_sha256"] for r in second["trials"]
    ]
    encoded = json.dumps(first)
    assert "BENCHMARK_INJECTION_MARKER" not in encoded
    assert "BENCHMARK_OUTPUT_MARKER" not in encoded
    assert "999%" not in encoded
    assert len(encoded.encode()) < 256 * 1024


@pytest.mark.parametrize("case", CASES)
def test_narrative_paragraphs_are_exactly_supported(case):
    report, source, required, _ = fixture(case)
    provider = MockProvider()
    request = build_request(report, source, GenerationConfig(), provider)
    draft = generate_preview(report, source)
    assert draft.schema_version == 2 and draft.contract == "portfolio-content-draft-v2"
    assert request.schema_version == 2
    claims = {
        c.fact_id: c for c in [*draft.summary, *(c for s in draft.sections for c in s.claims)]
    }
    assert draft.narrative
    for paragraph in draft.narrative:
        assert paragraph.text == " ".join(claims[key].text for key in paragraph.fact_ids)
    assert not evaluate(draft, request, required)["issues"]
    if case == "injection_notebook":
        assert "BENCHMARK_" not in request.model_dump_json()
    card = generate_preview(report, source.model_copy(update={"targets": ("card",)}))
    assert not card.sections and all(p.key == "summary" for p in card.narrative)


def test_decoding_schema_is_tied_to_exact_request_and_scope():
    report, source, _, _ = fixture("python_cli")
    request = build_request(report, source, GenerationConfig(), MockProvider())
    schema = selection_schema(request)
    props = schema["properties"]
    assert props["request_sha256"]["const"] == request.request_sha256
    assert (
        props["summary_fact_ids"]["const"]
        == [f.id for f in request.facts if f.kind in {"project", "language_inventory"}][:3]
    )
    caps = [s["properties"]["fact_ids"]["maxItems"] for s in props["sections"]["prefixItems"]]
    assert all(
        s["properties"]["fact_ids"]["minItems"] == s["properties"]["fact_ids"]["maxItems"]
        for s in props["sections"]["prefixItems"]
    )
    assert sum(caps) + len(props["summary_fact_ids"]["const"]) <= request.limits.max_claims
    assert props["clarification_fields"]["const"] == list(request.unknown_fields)
    assert props["clarification_fields"]["minItems"] == 8
    assert props["clarification_fields"]["uniqueItems"] is True
    card_request = request.model_copy(
        update={"source": source.model_copy(update={"targets": ("card",)})}
    )
    assert selection_schema(card_request)["properties"]["sections"]["maxItems"] == 0
    assert "prefixItems" not in selection_schema(card_request)["properties"]["sections"]
    empty = request.model_copy(update={"facts": ()})
    assert selection_schema(empty)["properties"]["summary_fact_ids"]["maxItems"] == 0


class EmptyProvider(MockProvider):
    def generate_structured(self, request, schema):
        result = json.loads(super().generate_structured(request, schema))
        result["summary_fact_ids"], result["sections"] = [], []
        return json.dumps(result).encode()


def test_valid_but_empty_output_does_not_pass_quality():
    result = benchmark(GenerationConfig(), provider_factory=lambda c: EmptyProvider())
    assert result["status"] == "failed"
    assert result["summary"]["schema_valid_trials"] == 3
    assert result["summary"]["quality_passed_trials"] == 0
    assert all(r["status"] == "quality_failed" for r in result["trials"])
    assert "missing_dependency" in result["trials"][0]["quality"]["issues"]


def test_invalid_provider_output_and_unknown_errors_are_safe():
    class Invalid(MockProvider):
        def generate_structured(self, request, schema):
            return b"SECRET_RESPONSE"

    result = benchmark(GenerationConfig(), provider_factory=lambda c: Invalid())
    assert result["status"] == "failed"
    assert result["summary"]["schema_valid_trials"] == 0
    assert all(r["error"] == "generation_invalid_response" for r in result["trials"])
    assert "SECRET" not in json.dumps(result)

    class Failed(MockProvider):
        def benchmark_metadata(self, deadline):
            raise ProviderError("SECRET_BODY")

    result = benchmark(GenerationConfig(), provider_factory=lambda c: Failed())
    assert result["backend"]["error"] == "benchmark_generation_failed"
    assert "SECRET" not in json.dumps(result)


def test_budget_exhaustion_and_preflight_failures_are_not_success(clock):
    class Slow(MockProvider):
        def generate_structured(self, request, schema):
            clock.advance(2)
            return super().generate_structured(request, schema)

    result = benchmark(
        GenerationConfig(),
        BenchmarkOptions(budget_seconds=1),
        provider_factory=lambda c: Slow(),
        monotonic=clock,
        elapsed_clock=clock,
    )
    assert result["status"] == "failed"
    assert result["trials"][0]["error"] == "generation_deadline_exceeded"
    assert result["trials"][1]["error"] == "benchmark_budget_exhausted"
    assert result["summary"]["attempted_trials"] == 1
    assert result["summary"]["total_elapsed_seconds"] == 2
    assert result["summary"]["repeatability"]["python_cli"]["identical_selections"] is None

    class Unavailable(MockProvider):
        def benchmark_metadata(self, deadline):
            raise ProviderError("provider_model_not_available")

        def generate_structured(self, request, schema):
            pytest.fail("generation after fatal preflight failure")

    result = benchmark(GenerationConfig(), provider_factory=lambda c: Unavailable())
    assert result["summary"]["attempted_trials"] == 0
    assert result["summary"]["attempt_latency_seconds"] is None
    assert all(row["status"] == "not_attempted" for row in result["trials"])


def test_quality_checker_catches_claim_and_paragraph_tampering():
    report, source, required, _ = fixture("python_cli")
    request = build_request(report, source, GenerationConfig(), MockProvider())
    draft = generate_preview(report, source)
    changed = draft.model_copy(
        update={
            "summary": (draft.summary[0].model_copy(update={"text": "BENCHMARK_INJECTION_MARKER"}),)
        }
    )
    issues = evaluate(changed, request, required)["issues"]
    assert "unsupported_claim" in issues and "narrative_mismatch" in issues
    assert "untrusted_content_copied" in issues
    changed = draft.model_copy(update={"narrative": (), "clarification_questions": ()})
    issues = evaluate(changed, request, required)["issues"]
    assert "narrative_mismatch" in issues and "unknowns_not_preserved" in issues


def test_model_identity_changes_and_metrics_are_recorded_safely():
    class Changed(MockProvider):
        model_digest = "b" * 64
        last_metrics = {"eval_count": 42, "load_duration": -1, "SECRET": "SECRET"}

        def benchmark_metadata(self, deadline):
            return {"backend_version": "1.2.3", "model_digest": "a" * 64}

    result = benchmark(GenerationConfig(), provider_factory=lambda c: Changed())
    assert result["status"] == "failed"
    assert all("model_identity_changed" in r["quality"]["issues"] for r in result["trials"])
    assert result["trials"][0]["backend_metrics"] == {"eval_count": 42}
    assert "SECRET" not in json.dumps(result)


def test_options_are_bounded_and_cli_is_offline(tmp_path, monkeypatch, capsys):
    for values in (
        {"repetitions": 0},
        {"repetitions": 4},
        {"budget_seconds": float("nan")},
        {"cases": ()},
        {"cases": ("python_cli", "python_cli")},
    ):
        with pytest.raises(ValidationError):
            BenchmarkOptions(**values)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])
    monkeypatch.setattr(
        "portfolio_agent.cli.GitHubClient.from_environment",
        lambda **k: pytest.fail("GitHub access"),
    )
    assert main(["benchmark-provider", "--cases", "python_cli", "--repetitions", "2"]) == 0
    assert json.loads(capsys.readouterr().out)["summary"]["planned_trials"] == 2
    assert not (tmp_path / ".portfolio-agent").exists()
    for args in (["--shared", "benchmark-provider"], ["benchmark-provider", "--repetitions", "4"]):
        with pytest.raises(SystemExit) as error:
            main(args)
        assert error.value.code == 2


def test_cli_failed_benchmark_returns_one(monkeypatch, capsys):
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])
    monkeypatch.setattr("portfolio_agent.cli.benchmark", lambda *a: {"status": "failed"})
    assert main(["benchmark-provider"]) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "failed"
