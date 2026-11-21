"""Leased, bounded workflow dispatch with generation-aware reconciliation."""

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from .config import AgentConfig
from .database import Database
from .github import GitHubError
from .models import Snapshot, TaskState
from .outbox import DispatchQueue, dispatch_event, ensure_outbox, read_queue, signal, write_queue


class DispatchAPI(Protocol):
    def dispatch_workflow(
        self, repository: str, workflow: str, ref: str, generation: int
    ) -> None: ...


@dataclass(frozen=True)
class DispatchAttempt:
    generation: int
    attempt: int
    token: str
    lease_until: float


class Dispatcher:
    def __init__(
        self,
        config: AgentConfig,
        database: Database,
        api: DispatchAPI,
        clock: Callable[[], float] = time.time,
    ):
        if config.dispatch is None:
            raise ValueError("dispatch configuration required")
        self.config, self.database, self.api, self.clock = config.dispatch, database, api, clock

    @staticmethod
    def _snapshot(db: sqlite3.Connection) -> Snapshot:
        rows = db.execute("SELECT payload FROM state WHERE id=1").fetchall()
        if len(rows) != 1:
            raise ValueError("task snapshot required")
        return Snapshot.model_validate_json(rows[0][0])

    def _report(self, snapshot: Snapshot, queue: DispatchQueue, now: float) -> dict:
        tasks = list(snapshot.tasks.values())
        running = [
            task for task in tasks if task.state == TaskState.RUNNING and task.lease_until > now
        ]
        runnable = any(
            task.state == TaskState.READY
            or (task.state == TaskState.RETRY_PENDING and task.available_at <= now)
            or (task.state == TaskState.RUNNING and task.lease_until <= now)
            for task in tasks
        )
        future = [task.available_at for task in tasks if task.state == TaskState.RETRY_PENDING]
        pending = queue.generation > queue.acknowledged_generation
        next_at = None
        if queue.owner_token is not None and queue.lease_until > now:
            status, next_at = "in_flight", queue.lease_until
        elif running:
            status, next_at = "worker_active", min(task.lease_until for task in running)
        elif not runnable:
            status = "waiting_retry" if future else "idle"
            next_at = min(future) if future else None
        elif not pending:
            next_at = (queue.last_dispatched_at or 0) + self.config.redispatch_seconds
            status = (
                "reconciliation_needed"
                if queue.last_dispatched_at is None or next_at <= now
                else "awaiting_worker"
            )
        elif queue.attempts >= self.config.max_attempts:
            status = "exhausted"
        elif queue.next_attempt_at > now:
            status, next_at = "retry_pending", queue.next_attempt_at
        else:
            status = "dispatch_ready"
        return {
            "status": status,
            "queue": queue.model_dump(),
            "next_action_at": next_at,
            "target": {
                "repository": self.config.repository,
                "workflow": self.config.workflow,
                "ref": self.config.ref,
            },
        }

    def preview(self, *, audit: bool = False) -> dict | list[dict]:
        with self.database.transaction(readonly=True) as db:
            snapshot = self._snapshot(db)
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='dispatch_schema' AND type='table'"
            ).fetchone()
            if not exists:
                if audit:
                    return []
                queue = DispatchQueue(
                    id=1,
                    generation=0,
                    acknowledged_generation=0,
                    attempts=0,
                    next_attempt_at=0,
                    owner_token=None,
                    lease_until=None,
                    last_dispatched_at=None,
                    last_error=None,
                )
            else:
                versions = db.execute("SELECT version FROM dispatch_schema").fetchall()
                if len(versions) != 1 or versions[0][0] != 1:
                    raise ValueError("unsupported dispatch schema")
                if audit:
                    return [
                        dict(row)
                        for row in db.execute("SELECT * FROM dispatch_audit ORDER BY sequence")
                    ]
                queue = read_queue(db)
            return self._report(snapshot, queue, self.clock())

    def _reserve(self, *, retry_exhausted: bool = False) -> DispatchAttempt | dict:
        with self.database.transaction() as db:
            snapshot = self._snapshot(db)
            ensure_outbox(db)
            queue = read_queue(db)
            now = self.clock()
            held = queue.owner_token is not None and queue.lease_until > now
            if retry_exhausted:
                if (
                    held
                    or queue.generation <= queue.acknowledged_generation
                    or queue.attempts < self.config.max_attempts
                ):
                    raise ValueError("dispatch is not exhausted or lease is active")
                queue = signal(db, event="manual_retry", now=now)
            report = self._report(snapshot, queue, now)
            if report["status"] == "idle":
                if (
                    queue.acknowledged_generation != queue.generation
                    or queue.owner_token is not None
                ):
                    queue.acknowledged_generation = queue.generation
                    queue.owner_token = queue.lease_until = None
                    write_queue(db, queue)
                    dispatch_event(db, queue, "queue_idle", now)
                return self._report(snapshot, queue, now)
            if report["status"] == "reconciliation_needed":
                queue = signal(db, event="missed_wakeup_reconciled", now=now)
                report = self._report(snapshot, queue, now)
            if report["status"] != "dispatch_ready":
                return report
            queue.attempts += 1
            queue.owner_token = uuid4().hex
            queue.lease_until = now + self.config.lease_seconds
            delay = min(
                self.config.retry_cap_seconds,
                self.config.retry_base_seconds * 2 ** (queue.attempts - 1),
            )
            queue.next_attempt_at = now + delay
            write_queue(db, queue)
            dispatch_event(db, queue, "dispatch_reserved", now)
            return DispatchAttempt(
                queue.generation, queue.attempts, queue.owner_token, queue.lease_until
            )

    def _complete(self, attempt: DispatchAttempt, error: str | None) -> dict:
        with self.database.transaction() as db:
            queue = read_queue(db)
            now = self.clock()
            if queue.owner_token != attempt.token or queue.lease_until <= now:
                return {"status": "superseded", "generation": attempt.generation}
            newer = queue.generation > attempt.generation
            event_queue = queue.model_copy(
                update={"generation": attempt.generation, "attempts": attempt.attempt}
            )
            if error is None:
                queue.acknowledged_generation = max(
                    queue.acknowledged_generation, attempt.generation
                )
                queue.last_dispatched_at = now
            if not newer:
                queue.last_error = error
            queue.owner_token = queue.lease_until = None
            write_queue(db, queue)
            dispatch_event(
                db,
                event_queue,
                "dispatch_accepted" if error is None else "dispatch_failed",
                now,
                error,
            )
            return {
                "status": "dispatched"
                if error is None
                else "exhausted"
                if not newer and queue.attempts >= self.config.max_attempts
                else "retry_pending",
                "generation": attempt.generation,
                "attempt": attempt.attempt,
                "error": error,
                "pending_generation": queue.generation if newer else None,
                "next_attempt_at": queue.next_attempt_at,
            }

    def apply(self, *, retry_exhausted: bool = False) -> dict:
        if not self.database.is_shared:
            raise ValueError("workflow dispatch requires shared state")
        attempt = self._reserve(retry_exhausted=retry_exhausted)
        if isinstance(attempt, dict):
            return attempt
        if attempt.lease_until <= self.clock():
            return {"status": "lease_expired", "generation": attempt.generation}
        try:
            # Dispatch may be repeated after an ambiguous response. Shared worker
            # ownership, not workflow-start uniqueness, fences actual execution.
            self.api.dispatch_workflow(
                self.config.repository, self.config.workflow, self.config.ref, attempt.generation
            )
        except GitHubError as error:
            return self._complete(attempt, str(error))
        return self._complete(attempt, None)
