import json
import sqlite3

import pytest
from test_checkpoints import ArtifactAPI
from test_database import MemorySnapshots
from test_source import FakeSourceAPI

from portfolio_agent.artifacts import (
    ArtifactError,
    GitHubArtifactStore,
    LocalArtifactStore,
    StageArtifact,
)
from portfolio_agent.checkpoints import Checkpoints
from portfolio_agent.cli import main
from portfolio_agent.config import (
    AgentConfig,
    DiscoveryConfig,
    IssueCommandsConfig,
    SharedStateConfig,
)
from portfolio_agent.database import LocalDatabase, SharedDatabase
from portfolio_agent.demo import initialize_demo
from portfolio_agent.execution import BoundedRunner
from portfolio_agent.github import GitHubClient, GitHubError
from portfolio_agent.jobs import (
    AnalysisJobs,
    AnalysisResultError,
    persist_report,
    read_report,
    validate_current,
)
from portfolio_agent.models import TaskState
from portfolio_agent.projects import CommentContext, ProjectCommands
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.shared import GitHubSnapshotStore, SnapshotCommitUncertain
from portfolio_agent.source import GitHubAnalyzer, SourceError, analyze_capture
from portfolio_agent.store import SQLiteStateStore
from portfolio_agent.worker import StageResult, stage_input_hash


class PinnedAPI(FakeSourceAPI):
    def __init__(self, *args):
        super().__init__(*args)
        self.commits = {self.commit_sha: self.root_sha}

    def __getstate__(self):
        raise AssertionError("source credentials/API must stay in the parent")

    def source_commit(self, repository, ref):
        if ref in self.commits:
            self.calls.append(("commit", ref))
            return {"sha": ref, "commit": {"tree": {"sha": self.commits[ref]}}}
        return super().source_commit(repository, ref)


@pytest.fixture(autouse=True)
def isolate_cli_logging(monkeypatch):
    # CLI calls configure a capture-specific stream; do not retain it across library tests.
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])


@pytest.fixture(params=[False, True], ids=["local", "shared"])
def runtime(tmp_path, request, clock):
    config = AgentConfig(
        state_path=tmp_path / "state.sqlite3", lease_seconds=10, retry_base_seconds=1
    )
    backend = MemorySnapshots() if request.param else None
    database = SharedDatabase(backend) if backend else LocalDatabase(config.state_path)
    if backend:
        database.initialize(None, apply=True)
    store = SQLiteStateStore(config.state_path, database=database)
    api = PinnedAPI()
    jobs = AnalysisJobs(config, database, api)
    task = jobs.enqueue("owner/project", "initial", ref="main", targets=("card",))
    scheduler = Scheduler(store, config, clock)
    checkpoints = Checkpoints(config, database, clock)
    state_api = ArtifactAPI()
    artifacts = (
        GitHubArtifactStore(SharedStateConfig(repository="demo/state"), state_api)
        if backend
        else LocalArtifactStore(tmp_path / "artifacts")
    )
    runner = BoundedRunner(scheduler, checkpoints, artifacts, source_api=api)
    return config, jobs, scheduler, runner, task, api, backend


def test_real_job_requires_approval_and_pauses_for_report_review(runtime):
    config, jobs, scheduler, runner, task, api, backend = runtime
    assert scheduler.snapshot().schema_version == 2
    assert task.state == TaskState.QUEUED and task.stages == ["analyze", "approval"]
    assert task.analysis_job.targets == ("card",)
    assert runner.run() == 0 and not any(kind == "blob" for kind, _ in api.calls)
    scheduler.decide(task.id, "ready")
    assert runner.run() == 2
    current = scheduler.snapshot().tasks[task.id]
    assert current.state == TaskState.WAITING_FOR_USER
    assert current.checkpoint == 2 and current.outputs["0:analyze"].startswith("analysis:")
    assert len(json.dumps(current.outputs)) < 150
    wrapper = read_report(current, runner.artifacts)
    assert wrapper.job == task.analysis_job and wrapper.task_id == task.id
    assert wrapper.report.source.commit_sha == "a" * 40
    assert wrapper.report.dependencies[0].name == "pydantic"
    with scheduler.store.database.transaction(readonly=True) as db:
        payload = db.execute("SELECT payload FROM state").fetchone()[0]
        assert "candidate_imports" not in payload and "DO_NOT_RUN" not in payload
    assert len(runner.checkpoints.records()) == 2
    scheduler.decide(task.id, "approve")
    assert runner.run() == 1
    assert scheduler.snapshot().tasks[task.id].state == TaskState.COMPLETED
    if backend:
        assert not config.state_path.exists()
    else:
        backups = list(config.state_path.parent.glob("*.before-analysis-jobs-*.sqlite3"))
        assert len(backups) == 1
        with sqlite3.connect(backups[0]) as db:
            assert (
                json.loads(db.execute("SELECT payload FROM state").fetchone()[0])["schema_version"]
                == 1
            )


