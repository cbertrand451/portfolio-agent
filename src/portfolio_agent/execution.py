"""Bounded trusted-stage processes, supervised by a renewing parent owner."""

import contextlib
import multiprocessing
import os
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import Connection

from pydantic import ValidationError

from .analysis import AnalysisError
from .artifacts import (
    MAX_ANALYSIS_RESULT_BYTES,
    MAX_RESULT_BYTES,
    ArtifactError,
    ArtifactStore,
    ResultData,
    StageArtifact,
)
from .checkpoints import Checkpoints
from .generation_jobs import (
    ContentReviewWorker,
    DraftResultError,
    GenerationWorker,
    generation_source,
    persist_draft,
    read_draft,
)
from .github import GitHubClient, GitHubError
from .jobs import (
    AnalysisResultError,
    AnalysisWorker,
    ReviewWorker,
    persist_report,
    read_report,
    validate_current,
)
from .models import Task
from .scheduler import Scheduler
from .source import GitHubAnalyzer
from .worker import SimulatedWorker, StageResult


class ExecutionError(Exception):
    """A control-plane failure; leave ownership to expire rather than guess."""


class PreparationStop(Exception):
    """A bounded source-acquisition cancellation; not a storage failure."""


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
                ResultData(
                    outcome=result.outcome,
                    output=result.output,
                    analysis=result.analysis,
                    draft=result.draft,
                )
                .model_dump_json()
                .encode()
            )
        if len(value) > (
            MAX_ANALYSIS_RESULT_BYTES
            if task.analysis_job or task.generation_job
            else MAX_RESULT_BYTES
        ):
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
        source_api=None,
    ):
        self.scheduler, self.checkpoints, self.artifacts = scheduler, checkpoints, artifacts
        self.worker, self.monotonic = worker or SimulatedWorker(), monotonic
        self.cancelled = cancelled or threading.Event()
        self.source_api, self.captured = source_api, None
        self.generation_report = None

    def _stage(self, claim: Task, keeper: LeaseKeeper, deadline: float) -> tuple[StageResult, str]:
        if self.monotonic() >= deadline:
            return StageResult("failure"), "stage_timeout"
        worker = self.worker
        if claim.generation_job is not None:
            worker = (
                GenerationWorker(self.generation_report)
                if claim.stages[claim.checkpoint] == "generate"
                else ContentReviewWorker()
            )
        if claim.analysis_job is not None:
            job = claim.analysis_job
            validate_current(job)
            if claim.stages[claim.checkpoint] == "analyze":

                def control():
                    keeper.check()
                    if self.cancelled.is_set():
                        raise PreparationStop("worker_cancelled")
                    if self.monotonic() >= deadline:
                        raise PreparationStop("stage_timeout")

                api = self.source_api or GitHubClient.from_environment(
                    token_variable="PORTFOLIO_SOURCE_TOKEN"
                )
                try:
                    self.captured = GitHubAnalyzer(
                        api, job.analysis_limits, job.source_limits
                    ).capture(
                        job.repository,
                        job.commit_sha,
                        expected=(job.repository_id, job.commit_sha, job.tree_sha),
                        check_external=control,
                    )
                except PreparationStop as error:
                    return StageResult("failure"), str(error)
                except (AnalysisError, GitHubError, ValidationError) as error:
                    reason = (
                        "source_rate_limited"
                        if isinstance(error, GitHubError) and str(error) == "github_rate_limited"
                        else "source_read_failure"
                    )
                    return StageResult("failure"), reason
                worker = AnalysisWorker(self.captured)
            else:
                worker = ReviewWorker()
        context = multiprocessing.get_context("spawn")
        receive, send = context.Pipe(duplex=False)
        process = context.Process(target=_execute, args=(send, worker, claim), daemon=True)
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
                            receive.recv_bytes(
                                MAX_ANALYSIS_RESULT_BYTES
                                if claim.analysis_job or claim.generation_job
                                else MAX_RESULT_BYTES
                            )
                        )
                    except (EOFError, BrokenPipeError, ConnectionResetError):
                        return StageResult("failure"), "worker_failure"
                    except (ValidationError, OSError):
                        return StageResult("failure"), "invalid_worker_result"
                    return result.stage_result(), (
                        "generation_failed"
                        if claim.generation_job and result.outcome == "failure"
                        else "worker_failure"
                    )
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
            self.captured = None
            self.generation_report = None
            try:
                if claim.generation_job:
                    self.generation_report = generation_source(
                        claim, self.scheduler.store.database, self.artifacts
                    )
                    if claim.checkpoint > 0:
                        read_draft(
                            claim,
                            self.scheduler.store.database,
                            self.artifacts,
                            report=self.generation_report,
                        )
                if claim.analysis_job:
                    validate_current(claim.analysis_job)
                    if claim.checkpoint > 0:
                        read_report(claim, self.artifacts)
                if claim.checkpoint == len(claim.stages):
                    result = StageResult("completed")
                else:
                    artifact = self.checkpoints.prepared(claim, self.artifacts)
                    if artifact is not None:
                        if claim.analysis_job and claim.checkpoint == 0:
                            read_report(claim, self.artifacts, artifact.result.output)
                        if claim.generation_job and claim.checkpoint == 0:
                            read_draft(
                                claim,
                                self.scheduler.store.database,
                                self.artifacts,
                                artifact.result.output,
                                self.generation_report,
                            )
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
                                if claim.analysis_job and claim.checkpoint == 0:
                                    result = persist_report(
                                        claim, result, self.captured, self.artifacts
                                    )
                                if claim.generation_job and claim.checkpoint == 0:
                                    result = persist_draft(
                                        claim, result, self.generation_report, self.artifacts
                                    )
                                artifact = StageArtifact.create(claim, result)
                            except (AnalysisResultError, DraftResultError, ValidationError):
                                result, reason = StageResult("failure"), "invalid_worker_result"
                            except ArtifactError as error:
                                if str(error) != "artifact_stage_mismatch":
                                    raise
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
