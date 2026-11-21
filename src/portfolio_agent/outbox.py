"""Atomic, generation-aware queue wakeups stored alongside the task snapshot."""

import sqlite3
import time

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .models import Snapshot, TaskState


class DispatchQueue(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: int = Field(ge=1, le=1, strict=True)
    generation: int = Field(ge=0, le=2**63 - 1, strict=True)
    acknowledged_generation: int = Field(ge=0, strict=True)
    attempts: int = Field(ge=0, strict=True)
    next_attempt_at: float = Field(ge=0)
    owner_token: str | None
    lease_until: float | None = Field(ge=0)
    last_dispatched_at: float | None = Field(ge=0)
    last_error: str | None

    @model_validator(mode="after")
    def consistent(self):
        if self.acknowledged_generation > self.generation:
            raise ValueError("dispatch acknowledgement exceeds generation")
        if (self.owner_token is None) != (self.lease_until is None):
            raise ValueError("dispatch ownership requires a lease")
        return self


def ensure_outbox(db: sqlite3.Connection) -> None:
    existed = db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='dispatch_schema' AND type='table'"
    ).fetchone()
    db.execute("CREATE TABLE IF NOT EXISTS dispatch_schema (version INTEGER NOT NULL)")
    versions = db.execute("SELECT version FROM dispatch_schema").fetchall()
    if not versions and not existed:
        db.execute("INSERT INTO dispatch_schema VALUES(1)")
    elif len(versions) != 1 or versions[0][0] != 1:
        raise ValueError("unsupported dispatch schema")
    if existed:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"dispatch_queue", "dispatch_audit"} <= tables:
            raise ValueError("incomplete dispatch schema")
    db.execute(
        "CREATE TABLE IF NOT EXISTS dispatch_queue "
        "(id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL, "
        "acknowledged_generation INTEGER NOT NULL, attempts INTEGER NOT NULL, "
        "next_attempt_at REAL NOT NULL, owner_token TEXT, lease_until REAL, "
        "last_dispatched_at REAL, last_error TEXT)"
    )
    if not existed:
        db.execute("INSERT INTO dispatch_queue VALUES(1,0,0,0,0,NULL,NULL,NULL,NULL)")
    else:
        read_queue(db)
    db.execute(
        "CREATE TABLE IF NOT EXISTS dispatch_audit "
        "(sequence INTEGER PRIMARY KEY, timestamp REAL NOT NULL, event TEXT NOT NULL, "
        "generation INTEGER NOT NULL, attempt INTEGER NOT NULL, owner_token TEXT, error TEXT)"
    )


def read_queue(db: sqlite3.Connection) -> DispatchQueue:
    rows = db.execute("SELECT * FROM dispatch_queue").fetchall()
    if len(rows) != 1:
        raise ValueError("missing or duplicate dispatch queue")
    return DispatchQueue.model_validate(dict(rows[0]))


def write_queue(db: sqlite3.Connection, queue: DispatchQueue) -> None:
    validated = DispatchQueue.model_validate(queue.model_dump())
    db.execute(
        "UPDATE dispatch_queue SET generation=?,acknowledged_generation=?,attempts=?, "
        "next_attempt_at=?,owner_token=?,lease_until=?,last_dispatched_at=?,last_error=? "
        "WHERE id=1",
        (
            validated.generation,
            validated.acknowledged_generation,
            validated.attempts,
            validated.next_attempt_at,
            validated.owner_token,
            validated.lease_until,
            validated.last_dispatched_at,
            validated.last_error,
        ),
    )


def dispatch_event(db, queue: DispatchQueue, event: str, now: float, error: str | None = None):
    db.execute(
        "INSERT INTO dispatch_audit(timestamp,event,generation,attempt,owner_token,error) "
        "VALUES(?,?,?,?,?,?)",
        (now, event, queue.generation, queue.attempts, queue.owner_token, error),
    )


def signal(db: sqlite3.Connection, *, event: str, now: float) -> DispatchQueue:
    queue = read_queue(db)
    queue.generation += 1
    queue.attempts = 0
    queue.next_attempt_at = 0
    queue.last_error = None
    # Preserve an in-flight dispatch lease. Its acknowledgement is restricted to
    # the captured generation and cannot clear this newer producer's wakeup.
    write_queue(db, queue)
    dispatch_event(db, queue, event, now)
    return queue


def sync_wakeups(db: sqlite3.Connection, before: Snapshot, after: Snapshot) -> None:
    def eligible(snapshot):
        return {
            (task.id, task.state, task.checkpoint, task.retries, task.available_at)
            for task in snapshot.tasks.values()
            if task.state in {TaskState.READY, TaskState.RETRY_PENDING}
        }

    if eligible(after) - eligible(before):
        signal(db, event="work_became_eligible", now=time.time())
