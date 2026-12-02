import json

import pytest
from test_analysis_jobs import runtime  # noqa: F401
from test_source import FakeSourceAPI

from portfolio_agent.change_impact import ChangeImpact, compare_reports
from portfolio_agent.cli import main
from portfolio_agent.config import GenerationConfig
from portfolio_agent.content_models import DraftSource
from portfolio_agent.feedback import FeedbackMemory, Preference
from portfolio_agent.generation import QUESTIONS, GenerationError, build_request, generate_preview
from portfolio_agent.generation_jobs import GenerationJobs
from portfolio_agent.models import TaskState
from portfolio_agent.providers import configured_provider
from portfolio_agent.refinement import SelectionReplay
from portfolio_agent.source import GitHubAnalyzer


def report(files, *, sha="a", **options):
    api = FakeSourceAPI(files)
    api.commit_sha = sha * 40
    return GitHubAnalyzer(api, **options).inspect("owner/project")


def compare(files, updated, targets=("card", "case_study"), **options):
    return compare_reports(report(files), report(updated, sha="b"), targets, **options)


def test_documentation_typo_does_not_schedule_rebuild():
    result = compare({"README.md": b"# Ttile\n"}, {"README.md": b"# Title\n"})
    assert result["classification"] == "documentation_only"
    assert result["changed_files"] == ("README.md",) and not result["affected_targets"]
    assert result["preserve_visual_identity"] and not result["redesign_requested"]


def test_dependency_change_is_conservative_without_an_approved_summary():
    result = compare(
        {"pyproject.toml": b'[project]\ndependencies=["numpy"]\n'},
        {"pyproject.toml": b'[project]\ndependencies=["pandas"]\n'},
    )
    assert result["classification"] == "technical_change"
    assert result["affected_targets"] == ("card", "case_study")
    assert result["sections"] == ("summary", "technical_stack")
    card = compare(
        {"pyproject.toml": b'[project]\ndependencies=["numpy"]\n'},
        {"pyproject.toml": b'[project]\ndependencies=["pandas"]\n'},
        ("card",),
    )
    assert card["affected_targets"] == ("card",)
    case = compare(
        {"pyproject.toml": b'[project]\ndependencies=["numpy"]\n'},
        {"pyproject.toml": b'[project]\ndependencies=["pandas"]\n'},
        ("case_study",),
    )
    assert case["affected_targets"] == ("case_study",)


def test_new_language_affects_summary_and_both_targets():
    result = compare({"a.py": b"x=1\n"}, {"a.py": b"x=1\n", "b.js": b"const x=1;"})
    assert result["affected_targets"] == ("card", "case_study")
    assert "summary" in result["sections"]


def test_approved_baseline_identifies_which_summary_is_actually_affected():
    files = {"pyproject.toml": b'[project]\ndependencies=["numpy"]\n', "a.py": b"x=1\n"}
    old = report(files)
    new = report({**files, "pyproject.toml": b'[project]\ndependencies=["pandas"]\n'}, sha="b")
    config = GenerationConfig()
    source = DraftSource(
        kind="analysis_file",
        repository=old.repository,
        report_sha256="0" * 64,
        analysis_input_sha256=old.input_sha256,
        targets=("card", "case_study"),
    )
    provider = configured_provider(config)
    baseline = generate_preview(old, source, config)
    result = compare_reports(old, new, ("card", "case_study"), baseline=baseline)
    assert result["affected_targets"] == ("case_study",)
    assert result["sections"] == ("technical_stack",)
    request = build_request(old, source, config, provider)
    dependency = next(f.id for f in request.facts if f.kind == "dependency")
    raw = json.dumps(
        {
            "schema_version": 1,
            "request_sha256": request.request_sha256,
            "summary_fact_ids": [dependency],
            "sections": [],
            "clarification_fields": list(QUESTIONS),
        }
    )
    # Valid historical output can disregard the decoding schema while remaining grounded.
    unusual = generate_preview(old, source, config, SelectionReplay(provider.identity, raw))
    result = compare_reports(old, new, ("card", "case_study"), baseline=unusual)
    assert result["affected_targets"] == ("card", "case_study")
    assert "summary" in result["sections"]


def test_structure_change_is_bounded_static_evidence():
    result = compare({"a.py": b"def old():\n pass\n"}, {"a.py": b"def new():\n pass\n"})
    assert result["classification"] == "structure_change"
    assert result["affected_targets"] == ("card", "case_study")
    assert result["sections"] == ("structure", "summary")


def test_same_words_with_changed_citations_refresh_evidence():
    result = compare({"a.py": b"def foo():\n return 1\n"}, {"a.py": b"def foo():\n return 2\n"})
    assert result["classification"] == "evidence_refresh"
    assert result["sections"] == ("evidence", "summary")


def test_identical_tree_at_new_commit_does_not_rebuild():
    result = compare({"a.py": b"x=1\n"}, {"a.py": b"x=1\n"})
    assert result["classification"] == "no_portfolio_change"
    assert not result["affected_targets"]


def test_uninspected_blob_changes_are_not_suppressed():
    result = compare({"a.py": b"\xffx"}, {"a.py": b"\xffy"})
    assert result["classification"] == "coverage_changed"
    assert result["uninspected_changes"] == ("a.py",)
    assert result["affected_targets"] == ("card", "case_study")