def test_branch_moves_but_approved_job_uses_original_commit(runtime):
    _, _, scheduler, runner, task, api, _ = runtime
    api.commit_sha = "b" * 40
    api.root_sha = api._build({"different.py": b"new source"})
    api.commits[api.commit_sha] = api.root_sha
    scheduler.decide(task.id, "ready")
    assert runner.run(1) == 1
    report = read_report(scheduler.snapshot().tasks[task.id], runner.artifacts)
    assert report.report.source.commit_sha == "a" * 40
    assert all(record.path != "different.py" for record in report.report.files)


def test_valid_report_and_policy_hash_survive_json_roundtrip(runtime):
    _, jobs, scheduler, runner, task, api, _ = runtime
    spec = task.analysis_job
    assert stage_input_hash(task) == stage_input_hash(jobs.task(task.id))
    captured = GitHubAnalyzer(api, spec.analysis_limits, spec.source_limits).capture(
        spec.repository, spec.commit_sha
    )
    result = StageResult("completed", analysis=analyze_capture(captured).encode())
    pointer = persist_report(task, result, captured, runner.artifacts).output
    wrapper = read_report(task, runner.artifacts, pointer)
    assert wrapper.job == spec and wrapper.report.source.commit_sha == spec.commit_sha


def test_crash_after_prepare_recovers_without_fetching_or_parsing_again(
    runtime, clock, monkeypatch
):
    _, _, scheduler, runner, task, api, _ = runtime
    scheduler.decide(task.id, "ready")
    original = scheduler.finish

    def crash(*args, **kwargs):
        raise RuntimeError("crash before checkpoint")

    monkeypatch.setattr(scheduler, "finish", crash)
    with pytest.raises(RuntimeError, match="crash"):
        runner.run(1)
    old = scheduler.snapshot().tasks[task.id]
    assert old.checkpoint == 0 and len(runner.checkpoints.records()) == 1
    monkeypatch.setattr(scheduler, "finish", original)
    clock.advance(10)
    assert scheduler.claim() is None
    clock.advance(1)
    calls = len(api.calls)

    def forbidden(*args, **kwargs):
        raise AssertionError("prepared report was executed again")

    monkeypatch.setattr(runner, "_stage", forbidden)
    assert runner.run(1) == 1
    assert len(api.calls) == calls
    assert scheduler.snapshot().tasks[task.id].checkpoint == 1
    with pytest.raises(ValueError, match="ownership"):
        original(old, StageResult("completed", "late"))


def test_missing_or_corrupt_report_never_reexecutes_prepared_stage(runtime, monkeypatch):
    _, _, scheduler, runner, task, api, _ = runtime
    scheduler.decide(task.id, "ready")
    assert runner.run(1) == 1
    calls = len(api.calls)

    def unavailable(*args):
        raise ArtifactError("artifact_integrity_failed")

    monkeypatch.setattr(runner.artifacts, "get", unavailable)
    with pytest.raises(ArtifactError, match="integrity"):
        runner.run(1)
    assert len(api.calls) == calls
    assert scheduler.snapshot().tasks[task.id].checkpoint == 1


def test_runtime_mismatch_and_replaced_repository_fail_closed(runtime):
    _, _, scheduler, runner, task, api, _ = runtime
    changed = task.analysis_job.model_copy(update={"parser_runtime": "other-runtime"})
    with pytest.raises(ArtifactError, match="contract_mismatch"):
        validate_current(changed)
    scheduler.decide(task.id, "ready")
    calls = len(api.calls)
    api.metadata = api.metadata.model_copy(update={"id": 99})
    assert runner.run(1) == 1
    current = scheduler.snapshot().tasks[task.id]
    assert current.state == TaskState.RETRY_PENDING and current.checkpoint == 0
    assert len(api.calls) == calls + 1  # Stop before commit/tree/blob reads.
    assert not current.simulated_failure_seen


