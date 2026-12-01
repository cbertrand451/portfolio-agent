import json
import sqlite3
import time
from dataclasses import replace

import pytest
from pydantic import ValidationError
from test_analysis_jobs import runtime  # noqa: F401

from portfolio_agent.artifacts import ArtifactError, StageArtifact
from portfolio_agent.cli import main
from portfolio_agent.config import GenerationConfig
from portfolio_agent.execution import BoundedRunner
from portfolio_agent.generation import GenerationError
from portfolio_agent.generation_jobs import (
    DRAFT_POINTER,
    DraftResultError,
    GenerationJobs,
    GenerationWorker,
    generation_source,
    persist_draft,
    read_draft,
)
from portfolio_agent.models import Snapshot, TaskState
from portfolio_agent.outbox import read_queue
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.shared import SnapshotCommitUncertain
from portfolio_agent.worker import StageResult, stage_input_hash


@pytest.fixture(autouse=True)
def isolated_logging(monkeypatch):
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])


@pytest.fixture
def generation(runtime):  # noqa: F811
    config, _, scheduler, runner, parent, _, backend = runtime
    scheduler.decide(parent.id, "ready")
    runner.run()
    scheduler.decide(parent.id, "approve")
    runner.run()
    service = GenerationJobs(config, scheduler.store.database, runner.artifacts)
    task = service.enqueue(parent.id, "generation-v1")
    return config, scheduler, runner, parent, service, task, backend


