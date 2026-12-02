import hashlib

import pytest
from test_analysis_jobs import runtime  # noqa: F401
from test_generation_jobs import generation  # noqa: F401
from test_source import FakeSourceAPI

from portfolio_agent.config import GenerationConfig
from portfolio_agent.content_models import DraftSource
from portfolio_agent.content_quality import content_quality
from portfolio_agent.generation import GenerationError, generate_preview
from portfolio_agent.generation_jobs import read_draft, validate_draft
from portfolio_agent.job_models import GenerationJob
from portfolio_agent.models import Snapshot, TaskState
from portfolio_agent.providers import configured_provider
from portfolio_agent.refinement import SelectionReplay, compile_selection
from portfolio_agent.source import GitHubAnalyzer


def source_report(files, sha="a"):
    api = FakeSourceAPI(files)
    api.commit_sha = sha * 40
    report = GitHubAnalyzer(api).inspect("owner/project")
    source = DraftSource(
        kind="analysis_file",
        repository=report.repository,
        report_sha256=hashlib.sha256(report.encode().encode()).hexdigest(),
        analysis_input_sha256=report.input_sha256,
        targets=("card", "case_study"),
    )
    return report, source


def test_only_changed_section_refreshes_and_other_text_is_preserved():
    old_files = {
        "pyproject.toml": b'[project]\nname="demo"\ndependencies=["numpy"]\n',
        "a.py": b"def main():\n return 1\n",
    }
    old_report, old_source = source_report(old_files)
    config = GenerationConfig()
    old = generate_preview(old_report, old_source, config)
    new_files = {
        **old_files,
        "pyproject.toml": b'[project]\nname="demo"\ndependencies=["pandas"]\n',
    }
    new_report, new_source = source_report(new_files, "b")
    selection = compile_selection(new_report, new_source, config, old, ("technical_stack",))
    updated = generate_preview(
        new_report,
        new_source,
        config,
        SelectionReplay(configured_provider(config).identity, selection),
    )
    old_text = {p.key: p.text for p in old.narrative}
    new_text = {p.key: p.text for p in updated.narrative}
    assert new_text["technical_stack"] != old_text["technical_stack"]
    assert "pandas" in new_text["technical_stack"] and "numpy" not in new_text["technical_stack"]
    assert all(new_text[k] == v for k, v in old_text.items() if k != "technical_stack")
    assert updated.summary[0].evidence != old.summary[0].evidence
    assert updated.source == new_source and updated.status == "unreviewed_preview"


def test_missing_unchanged_claim_requires_wider_scope():
    old_report, old_source = source_report({"a.py": b"def foo():\n pass\n"})
    old = generate_preview(old_report, old_source)
    new_report, new_source = source_report({"a.py": b"def bar():\n pass\n"}, "b")
    with pytest.raises(GenerationError, match="widen_scope"):
        compile_selection(new_report, new_source, GenerationConfig(), old, ("technical_stack",))


def test_refinement_rejects_model_provider_before_inference():
    old_report, old_source = source_report({"a.py": b"x=1"})
    old = generate_preview(old_report, old_source)
    with pytest.raises(GenerationError, match="requires_mock_provider"):
        compile_selection(
            old_report,
            old_source,
            GenerationConfig(provider="ollama", model="x"),
            old,
            ("summary",),
        )


def test_refinement_pipeline_is_durable_reviewed_and_legacy_compatible(generation):  # noqa: F811
    config, scheduler, runner, parent, service, task, _ = generation
    legacy = task.generation_job.model_dump(mode="json")
    assert "refinement" not in legacy
    assert GenerationJob.model_validate(legacy).model_dump(mode="json") == legacy
    scheduler.decide(task.id, "ready")
    runner.run()
    service.approve(task.id, service.report(task.id)["draft_sha256"])
    runner.run()
    baseline = service.task(task.id)
    assert baseline.state == TaskState.COMPLETED
    refreshed = service.enqueue(
        parent.id,
        "refinement",
        targets=("card",),
        baseline_task_id=task.id,
        refinement_sections=(),
        impact_sha256="a" * 64,
    )
    assert refreshed.generation_job.contract == "portfolio-generation-job-v2"
    assert (
        refreshed.generation_job.refinement.baseline_draft_sha256 == baseline.reviewed_draft_sha256
    )
    assert runner.run() == 0
    scheduler.decide(refreshed.id, "ready")
    assert runner.run() == 2
    result = service.report(refreshed.id)
    assert result["review_state"] == "awaiting_content_review"
    current = service.task(refreshed.id)
    draft = read_draft(current, scheduler.store.database, runner.artifacts).draft
    report = runner.generation_report
    validate_draft(current, report, draft)
    from portfolio_agent.generation_jobs import DraftResultError

    with pytest.raises(DraftResultError, match="refinement_mismatch"):
        validate_draft(current, report, draft.model_copy(update={"summary": ()}))
    quality = content_quality(current.id, config, scheduler.store.database, runner.artifacts)
    assert quality["claim_count"] > 0 and quality["evidence_selection_score"] == 100
    assert not quality["publication_authorized"] and quality["issues"] == []
    assert quality["scope"] == "bounded_evidence_selection_only"
    service.approve(current.id, result["draft_sha256"])
    assert runner.run() == 1 and service.task(current.id).state == TaskState.COMPLETED
    snapshot = scheduler.snapshot()
    restored = Snapshot.model_validate_json(snapshot.model_dump_json())
    assert restored == snapshot and service.task(baseline.id) == baseline


def test_impact_plan_can_bind_approved_baseline(generation):  # noqa: F811
    from portfolio_agent.change_impact import ChangeImpact

    config, scheduler, runner, parent, service, task, _ = generation
    scheduler.decide(task.id, "ready")
    runner.run()
    service.approve(task.id, service.report(task.id)["draft_sha256"])
    runner.run()
    impact = ChangeImpact(config, scheduler.store.database, runner.artifacts)
    plan = impact.plan(parent.id, parent.id, ("card",), baseline_task_id=task.id, redesign=True)
    assert plan.baseline_draft_sha256 == service.task(task.id).reviewed_draft_sha256
    result = impact.enqueue(
        parent.id, parent.id, ("card",), plan.sha256, baseline_task_id=task.id, redesign=True
    )
    assert service.task(result["task_id"]).generation_job.refinement.impact_sha256 == plan.sha256
    with pytest.raises(GenerationError, match="impact_plan_changed"):
        impact.enqueue(parent.id, parent.id, ("card",), plan.sha256, redesign=True)
