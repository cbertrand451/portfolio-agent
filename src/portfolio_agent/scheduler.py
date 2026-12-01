"""Deterministic scheduling policy independent of storage and execution."""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from uuid import uuid4

from .config import AgentConfig
from .job_models import AnalysisJob, GenerationJob
from .logging import log_event
from .models import TRANSITIONS, AuditEvent, Snapshot, Task, TaskState
from .store import StateStore
from .worker import SimulatedWorker, StageResult, require_owner


class Scheduler:
    def __init__(
        self,
        store: StateStore,
        config: AgentConfig | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.store = store
        self.config = config or AgentConfig()
        self.clock = clock

    @contextmanager
    def _transaction(self) -> Iterator[Snapshot]:
        with self.store.transaction() as snapshot:
            start = len(snapshot.audit)
            yield snapshot
            events = snapshot.audit[start:]
        # Emit only committed events. The database audit remains authoritative.
        for event in events:
            log_event(event)

    def _event(
        self,
        snapshot: Snapshot,
        task: Task,
        event: str,
        actor: str,
        previous: TaskState | None = None,
    ) -> None:
        snapshot.audit.append(
            AuditEvent(
                sequence=len(snapshot.audit),
                timestamp=self.clock(),
                task_id=task.id,
                repository=task.repository,
                actor=actor,
                event=event,
                previous=previous,
                current=task.state,
                checkpoint=task.checkpoint,
                retry_count=task.retries,
            )
        )

    def _transition(
        self,
        snapshot: Snapshot,
        task: Task,
        target: TaskState,
        event: str,
        actor: str = "scheduler",
    ) -> None:
        previous = task.state
        if target not in TRANSITIONS[previous]:
            raise ValueError(f"invalid transition: {previous} -> {target}")
        task.state = target
        if target != TaskState.RUNNING:
            task.owner_token = None
            task.lease_until = None
        self._event(snapshot, task, event, actor, previous)

    def snapshot(self) -> Snapshot:
        with self.store.transaction() as snapshot:
            return snapshot.model_copy(deep=True)

    def enqueue(
        self,
        repository: str,
        key: str,
        *,
        priority: int = 0,
        fail_once: bool = False,
        analysis_job: AnalysisJob | None = None,
    ) -> Task:
        with self._transaction() as snapshot:
            return self.enqueue_in_snapshot(
                snapshot,
                repository,
                key,
                priority=priority,
                fail_once=fail_once,
                analysis_job=analysis_job,
            )

    def enqueue_in_snapshot(
        self,
        snapshot: Snapshot,
        repository: str,
        key: str,
        *,
        priority: int = 0,
        fail_once: bool = False,
        actor: str = "local-user",
        analysis_job: AnalysisJob | None = None,
        generation_job: GenerationJob | None = None,
    ) -> Task:
        """Compose enqueue with another state change in the caller's transaction."""
        for task in snapshot.tasks.values():
            if task.repository.casefold() == repository.casefold() and task.idempotency_key == key:
                if (
                    task.priority != priority
                    or task.fail_once != fail_once
                    or task.analysis_job != analysis_job
                    or task.generation_job != generation_job
                ):
                    raise ValueError("idempotency key reused with different options")
                return task.model_copy(deep=True)
        task = Task(
            id=str(uuid4()),
            repository=repository,
            idempotency_key=key,
            sequence=len(snapshot.tasks),
            priority=priority,
            fail_once=fail_once,
            analysis_job=analysis_job,
            generation_job=generation_job,
            stages=["generate", "approval"]
            if generation_job
            else ["analyze", "approval"]
            if analysis_job
            else ["analyze", "approval", "render"],
        )
        if analysis_job:
            snapshot.schema_version = max(2, snapshot.schema_version)
        if generation_job:
            snapshot.schema_version = 3
        snapshot.tasks[task.id] = task
        self._event(snapshot, task, "enqueued", actor)
        return task.model_copy(deep=True)

    def decide(self, task_id: str, decision: str, actor: str = "local-user") -> Task:
        """Trusted local CLI only; remote caller authorization belongs in Phase 3."""
        with self._transaction() as snapshot:
            return self.decide_in_snapshot(snapshot, task_id, decision, actor)

    def decide_in_snapshot(
        self, snapshot: Snapshot, task_id: str, decision: str, actor: str = "local-user"
    ) -> Task:
        """Compose a validated decision in the caller's transaction; emit no logs yet."""
        task = snapshot.tasks[task_id]
        if decision == "ready" and task.state == TaskState.QUEUED:
            self._transition(snapshot, task, TaskState.READY, "initial_approval", actor)
        elif decision == "approve" and task.state == TaskState.WAITING_FOR_USER:
            if task.generation_job is not None:
                raise ValueError("content requires explicit digest-bound approval")
            self._transition(snapshot, task, TaskState.READY, "stage_approved", actor)
        elif decision == "reject" and task.state in {
            TaskState.QUEUED,
            TaskState.READY,
            TaskState.WAITING_FOR_USER,
            TaskState.RETRY_PENDING,
        }:
            self._transition(snapshot, task, TaskState.CANCELLED, "rejected", actor)
        else:
            raise ValueError(f"cannot {decision} a task in {task.state}")
        return task.model_copy(deep=True)

    def _retry(self, snapshot: Snapshot, task: Task, reason: str) -> None:
        task.last_error = reason  # Fixed safe error codes; never exception text.
        if task.retries >= self.config.max_retries:
            self._transition(snapshot, task, TaskState.FAILED, "retries_exhausted")
            return
        task.retries += 1
        delay = min(
            self.config.retry_cap_seconds, self.config.retry_base_seconds * 2 ** (task.retries - 1)
        )
        task.available_at = self.clock() + delay
        self._transition(snapshot, task, TaskState.RETRY_PENDING, reason)

    def claim(self) -> Task | None:
        """Recover expired claims, promote due retries, and atomically claim one stage."""
        with self._transaction() as snapshot:
            now = self.clock()
            for task in snapshot.tasks.values():
                if task.state == TaskState.RUNNING and (task.lease_until or 0) <= now:
                    self._retry(snapshot, task, "lease_expired")
                if task.state == TaskState.RETRY_PENDING and task.available_at <= now:
                    self._transition(snapshot, task, TaskState.READY, "retry_due")
            if any(task.state == TaskState.RUNNING for task in snapshot.tasks.values()):
                return None
            ready = [task for task in snapshot.tasks.values() if task.state == TaskState.READY]
            if not ready:
                return None
            task = min(ready, key=lambda task: (-task.priority, task.sequence))
            task.owner_token = str(uuid4())
            task.lease_until = now + self.config.lease_seconds
            self._transition(snapshot, task, TaskState.RUNNING, "claimed")
            return task.model_copy(deep=True)

    def _owned(self, snapshot: Snapshot, claim: Task) -> Task:
        return require_owner(snapshot, claim, self.clock())

    def renew(self, claim: Task) -> Task:
        """Extend only a currently live matching owner; never revive an old claim."""
        with self._transaction() as snapshot:
            task = self._owned(snapshot, claim)
            task.lease_until = max(task.lease_until, self.clock() + self.config.lease_seconds)
            self._event(snapshot, task, "lease_renewed", "worker")
            return task.model_copy(deep=True)

    def yield_claim(self, claim: Task, reason: str = "job_budget_yield") -> None:
        if reason not in {"job_budget_yield", "worker_cancelled"}:
            raise ValueError("invalid yield reason")
        with self._transaction() as snapshot:
            task = self._owned(snapshot, claim)
            self._transition(snapshot, task, TaskState.READY, reason, "worker")

    def finish(
        self, claim: Task, result: StageResult, *, failure_code: str = "worker_failure"
    ) -> None:
        if failure_code not in {
            "worker_failure",
            "stage_timeout",
            "invalid_worker_result",
            "source_rate_limited",
            "source_read_failure",
            "generation_failed",
        }:
            raise ValueError("invalid worker failure code")
        with self._transaction() as snapshot:
            task = self._owned(snapshot, claim)
            if result.outcome == "failure":
                if failure_code == "worker_failure" and not (
                    task.analysis_job or task.generation_job
                ):
                    task.simulated_failure_seen = True
                self._retry(snapshot, task, failure_code)
                return
            if result.outcome == "approval" and (
                task.checkpoint >= len(task.stages) or task.stages[task.checkpoint] != "approval"
            ):
                raise ValueError("unexpected approval result")
            if task.checkpoint < len(task.stages):
                stage = task.stages[task.checkpoint]
                if stage == "approval" and result.outcome != "approval":
                    raise ValueError("approval stage cannot be skipped")
                if result.output is not None:
                    task.outputs[f"{task.checkpoint}:{stage}"] = result.output
                task.checkpoint += 1
            task.last_error = None
            target = (
                TaskState.WAITING_FOR_USER
                if result.outcome == "approval"
                else TaskState.COMPLETED
                if task.checkpoint == len(task.stages)
                else TaskState.READY
            )
            self._transition(snapshot, task, target, "stage_checkpointed")

    def tick(self, worker: SimulatedWorker | None = None) -> bool:
        task = self.claim()
        if task is None:
            return False
        # A remote commit can take time. A once-valid claim must still be live
        # before execution starts; finish() independently fences the result.
        if task.lease_until is None or task.lease_until <= self.clock():
            raise ValueError("worker claim expired before execution")
        try:
            result = (worker or SimulatedWorker()).execute(task)
        except Exception:
            result = StageResult("failure")
        self.finish(task, result)
        return True

    def run(self, max_steps: int = 100, monotonic: Callable[[], float] = time.monotonic) -> int:
        """Drain eligible stages, stopping at idle, step limit, or budget. Never sleep."""
        if max_steps < 1:
            raise ValueError("max_steps must be positive")
        deadline = monotonic() + self.config.job_budget_seconds
        steps = 0
        while steps < max_steps and monotonic() < deadline and self.tick():
            steps += 1
        return steps