def test_excluded_changes_are_not_claimed_as_fully_inspected():
    result = compare(
        {"a.py": b"x=1", "picture.png": b"old"}, {"a.py": b"x=1", "picture.png": b"new"}
    )
    assert result["classification"] == "coverage_changed"
    assert result["affected_targets"] == ("card", "case_study")


def test_explicit_redesign_is_scoped():
    result = compare({"a.py": b"x=1"}, {"a.py": b"x=1"}, ("card",), redesign=True)
    assert result["classification"] == "requested_redesign"
    assert result["affected_targets"] == ("card",)
    assert not result["preserve_visual_identity"]


def test_repository_identity_cannot_be_changed():
    a = report({"a.py": b"x=1"})
    b = a.model_copy(update={"source": a.source.model_copy(update={"repository_id": 43})})
    with pytest.raises(GenerationError, match="repository_mismatch"):
        compare_reports(a, b, ("card",))


@pytest.fixture
def approved(runtime):  # noqa: F811
    config, jobs, scheduler, runner, task, api, backend = runtime
    scheduler.decide(task.id, "ready")
    runner.run()
    scheduler.decide(task.id, "approve")
    runner.run()
    return runtime


def test_only_approved_analysis_can_drive_impact(runtime):  # noqa: F811
    config, _, _, runner, task, _, _ = runtime
    service = ChangeImpact(config, runner.checkpoints.database, runner.artifacts)
    with pytest.raises(GenerationError, match="requires_approved_analysis"):
        service.plan(task.id, task.id, ("card",))


def test_scoped_enqueue_is_idempotent_and_preserves_review_gates(approved):
    config, _, scheduler, runner, task, _, _ = approved
    service = ChangeImpact(config, scheduler.store.database, runner.artifacts)
    no_change = service.plan(task.id, task.id, ("card",))
    assert not service.enqueue(task.id, task.id, ("card",), no_change.sha256)["queued"]
    plan = service.plan(task.id, task.id, ("card",), redesign=True)
    first = service.enqueue(task.id, task.id, ("card",), plan.sha256, redesign=True)
    assert first == service.enqueue(task.id, task.id, ("card",), plan.sha256, redesign=True)
    generation = GenerationJobs(config, scheduler.store.database, runner.artifacts)
    queued = generation.task(first["task_id"])
    assert queued.state == TaskState.QUEUED and queued.generation_job.targets == ("card",)
    assert runner.run() == 0
    assert generation.task(queued.id).reviewed_draft_sha256 is None
    assert not first["publication_authorized"]
    with pytest.raises(GenerationError, match="scope_mismatch"):
        service.plan(task.id, task.id, ("case_study",))


def test_memory_changes_invalidate_plan_before_enqueue(approved):
    config, _, scheduler, runner, task, _, _ = approved
    service = ChangeImpact(config, scheduler.store.database, runner.artifacts)
    plan = service.plan(task.id, task.id, ("card",), redesign=True)
    memory = FeedbackMemory(config, scheduler.store.database)
    memory.record(
        Preference(category="visual", key="mood", disposition="avoid", value="Flat art"),
        memory.history()["revision"],
        apply=True,
    )
    with pytest.raises(GenerationError, match="impact_plan_changed"):
        service.enqueue(task.id, task.id, ("card",), plan.sha256, redesign=True)
    assert len(scheduler.snapshot().tasks) == 1


def test_feedback_racing_enqueue_is_checked_in_transaction(approved, monkeypatch):
    config, _, scheduler, runner, task, _, _ = approved
    service = ChangeImpact(config, scheduler.store.database, runner.artifacts)
    plan = service.plan(task.id, task.id, ("card",), redesign=True)
    memory = FeedbackMemory(config, scheduler.store.database)

    def concurrent_feedback(_):
        memory.record(
            Preference(category="visual", key="mood", disposition="prefer", value="Dramatic"),
            memory.history()["revision"],
            apply=True,
        )

    monkeypatch.setattr(GenerationJobs, "_backup", concurrent_feedback)
    with pytest.raises(GenerationError, match="impact_memory_changed"):
        service.enqueue(task.id, task.id, ("card",), plan.sha256, redesign=True)
    assert len(scheduler.snapshot().tasks) == 1


def test_generation_policy_is_bound_to_plan(approved):
    config, _, scheduler, runner, task, _, _ = approved
    service = ChangeImpact(config, scheduler.store.database, runner.artifacts)
    plan = service.plan(task.id, task.id, ("card",), redesign=True)
    changed = config.model_copy(
        update={"generation": config.generation.model_copy(update={"max_claims": 10})}
    )
    changed_service = ChangeImpact(changed, scheduler.store.database, runner.artifacts)
    with pytest.raises(GenerationError, match="impact_plan_changed"):
        changed_service.enqueue(task.id, task.id, ("card",), plan.sha256, redesign=True)


def test_cli_plan_matches_service_and_leaves_state_unchanged(approved, capsys):
    config, _, scheduler, runner, task, _, backend = approved
    if backend:
        pytest.skip("CLI shared storage has separate connector coverage")
    before = scheduler.snapshot()
    assert (
        main(
            [
                "--state",
                str(config.state_path),
                "plan-update",
                task.id,
                task.id,
                "--targets",
                "card",
            ]
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    service = ChangeImpact(config, scheduler.store.database, runner.artifacts)
    assert result["plan_sha256"] == service.plan(task.id, task.id, ("card",)).sha256
    assert scheduler.snapshot() == before