def test_source_rate_limit_is_visible_and_retried_without_progress(runtime):
    _, _, scheduler, runner, task, api, _ = runtime
    scheduler.decide(task.id, "ready")

    def rate_limited(*args):
        raise GitHubError("github_rate_limited")

    api.before_blob = rate_limited
    assert runner.run() == 1
    current = scheduler.snapshot().tasks[task.id]
    assert current.state == TaskState.RETRY_PENDING
    assert current.last_error == "source_rate_limited" and current.retries == 1
    assert current.checkpoint == 0 and current.outputs == {}
    assert runner.checkpoints.records() == []
    assert len([call for call in api.calls if call[0] == "blob"]) == 1


def test_job_identity_and_canonical_stage_artifacts_preserve_legacy_contract(scheduler):
    task = scheduler.enqueue("owner/project", "legacy")
    assert "analysis_job" not in task.model_dump()
    scheduler.decide(task.id, "ready")
    claim = scheduler.claim()
    artifact = StageArtifact.create(claim, StageResult("completed", "legacy result"))
    expected = {
        "schema_version": 1,
        "task_id": claim.id,
        "repository": claim.repository,
        "stage_index": 0,
        "stage_name": "analyze",
        "input_hash": stage_input_hash(claim),
        "result": {"outcome": "completed", "output": "legacy result"},
    }
    assert artifact.encode() == json.dumps(expected, separators=(",", ":")).encode()
    assert scheduler.snapshot().schema_version == 1


def test_binding_preview_is_readonly_apply_preserves_ready_and_signals_continuation(tmp_path):
    config = AgentConfig(state_path=tmp_path / "state.sqlite3")
    database = LocalDatabase(config.state_path)
    scheduler = Scheduler(SQLiteStateStore(config.state_path), config)
    task = scheduler.enqueue("owner/project", "legacy")
    scheduler.decide(task.id, "ready")
    service = AnalysisJobs(config, database, PinnedAPI())
    before = config.state_path.read_bytes()
    preview = service.bind(task.id, "a" * 40)
    assert preview["status"] == "preview" and config.state_path.read_bytes() == before
    assert not list(tmp_path.glob("*.before-analysis-jobs-*.sqlite3"))
    with database.transaction(readonly=True) as db:
        generation = db.execute("SELECT generation FROM dispatch_queue").fetchone()[0]
    assert service.bind(task.id, "a" * 40, apply=True)["status"] == "bound"
    current = scheduler.snapshot().tasks[task.id]
    assert current.state == TaskState.READY and current.analysis_job.commit_sha == "a" * 40
    with database.transaction(readonly=True) as db:
        assert db.execute("SELECT generation FROM dispatch_queue").fetchone()[0] == generation + 1
    assert service.bind(task.id, "a" * 40, apply=True)["status"] == "already_bound"
    scheduler.claim()
    with pytest.raises(ArtifactError, match="unstarted"):
        service.bind(task.id, "a" * 40, apply=True)


def test_issue_project_targets_survive_explicit_binding(tmp_path):
    config = AgentConfig(
        state_path=tmp_path / "project.sqlite3",
        discovery=DiscoveryConfig(
            account="demo", source_repository="demo/agent", issue_repository="demo/approvals"
        ),
        issue_commands=IssueCommandsConfig(authorized_users=("demo-owner",)),
    )
    initialize_demo(config)
    projects = ProjectCommands(config)
    result = projects.process(
        CommentContext(
            destination="demo/approvals", issue_number=1, comment_id=1, verified_actor="demo-owner"
        ),
        "/portfolio ready",
    )
    task_id = result["task_id"]
    api = PinnedAPI()
    api.metadata = api.metadata.model_copy(update={"id": 1, "full_name": "demo/project"})

    def repository(name):
        assert name == "demo/project"
        return api.metadata

    api.repository = repository
    with projects.database.transaction() as db:
        db.execute("UPDATE project_tasks SET targets=? WHERE task_id=?", ('["card"]', task_id))
    service = AnalysisJobs(config, projects.database, api)
    service.bind(task_id, "a" * 40, apply=True)
    bound = projects.scheduler.snapshot().tasks[task_id]
    assert bound.analysis_job.targets == ("card",) and bound.analysis_job.repository_id == 1
    with projects.database.transaction(readonly=True) as db:
        assert json.loads(
            db.execute("SELECT targets FROM project_tasks WHERE task_id=?", (task_id,)).fetchone()[
                0
            ]
        ) == ["card"]


