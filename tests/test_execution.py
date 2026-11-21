import json
import multiprocessing
import os
import subprocess
import sys
import threading
import time

import pytest
from test_checkpoints import checkpoints as checkpoint_runtime  # noqa: F401

from portfolio_agent.artifacts import LocalArtifactStore, StageArtifact
from portfolio_agent.checkpoints import Checkpoints
from portfolio_agent.config import AgentConfig, ExecutionConfig
from portfolio_agent.execution import BoundedRunner, ExecutionError
from portfolio_agent.models import TaskState
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.shared import SnapshotCommitUncertain, SnapshotConflict
from portfolio_agent.store import SQLiteStateStore
from portfolio_agent.worker import StageResult


class SlowWorker:
    def execute(self, task):
        time.sleep(1.2)
        return StageResult("completed", "slow result")


class HangingWorker:
    def execute(self, task):
        time.sleep(60)
        return StageResult("completed", "too late")


class InvalidWorker:
    def execute(self, task):
        return StageResult("completed", "x" * 70000)


class WrongStageWorker:
    def execute(self, task):
        return StageResult("approval")


class CrashingWorker:
    def execute(self, task):
        os._exit(1)


class CredentialWorker:
    def execute(self, task):
        print("untrusted output")
        assert "PORTFOLIO_STATE_TOKEN" not in os.environ
        return StageResult("completed", "clean")


@pytest.fixture
def runner(tmp_path):
    config = AgentConfig(
        state_path=tmp_path / "state.sqlite3",
        lease_seconds=1,
        execution=ExecutionConfig(
            stage_timeout_seconds=5, heartbeat_seconds=0.1, stop_grace_seconds=0.1
        ),
    )
    scheduler = Scheduler(SQLiteStateStore(config.state_path), config)
    task = scheduler.enqueue("owner/project", "initial")
    scheduler.decide(task.id, "ready")
    return BoundedRunner(
        scheduler,
        Checkpoints(config, scheduler.store.database),
        LocalArtifactStore(tmp_path / "artifacts"),
    )


def task_state(runner):
    return next(iter(runner.scheduler.snapshot().tasks.values()))


def test_live_renewal_preserves_progress_and_expired_owner_cannot_revive(scheduler, clock):
    task = scheduler.enqueue("owner/project", "key")
    scheduler.decide(task.id, "ready")
    claim = scheduler.claim()
    clock.advance(5)
    renewed = scheduler.renew(claim)
    assert renewed.lease_until == clock() + 10
    assert renewed.checkpoint == claim.checkpoint and renewed.outputs == {}
    scheduler.yield_claim(renewed)
    newer = scheduler.claim()
    with pytest.raises(ValueError, match="ownership"):
        scheduler.renew(claim)
    clock.advance(10)
    with pytest.raises(ValueError, match="ownership"):
        scheduler.renew(newer)
    with pytest.raises(ValueError, match="yield reason"):
        scheduler.yield_claim(newer, "arbitrary")


def test_heartbeat_keeps_longer_stage_live_and_stops_child(runner):
    runner.worker = SlowWorker()
    assert runner.run(1) == 1
    task = task_state(runner)
    assert task.checkpoint == 1 and task.retries == 0
    assert task.outputs == {"0:analyze": "slow result"}
    assert any(event.event == "lease_renewed" for event in runner.scheduler.snapshot().audit)
    assert len(runner.checkpoints.records()) == 1
    assert not multiprocessing.active_children()


@pytest.mark.parametrize(
    "worker,code",
    [
        (InvalidWorker(), "invalid_worker_result"),
        (WrongStageWorker(), "invalid_worker_result"),
        (CrashingWorker(), "worker_failure"),
    ],
)
def test_invalid_child_results_never_advance_checkpoint(runner, worker, code):
    runner.worker = worker
    assert runner.run(1) == 1
    task = task_state(runner)
    assert task.state == TaskState.RETRY_PENDING
    assert task.checkpoint == 0 and task.last_error == code
    assert runner.checkpoints.records() == []
    assert not multiprocessing.active_children()


@pytest.mark.parametrize("operation", ["poll", "recv_bytes"])
@pytest.mark.parametrize("error_type", [BrokenPipeError, EOFError, ConnectionResetError])
def test_closed_child_pipe_records_failure_and_cleans_up(
    runner, monkeypatch, operation, error_type
):
    context = multiprocessing.get_context("spawn")
    original_pipe = context.Pipe
    calls = []

    def closed_pipe(*args, **kwargs):
        calls.append(operation)
        raise error_type("closed worker pipe")

    def pipe(*args, **kwargs):
        receive, send = original_pipe(*args, **kwargs)
        monkeypatch.setattr(receive, operation, closed_pipe)
        return receive, send

    monkeypatch.setattr(context, "Pipe", pipe)
    assert runner.run(1) == 1
    assert calls == [operation]
    task = task_state(runner)
    assert task.state == TaskState.RETRY_PENDING
    assert task.last_error == "worker_failure" and task.retries == 1
    assert task.checkpoint == 0 and task.outputs == {}
    assert task.owner_token is None and task.lease_until is None
    assert runner.checkpoints.records() == []
    assert not multiprocessing.active_children()