def test_durable_draft_requires_separate_digest_bound_review(generation):
    config, scheduler, runner, parent, service, task, backend = generation
    snapshot = scheduler.snapshot()
    assert snapshot.schema_version == 3 and task.state == TaskState.QUEUED
    assert task.stages == ["generate", "approval"] and task.generation_job.targets == ("card",)
    assert runner.run() == 0
    scheduler.decide(task.id, "ready")
    assert runner.run() == 2
    current = service.task(task.id)
    assert current.state == TaskState.WAITING_FOR_USER and current.checkpoint == 2
    report = service.report(task.id)
    assert report["review_state"] == "awaiting_content_review"
    assert report["draft"]["source"]["task_id"] == parent.id
    assert report["draft"]["sections"] == []
    assert report["draft"]["provider"]["kind"] == "mock"
    assert len(json.dumps(current.outputs)) < 150
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    assert service.report(task.id) == report
    assert scheduler.snapshot().model_dump_json() == before
    if backend:
        assert backend.saves == saves
    with pytest.raises(ValueError, match="explicit digest-bound"):
        scheduler.decide(task.id, "approve")
    with pytest.raises(GenerationError, match="digest_mismatch"):
        service.approve(task.id, "0" * 64)
    with scheduler.store.database.transaction(readonly=True) as db:
        wakeup = read_queue(db).generation
    service.approve(task.id, report["draft_sha256"])
    assert service.task(task.id).reviewed_draft_sha256 == report["draft_sha256"]
    with scheduler.store.database.transaction(readonly=True) as db:
        assert read_queue(db).generation > wakeup
    assert service.report(task.id)["review_state"] == "approved"
    assert runner.run() == 1
    assert service.task(task.id).state == TaskState.COMPLETED
    assert service.report(task.id)["draft"] == report["draft"]
    assert service.task(parent.id).state == TaskState.COMPLETED
    assert any(
        e.event == "content_approved" for e in scheduler.snapshot().audit if e.task_id == task.id
    )
    if not backend:
        backups = list(config.state_path.parent.glob("*.before-generation-jobs-*.sqlite3"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as db:
            old = Snapshot.model_validate_json(
                db.execute("SELECT payload FROM state").fetchone()[0]
            )
        assert old.schema_version == 2 and task.id not in old.tasks


def test_only_approved_real_analysis_can_be_enqueued(runtime):  # noqa: F811
    config, _, scheduler, runner, parent, _, _ = runtime
    service = GenerationJobs(config, scheduler.store.database, runner.artifacts)
    with pytest.raises(GenerationError, match="analysis_not_approved"):
        service.enqueue(parent.id, "bad")
    scheduler.decide(parent.id, "ready")
    runner.run()
    with pytest.raises(GenerationError, match="analysis_not_approved"):
        service.enqueue(parent.id, "bad")
    legacy = scheduler.enqueue("owner/legacy", "simulated")
    with pytest.raises(GenerationError, match="analysis_not_approved"):
        service.enqueue(legacy.id, "bad")
    assert scheduler.snapshot().schema_version == 2


def test_scope_policy_idempotency_and_legacy_compatibility(generation):
    _, scheduler, runner, parent, service, task, _ = generation
    assert service.enqueue(parent.id, "generation-v1") == task
    for targets in (("case_study",), ("card", "card"), ()):
        with pytest.raises(GenerationError, match="scope_mismatch"):
            service.enqueue(parent.id, "bad", targets=targets)
    with pytest.raises(ValueError, match="idempotency"):
        service.enqueue(parent.id, "generation-v1", priority=2)
    scheduler.decide(task.id, "ready")
    changed = scheduler.config.model_copy(
        update={
            "generation": GenerationConfig(provider="ollama", model="not-installed"),
        }
    )
    frozen_scheduler = Scheduler(scheduler.store, changed, scheduler.clock)
    assert BoundedRunner(frozen_scheduler, runner.checkpoints, runner.artifacts).run() == 2
    assert service.report(task.id)["draft"]["provider"]["kind"] == "mock"
    # Enqueuing analysis in an upgraded snapshot must never downgrade it.
    extra = scheduler.enqueue("owner/project", "real-later", analysis_job=parent.analysis_job)
    # The repository must match its analysis descriptor.
    assert extra.analysis_job == parent.analysis_job
    assert scheduler.snapshot().schema_version == 3


def test_saved_draft_and_content_are_independently_verified(generation):
    _, scheduler, runner, _, service, task, _ = generation
    scheduler.decide(task.id, "ready")
    claim = scheduler.claim()
    report = generation_source(claim, scheduler.store.database, runner.artifacts)
    raw = GenerationWorker(report).execute(claim)
    draft = json.loads(raw.draft)
    draft["summary"][0]["text"] = "Unsupported performance claim"
    with pytest.raises(DraftResultError, match="draft_mismatch"):
        persist_draft(claim, replace(raw, draft=json.dumps(draft)), report, runner.artifacts)
    with pytest.raises(DraftResultError, match="result_invalid"):
        persist_draft(claim, StageResult("completed", "invented"), report, runner.artifacts)
    persisted = persist_draft(claim, raw, report, runner.artifacts)
    wrapper = read_draft(
        claim, scheduler.store.database, runner.artifacts, persisted.output, report
    )
    tampered = wrapper.model_copy(update={"task_id": "different-task"})
    ref = runner.artifacts.put(tampered.encode())
    with pytest.raises(ArtifactError, match="identity_mismatch"):
        read_draft(
            claim,
            scheduler.store.database,
            runner.artifacts,
            f"draft:{ref.digest}:{ref.size}",
            report,
        )
    assert service.task(task.id).checkpoint == 0


def test_prepared_generation_is_recovered_without_inference(generation, monkeypatch):
    _, scheduler, runner, _, service, task, _ = generation
    scheduler.decide(task.id, "ready")
    claim = scheduler.claim()
    report = generation_source(claim, scheduler.store.database, runner.artifacts)
    raw = GenerationWorker(report).execute(claim)
    result = persist_draft(claim, raw, report, runner.artifacts)
    artifact = StageArtifact.create(claim, result)
    runner.checkpoints.register(claim, artifact, runner.artifacts.put(artifact.encode()))
    scheduler.yield_claim(claim)
    monkeypatch.setattr(runner, "_stage", lambda *args: pytest.fail("inference during recovery"))
    assert runner.run(1) == 1
    assert service.task(task.id).checkpoint == 1
    assert service.report(task.id)["draft_sha256"] == DRAFT_POINTER.fullmatch(result.output)[1]


def test_orphan_draft_does_not_grant_progress_and_corrupt_receipt_stops(generation):
    _, scheduler, runner, _, service, task, _ = generation
    scheduler.decide(task.id, "ready")
    claim = scheduler.claim()
    report = generation_source(claim, scheduler.store.database, runner.artifacts)
    result = persist_draft(claim, GenerationWorker(report).execute(claim), report, runner.artifacts)
    assert runner.checkpoints.prepared(claim, runner.artifacts) is None
    assert service.task(task.id).checkpoint == 0
    artifact = StageArtifact.create(claim, result)
    runner.checkpoints.register(claim, artifact, runner.artifacts.put(artifact.encode()))
    scheduler.yield_claim(claim)
    match = DRAFT_POINTER.fullmatch(result.output)
    original = runner.artifacts.get

    def corrupt(ref):
        return b"corrupt" if ref.digest == match[1] else original(ref)

    runner.artifacts.get = corrupt
    with pytest.raises(ArtifactError):
        runner.run(1)
    assert service.task(task.id).checkpoint == 0


def test_snapshot_rejects_source_scope_and_version_tampering(generation):
    _, scheduler, _, parent, _, task, _ = generation
    data = scheduler.snapshot().model_dump(mode="json")
    for version in (1, 2):
        with pytest.raises(ValidationError):
            Snapshot.model_validate({**data, "schema_version": version})
    for change in (
        {"analysis_task_id": "missing"},
        {"targets": ["case_study"]},
        {"analysis_ref": "analysis:" + "0" * 64 + ":100"},
    ):
        changed = json.loads(json.dumps(data))
        changed["tasks"][task.id]["generation_job"].update(change)
        with pytest.raises(ValidationError):
            Snapshot.model_validate(changed)
    changed = json.loads(json.dumps(data))
    changed["tasks"][parent.id]["state"] = "CANCELLED"
    with pytest.raises(ValidationError):
        Snapshot.model_validate(changed)
    # A completion-stage claim cannot bypass the explicit content approval receipt.
    changed = json.loads(json.dumps(data))
    changed["tasks"][task.id].update(
        checkpoint=2, state="READY", outputs={"0:generate": "draft:" + "a" * 64 + ":100"}
    )
    with pytest.raises(ValidationError, match="content approval"):
        Snapshot.model_validate(changed)
    restored = Snapshot.model_validate_json(scheduler.snapshot().model_dump_json())
    assert stage_input_hash(restored.tasks[task.id]) == stage_input_hash(task)


def test_reject_and_approval_timing_are_explicit(generation):
    _, scheduler, runner, _, service, task, _ = generation
    with pytest.raises(ArtifactError, match="draft_unavailable"):
        service.approve(task.id, "a" * 64)
    scheduler.decide(task.id, "ready")
    runner.run(1)
    report = service.report(task.id)
    with pytest.raises(GenerationError, match="not_awaiting_review"):
        service.approve(task.id, report["draft_sha256"])
    runner.run()
    scheduler.decide(task.id, "reject")
    assert service.report(task.id)["review_state"] == "rejected"
    assert runner.run() == 0
    with pytest.raises(GenerationError, match="not_awaiting_review"):
        service.approve(task.id, report["draft_sha256"])


def test_shared_uncertain_enqueue_does_not_duplicate(generation):
    _, scheduler, _, parent, service, _, backend = generation
    if backend is None:
        return
    backend.uncertain = True
    with pytest.raises(SnapshotCommitUncertain):
        service.enqueue(parent.id, "uncertain-generation")
    backend.uncertain = False
    task = service.enqueue(parent.id, "uncertain-generation")
    assert (
        sum(t.idempotency_key == task.idempotency_key for t in scheduler.snapshot().tasks.values())
        == 1
    )


def test_local_cli_round_trip_and_readonly_report(generation, monkeypatch, capsys):
    config, scheduler, runner, parent, service, task, backend = generation
    if backend:
        return
    monkeypatch.setattr(
        "portfolio_agent.cli.GitHubClient.from_environment", lambda **kwargs: pytest.fail("network")
    )
    state = ["--state", str(config.state_path)]
    assert main([*state, "enqueue-generation", parent.id, "--key", "generation-v1"]) == 0
    capsys.readouterr()
    scheduler.decide(task.id, "ready")
    runner.run()
    assert main([*state, "generation-draft", task.id]) == 0
    report = json.loads(capsys.readouterr().out)
    assert main([*state, "approve-content", task.id, "--draft-sha256", report["draft_sha256"]]) == 0
    assert service.task(task.id).state == TaskState.READY


class FailedWorker:
    def __init__(self, report):
        pass

    def execute(self, task):
        return StageResult("failure")


class HangingWorker(FailedWorker):
    def execute(self, task):
        time.sleep(30)
        return StageResult("completed", "must not checkpoint")


class TamperedWorker(GenerationWorker):
    def execute(self, task):
        raw = super().execute(task)
        draft = json.loads(raw.draft)
        draft["summary"][0]["text"] = "invented result"
        return StageResult("completed", draft=json.dumps(draft))


@pytest.mark.parametrize(
    "worker,code",
    [
        (FailedWorker, "generation_failed"),
        (HangingWorker, "stage_timeout"),
        (TamperedWorker, "invalid_worker_result"),
    ],
)
def test_failed_timed_out_or_invalid_children_never_advance(generation, monkeypatch, worker, code):
    config, scheduler, runner, _, service, task, _ = generation
    monkeypatch.setattr("portfolio_agent.execution.GenerationWorker", worker)
    if worker is HangingWorker:
        scheduler.config = config.model_copy(
            update={
                "execution": config.execution.model_copy(update={"stage_timeout_seconds": 0.1}),
            }
        )
    scheduler.decide(task.id, "ready")
    assert runner.run(1) == 1
    current = service.task(task.id)
    assert current.checkpoint == 0 and not current.outputs
    assert current.state == TaskState.RETRY_PENDING and current.last_error == code
    assert not current.simulated_failure_seen
    assert not [r for r in runner.checkpoints.records() if r["task_id"] == task.id]


def test_generation_job_cannot_be_rebound_to_analysis(generation):
    _, _, runner, _, service, task, _ = generation
    from portfolio_agent.jobs import AnalysisJobs

    with pytest.raises(ArtifactError, match="unstarted"):
        AnalysisJobs(service.config, service.database).bind(task.id, "a" * 40, apply=True)
    assert service.task(task.id).generation_job == task.generation_job
    assert runner.run() == 0


def test_observed_model_change_fails_before_generation(generation, monkeypatch):
    _, scheduler, runner, _, _, task, _ = generation
    report = generation_source(task, scheduler.store.database, runner.artifacts)
    changed_job = task.generation_job.model_copy(
        update={
            "generation": GenerationConfig(provider="ollama", model="fixture"),
            "model_digest": "a" * 64,
        }
    )

    class ChangedModel:
        model_digest = "b" * 64

        def health(self):
            pass

        def generate_structured(self, *args):
            pytest.fail("generation after model identity changed")

    monkeypatch.setattr(
        "portfolio_agent.generation_jobs.configured_provider", lambda _: ChangedModel()
    )
    assert (
        GenerationWorker(report)
        .execute(task.model_copy(update={"generation_job": changed_job}))
        .outcome
        == "failure"
    )