def test_real_cli_shared_lifecycle_without_local_fallback(tmp_path, monkeypatch, capsys):
    state_api, source_api = ArtifactAPI(), PinnedAPI()
    monkeypatch.setattr(
        GitHubClient,
        "from_environment",
        lambda **kwargs: (
            source_api if kwargs.get("token_variable") == "PORTFOLIO_SOURCE_TOKEN" else state_api
        ),
    )
    config = AgentConfig(
        state_path=tmp_path / "must-not-exist.sqlite3",
        shared_state=SharedStateConfig(repository="demo/state"),
    )
    SharedDatabase(GitHubSnapshotStore(config.shared_state, state_api)).initialize(None, apply=True)
    path = tmp_path / "config.json"
    path.write_text(config.model_dump_json())
    options = ["--config", str(path), "--shared"]
    main([*options, "enqueue-analysis", "owner/project", "--key", "real", "--targets", "card"])
    task_id = json.loads(capsys.readouterr().out)["id"]
    main([*options, "ready", task_id])
    capsys.readouterr()
    main([*options, "run"])
    assert json.loads(capsys.readouterr().out)["steps"] == 2
    main([*options, "analysis-report", task_id])
    assert json.loads(capsys.readouterr().out)["job"]["targets"] == ["card"]
    main([*options, "approve", task_id])
    capsys.readouterr()
    main([*options, "run"])
    capsys.readouterr()
    main([*options, "status"])
    assert json.loads(capsys.readouterr().out)[0]["state"] == "COMPLETED"
    assert not config.state_path.exists() and not (tmp_path / "artifacts").exists()


@pytest.mark.parametrize("runtime", [True], indirect=True)
def test_uncertain_prepared_save_is_reused_without_source_replay(runtime, clock, monkeypatch):
    _, _, scheduler, runner, task, api, backend = runtime
    scheduler.decide(task.id, "ready")
    original = runner.checkpoints.register

    def uncertain(*args):
        backend.uncertain = True
        try:
            return original(*args)
        finally:
            backend.uncertain = False

    monkeypatch.setattr(runner.checkpoints, "register", uncertain)
    with pytest.raises(SnapshotCommitUncertain):
        runner.run(1)
    monkeypatch.setattr(runner.checkpoints, "register", original)
    assert scheduler.snapshot().tasks[task.id].checkpoint == 0
    clock.advance(10)
    assert scheduler.claim() is None
    clock.advance(1)
    calls = len(api.calls)
    assert runner.run(1) == 1
    assert len(api.calls) == calls


def test_orphan_report_without_prepared_receipt_does_not_grant_progress(
    runtime, clock, monkeypatch
):
    _, _, scheduler, runner, task, api, _ = runtime
    scheduler.decide(task.id, "ready")
    original = runner.checkpoints.register

    def crash(*args):
        raise RuntimeError("before prepared save")

    monkeypatch.setattr(runner.checkpoints, "register", crash)
    with pytest.raises(RuntimeError):
        runner.run(1)
    assert runner.checkpoints.records() == []
    monkeypatch.setattr(runner.checkpoints, "register", original)
    clock.advance(10)
    assert scheduler.claim() is None
    clock.advance(1)
    reads = len([call for call in api.calls if call[0] == "blob"])
    assert runner.run(1) == 1
    assert len([call for call in api.calls if call[0] == "blob"]) > reads


