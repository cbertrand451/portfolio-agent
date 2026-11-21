"""Bounded trusted-stage processes, supervised by a renewing parent owner."""

import contextlib
import multiprocessing
import os
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import Connection

from pydantic import ValidationError

from .artifacts import MAX_RESULT_BYTES, ArtifactError, ArtifactStore, ResultData, StageArtifact
from .checkpoints import Checkpoints
from .models import Task
from .scheduler import Scheduler
from .worker import SimulatedWorker, StageResult


class ExecutionError(Exception):
    """A control-plane failure; leave ownership to expire rather than guess."""


def _execute(connection: Connection, worker: SimulatedWorker, task: Task) -> None:
    # Defense in depth for trusted stages, not an OS security boundary.
    for name in tuple(os.environ):
        if any(part in name.upper() for part in ("TOKEN", "SECRET", "PASSWORD", "API_KEY")):
            os.environ.pop(name, None)
    try:
        with (
            open(os.devnull, "w") as sink,
            contextlib.redirect_stdout(sink),
            contextlib.redirect_stderr(sink),
        ):
            result = worker.execute(task)
            value = (
                ResultData(outcome=result.outcome, output=result.output).model_dump_json().encode()
            )
        if len(value) > MAX_RESULT_BYTES:
            value = b'{"outcome":"invalid"}'
    except (ValidationError, AttributeError):
        value = b'{"outcome":"invalid"}'
    except BaseException:
        value = b'{"outcome":"failure"}'
    try:
        connection.send_bytes(value)
    finally:
        connection.close()


class LeaseKeeper:
    def __init__(self, scheduler: Scheduler, claim: Task):
        self.scheduler, self.claim = scheduler, claim
        self.error = False
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        interval = min(
            self.scheduler.config.execution.heartbeat_seconds,
            self.scheduler.config.lease_seconds / 3,
        )
        while not self.stop_event.wait(interval):
            try:
                self.claim = self.scheduler.renew(self.claim)
            except Exception:
                self.error = True
                return

    def check(self) -> None:
        if self.error or (self.claim.lease_until or 0) <= self.scheduler.clock():
            raise ExecutionError("worker_lease_unconfirmed")

    def start(self) -> None:
        self.check()
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.thread.join(self.scheduler.config.execution.stop_grace_seconds)
        if self.thread.is_alive():
            raise ExecutionError("worker_heartbeat_unresolved")
        self.check()


class BoundedRunner:
    def __init__(
        self,
        scheduler: Scheduler,
        checkpoints: Checkpoints,
        artifacts: ArtifactStore,
        *,
        worker: SimulatedWorker | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        cancelled: threading.Event | None = None,
    ):
        self.scheduler, self.checkpoints, self.artifacts = scheduler, checkpoints, artifacts
        self.worker, self.monotonic = worker or SimulatedWorker(), monotonic
        self.cancelled = cancelled or threading.Event()

    def _stage(self, claim: Task, keeper: LeaseKeeper, deadline: float) -> tuple[StageResult, str]:
        if self.monotonic() >= deadline:
            return StageResult("failure"), "stage_timeout"
        context = multiprocessing.get_context("spawn")
        receive, send = context.Pipe(duplex=False)
        process = context.Process(target=_execute, args=(send, self.worker, claim), daemon=True)
        try:
            process.start()
            send.close()
            while True:
                keeper.check()
                if self.cancelled.is_set():
                    return StageResult("failure"), "worker_cancelled"
                remaining = deadline - self.monotonic()
                if remaining <= 0:
                    return StageResult("failure"), "stage_timeout"
                try:
                    readable = receive.poll(min(0.02, remaining))
                except (EOFError, OSError):
                    # Windows may report a closed child pipe from poll(), before recv().
                    return StageResult("failure"), "worker_failure"
                if readable:
                    try:
                        result = ResultData.model_validate_json(
                            receive.recv_bytes(MAX_RESULT_BYTES)
                        )
                    except (EOFError, BrokenPipeError, ConnectionResetError):
                        return StageResult("failure"), "worker_failure"
                    except (ValidationError, OSError):
                        return StageResult("failure"), "invalid_worker_result"
                    return result.stage_result(), "worker_failure"
                if not process.is_alive():
                    return StageResult("failure"), "worker_failure"
        finally:
            send.close()
            receive.close()
            if process.pid is not None:
                grace = self.scheduler.config.execution.stop_grace_seconds
                process.join(0.02)
                if process.is_alive():
                    process.terminate()
                    process.join(grace)
                if process.is_alive():
                    process.kill()
                    process.join(grace)
                if process.is_alive():
                    raise ExecutionError("worker_stop_unconfirmed")
                process.close()

    def run(self, max_steps: int = 100) -> int:
        if max_steps < 1:
            raise ValueError("max_steps must be positive")
        config = self.scheduler.config
        deadline = self.monotonic() + config.job_budget_seconds
        reserve = min(config.execution.commit_reserve_seconds, config.job_budget_seconds / 10)
        steps = 0
        while steps < max_steps and self.monotonic() < deadline - reserve:
            if self.cancelled.is_set():
                break
            claim = self.scheduler.claim()
            if claim is None:
                break
            keeper = LeaseKeeper(self.scheduler, claim)
            keeper.start()
            reason = "worker_failure"
            artifact = None
            interrupted = False
            try:
                if claim.checkpoint == len(claim.stages):
                    result = StageResult("completed")
                else:
                    artifact = self.checkpoints.prepared(claim, self.artifacts)
                    if artifact is not None:
                        result = artifact.result.stage_result()
                    else:
                        stage_deadline = min(
                            deadline - reserve,
                            self.monotonic() + config.execution.stage_timeout_seconds,
                        )
                        result, reason = self._stage(claim, keeper, stage_deadline)
                        if reason == "stage_timeout" and stage_deadline == deadline - reserve:
                            reason = "job_budget_yield"
                        if result.outcome != "failure":
                            try:
                                artifact = StageArtifact.create(claim, result)
                            except (ArtifactError, ValidationError):
                                result, reason = StageResult("failure"), "invalid_worker_result"
                    if artifact is not None:
                        ref = self.artifacts.put(artifact.encode())
                keeper.check()
            except KeyboardInterrupt:
                interrupted = True
                reason = "worker_cancelled"
            finally:
                # Never race a main-thread commit against a still-running heartbeat.
                keeper.stop()
            claim = self.scheduler.renew(claim)
            if (
                interrupted
                or self.cancelled.is_set()
                or reason in {"worker_cancelled", "job_budget_yield"}
            ):
                self.scheduler.yield_claim(
                    claim, "worker_cancelled" if interrupted or self.cancelled.is_set() else reason
                )
                if interrupted:
                    raise KeyboardInterrupt
                break
            if artifact is not None:
                self.checkpoints.register(claim, artifact, ref)
            self.scheduler.finish(claim, result, failure_code=reason)
            steps += 1
        return steps
