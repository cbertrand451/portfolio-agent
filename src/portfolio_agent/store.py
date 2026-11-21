"""Transactional local persistence behind an interchangeable state-store contract."""

import sqlite3
from collections.abc import Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from .database import Database, LocalDatabase
from .models import Snapshot
from .outbox import ensure_outbox, sync_wakeups


class StateStore(Protocol):
    """Transactions serialize read/modify/write; exceptions roll back all changes.

    Implementations must give callers an isolated snapshot and commit atomically.
    """

    def transaction(self) -> AbstractContextManager[Snapshot]: ...


class SQLiteStateStore:
    """Versioned task snapshot, composed with a local or shared Database.

    The default local Database uses BEGIN IMMEDIATE. SharedDatabase owns remote
    commit confirmation; path is not a fallback or cache in that mode.
    """

    def __init__(self, path: Path, *, database: Database | None = None):
        self.path = path
        self.database = database or LocalDatabase(path)
        if not self.database.is_shared and path.exists():
            with closing(sqlite3.connect(path, timeout=30)) as original:
                exists = original.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='dispatch_schema'"
                ).fetchone()
                if not exists:
                    backup = path.with_name(f"{path.name}.before-dispatch-{uuid4().hex}.sqlite3")
                    with closing(sqlite3.connect(backup)) as target:
                        original.backup(target)
        with self.database.transaction() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS state "
                "(id INTEGER PRIMARY KEY CHECK (id = 1), payload TEXT NOT NULL)"
            )
            connection.execute(
                "INSERT OR IGNORE INTO state VALUES (1, ?)", (Snapshot().model_dump_json(),)
            )
            ensure_outbox(connection)

    @contextmanager
    def snapshot_in(self, connection: sqlite3.Connection) -> Iterator[Snapshot]:
        """Edit the snapshot inside an existing transaction; caller owns commit/rollback."""
        if not connection.in_transaction:
            raise ValueError("snapshot requires an active transaction")
        row = connection.execute("SELECT payload FROM state WHERE id = 1").fetchone()
        if row is None:
            raise ValueError("missing state snapshot")
        snapshot = Snapshot.model_validate_json(row[0])
        before = snapshot.model_dump_json()
        yield snapshot
        validated = Snapshot.model_validate(snapshot.model_dump())
        if validated.model_dump_json() != before:
            connection.execute(
                "UPDATE state SET payload = ? WHERE id = 1", (validated.model_dump_json(),)
            )
            sync_wakeups(connection, Snapshot.model_validate_json(before), validated)

    @contextmanager
    def transaction(self) -> Iterator[Snapshot]:
        with self.database.transaction() as connection:
            with self.snapshot_in(connection) as snapshot:
                yield snapshot