@pytest.mark.parametrize("mutation", ["commit", "policy", "evidence", "fingerprint"])
def test_mismatched_worker_report_is_rejected_before_artifact_write(runtime, mutation):
    _, _, _, runner, task, api, _ = runtime
    spec = task.analysis_job
    captured = GitHubAnalyzer(api, spec.analysis_limits, spec.source_limits).capture(
        spec.repository, spec.commit_sha
    )
    data = analyze_capture(captured).model_dump(mode="json")
    if mutation == "commit":
        data["source"]["commit_sha"] = "b" * 40
    elif mutation == "policy":
        data["limits"]["max_files"] = 1
    elif mutation == "evidence":
        data["dependencies"][0]["evidence"]["sha256"] = "0" * 64
    else:
        data["input_sha256"] = "0" * 64
    with pytest.raises(AnalysisResultError):
        persist_report(
            task, StageResult("completed", analysis=json.dumps(data)), captured, runner.artifacts
        )
    assert runner.checkpoints.records() == []


def test_cancellation_during_source_capture_yields_without_retry(runtime, monkeypatch):
    _, _, scheduler, runner, task, api, _ = runtime
    scheduler.decide(task.id, "ready")
    api.before_blob = lambda *args: runner.cancelled.set()

    def forbidden(*args):
        raise AssertionError("cancelled source capture started a parser")

    monkeypatch.setattr("portfolio_agent.execution.multiprocessing.get_context", forbidden)
    assert runner.run(1) == 0
    current = scheduler.snapshot().tasks[task.id]
    assert current.state == TaskState.READY and current.retries == 0 and current.outputs == {}


def test_large_report_crosses_ipc_without_entering_snapshot(tmp_path):
    from portfolio_agent.config import AnalysisLimits

    config = AgentConfig(
        state_path=tmp_path / "large.sqlite3", analysis=AnalysisLimits(max_structure_facts=500)
    )
    api = PinnedAPI(
        {"main.py": b"\n".join(f"def function_{index}(): pass".encode() for index in range(450))}
    )
    database = LocalDatabase(config.state_path)
    task = AnalysisJobs(config, database, api).enqueue("owner/project", "large")
    scheduler = Scheduler(SQLiteStateStore(config.state_path), config)
    scheduler.decide(task.id, "ready")
    artifacts = LocalArtifactStore(tmp_path / "artifacts")
    runner = BoundedRunner(scheduler, Checkpoints(config, database), artifacts, source_api=api)
    assert runner.run(1) == 1
    current = scheduler.snapshot().tasks[task.id]
    wrapper = read_report(current, artifacts)
    assert len(wrapper.report.encode().encode()) > 128 * 1024
    assert len(wrapper.report.structure.facts) == 450
    assert len(json.dumps(current.outputs)) < 150


def test_binding_cannot_adopt_legacy_prepared_result(scheduler):
    task = scheduler.enqueue("owner/project", "legacy")
    scheduler.decide(task.id, "ready")
    claim = scheduler.claim()
    checkpoints = Checkpoints(scheduler.config, scheduler.store.database, scheduler.clock)
    artifacts = LocalArtifactStore(scheduler.config.state_path.parent / "artifacts")
    artifact = StageArtifact.create(claim, StageResult("completed", "simulated"))
    checkpoints.register(claim, artifact, artifacts.put(artifact.encode()))
    scheduler.yield_claim(claim)
    api = PinnedAPI()
    with pytest.raises(ArtifactError, match="unstarted"):
        AnalysisJobs(scheduler.config, scheduler.store.database, api).bind(
            task.id, "a" * 40, apply=True
        )
    assert api.calls == [] and scheduler.snapshot().schema_version == 1


def test_failed_pin_does_not_create_state_and_report_read_is_readonly(
    tmp_path, monkeypatch, capsys
):
    config = AgentConfig(state_path=tmp_path / "missing.sqlite3")
    api = PinnedAPI()
    api.metadata = api.metadata.model_copy(update={"private": True})
    with pytest.raises(SourceError, match="public_repository_required"):
        AnalysisJobs(config, LocalDatabase(config.state_path), api).enqueue("owner/project", "bad")
    assert not config.state_path.exists()
    monkeypatch.setattr(
        GitHubClient,
        "from_environment",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("network")),
    )
    with pytest.raises(SystemExit):
        main(["--state", str(config.state_path), "analysis-report", "missing-task"])
    assert not config.state_path.exists() and capsys.readouterr().out == ""