def test_stage_timeout_consumes_bounded_retry_and_stops_child(runner):
    runner.scheduler.config = runner.scheduler.config.model_copy(
        update={
            "execution": ExecutionConfig(
                stage_timeout_seconds=0.15, heartbeat_seconds=0.05, stop_grace_seconds=0.1
            )
        }
    )
    runner.worker = HangingWorker()
    start = time.monotonic()
    assert runner.run(1) == 1
    assert time.monotonic() - start < 4
    task = task_state(runner)
    assert task.last_error == "stage_timeout" and task.retries == 1
    assert task.checkpoint == 0 and not task.simulated_failure_seen
    assert not multiprocessing.active_children()


def test_job_budget_yields_without_retry_and_leaves_continuation(runner):
    runner.scheduler.config = runner.scheduler.config.model_copy(update={"job_budget_seconds": 1})
    runner.worker = HangingWorker()
    assert runner.run() == 0
    task = task_state(runner)
    assert task.state == TaskState.READY and task.retries == 0 and task.owner_token is None
    assert runner.scheduler.snapshot().audit[-1].event == "job_budget_yield"
    with runner.scheduler.store.database.transaction(readonly=True) as db:
        assert db.execute("SELECT generation FROM dispatch_queue").fetchone()[0] >= 2
    assert not multiprocessing.active_children()


def test_cancellation_and_keyboard_interrupt_yield_live_claim(runner, monkeypatch):
    runner.worker = HangingWorker()
    timer = threading.Timer(0.2, runner.cancelled.set)
    timer.start()
    try:
        assert runner.run() == 0
    finally:
        timer.join()
    assert task_state(runner).state == TaskState.READY
    runner.cancelled.clear()

    def interrupted(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "_stage", interrupted)
    with pytest.raises(KeyboardInterrupt):
        runner.run()
    assert task_state(runner).state == TaskState.READY
    assert task_state(runner).retries == 0
    assert not multiprocessing.active_children()


@pytest.mark.parametrize("error", [SnapshotConflict(), SnapshotCommitUncertain("operation")])
def test_failed_or_uncertain_heartbeat_stops_execution_without_guessing(runner, monkeypatch, error):
    runner.worker = HangingWorker()

    def fail(claim):
        raise error

    monkeypatch.setattr(runner.scheduler, "renew", fail)
    with pytest.raises(ExecutionError, match="lease_unconfirmed"):
        runner.run()
    task = task_state(runner)
    assert task.state == TaskState.RUNNING and task.checkpoint == 0 and task.retries == 0
    assert runner.checkpoints.records() == []
    assert not multiprocessing.active_children()


def test_inflight_heartbeat_does_not_block_deadline_or_race_release(runner, monkeypatch):
    entered, release, done = threading.Event(), threading.Event(), threading.Event()
    original = runner.scheduler.renew

    def blocked(claim):
        entered.set()
        release.wait(5)
        try:
            return original(claim)
        finally:
            done.set()

    monkeypatch.setattr(runner.scheduler, "renew", blocked)
    runner.scheduler.config = runner.scheduler.config.model_copy(
        update={
            "execution": ExecutionConfig(
                stage_timeout_seconds=0.3, heartbeat_seconds=0.05, stop_grace_seconds=0.05
            )
        }
    )
    runner.worker = HangingWorker()
    try:
        with pytest.raises(ExecutionError, match="heartbeat_unresolved"):
            runner.run()
        assert entered.is_set()
        assert task_state(runner).state == TaskState.RUNNING
        assert not multiprocessing.active_children()
    finally:
        release.set()
        assert done.wait(2)


def test_recovery_uses_prepared_result_without_starting_worker(checkpoint_runtime, monkeypatch):  # noqa: F811
    scheduler, refs, artifacts, claim, _ = checkpoint_runtime
    artifact = StageArtifact.create(claim, StageResult("completed", "recovered"))
    refs.register(claim, artifact, artifacts.put(artifact.encode()))
    scheduler.clock.advance(scheduler.config.lease_seconds)
    assert scheduler.claim() is None
    scheduler.clock.advance(scheduler.config.retry_base_seconds)
    runner = BoundedRunner(scheduler, refs, artifacts)

    def must_not_run(*args):
        raise AssertionError("prepared stage was executed again")

    monkeypatch.setattr(runner, "_stage", must_not_run)
    assert runner.run(1) == 1
    assert task_state(runner).outputs == {"0:analyze": "recovered"}


def test_child_has_no_known_tokens_and_cannot_pollute_cli_output(runner, monkeypatch, capsys):
    monkeypatch.setenv("PORTFOLIO_STATE_TOKEN", "sensitive")
    runner.worker = CredentialWorker()
    assert runner.run(1) == 1
    assert task_state(runner).outputs == {"0:analyze": "clean"}
    assert "untrusted output" not in capsys.readouterr().out


def test_runner_limits_and_idle(runner):
    with pytest.raises(ValueError):
        runner.run(0)
    runner.cancelled.set()
    assert runner.run() == 0
    assert task_state(runner).state == TaskState.READY


def test_python_module_entrypoint_can_spawn_worker_and_resume_approval(tmp_path):
    options = [sys.executable, "-m", "portfolio_agent", "--state", str(tmp_path / "cli.sqlite3")]

    def command(*args):
        result = subprocess.run(
            [*options, *args], capture_output=True, text=True, check=True, timeout=15
        )
        return json.loads(result.stdout)

    task_id = command("enqueue", "owner/project", "--key", "module")["id"]
    command("ready", task_id)
    assert command("run")["steps"] == 2
    assert command("status")[0]["state"] == "WAITING_FOR_USER"
    command("approve", task_id)
    assert command("run")["steps"] == 1
    assert command("status")[0]["state"] == "COMPLETED"
    assert len(command("checkpoints")) == 3
