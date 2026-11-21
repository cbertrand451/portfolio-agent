"""Owner-fenced durable references to immutable, validated stage artifacts."""

import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from uuid import uuid4

from pydantic import ValidationError

from .artifacts import (
    ArtifactError,
    ArtifactRef,
    ArtifactStore,
    CheckpointRef,
    StageArtifact,
    reference,
)
from .config import AgentConfig
from .database import Database
from .models import Snapshot, Task
from .worker import require_owner, stage_input_hash


class Checkpoints:
    def __init__(
        self,
        config: AgentConfig,
        database: Database,
        clock: Callable[[], float] = time.time,
        *,
        initialize: bool = True,
    ):
        self.config, self.database, self.clock = config, database, clock
        if not initialize:
            return
        if not database.is_shared and config.state_path.exists():
            with closing(sqlite3.connect(config.state_path, timeout=30)) as source:
                if not source.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='checkpoint_schema' AND type='table'"
                ).fetchone():
                    backup = config.state_path.with_name(
                        f"{config.state_path.name}.before-checkpoints-{uuid4().hex}.sqlite3"
                    )
                    with closing(sqlite3.connect(backup)) as target:
                        source.backup(target)
        with database.transaction() as db:
            self._ensure(db)

    @staticmethod
    def _ensure(db):
        existed = db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='checkpoint_schema' AND type='table'"
        ).fetchone()
        db.execute("CREATE TABLE IF NOT EXISTS checkpoint_schema (version INTEGER NOT NULL)")
        versions = db.execute("SELECT version FROM checkpoint_schema").fetchall()
        if not versions and not existed:
            db.execute("INSERT INTO checkpoint_schema VALUES(1)")
        elif len(versions) != 1 or versions[0][0] != 1:
            raise ValueError("unsupported checkpoint schema")
        if existed:
            tables = {
                row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            if not {"stage_checkpoints", "checkpoint_audit"} <= tables:
                raise ValueError("incomplete checkpoint schema")
        db.execute(
            "CREATE TABLE IF NOT EXISTS stage_checkpoints "
            "(task_id TEXT NOT NULL,stage_index INTEGER NOT NULL,input_hash TEXT NOT NULL, "
            "artifact_hash TEXT NOT NULL,artifact_size INTEGER NOT NULL,outcome TEXT NOT NULL, "
            "producer_token TEXT NOT NULL,PRIMARY KEY(task_id,stage_index))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS checkpoint_audit "
            "(sequence INTEGER PRIMARY KEY,timestamp REAL NOT NULL,task_id TEXT NOT NULL, "
            "stage_index INTEGER NOT NULL,event TEXT NOT NULL,artifact_hash TEXT NOT NULL)"
        )

    def prepared(self, claim: Task, artifacts: ArtifactStore) -> StageArtifact | None:
        with self.database.transaction(readonly=True) as db:
            row = db.execute(
                "SELECT * FROM stage_checkpoints WHERE task_id=? AND stage_index=?",
                (claim.id, claim.checkpoint),
            ).fetchone()
            if row is None:
                return None
            ref = CheckpointRef.model_validate(dict(row))
        if ref.input_hash != stage_input_hash(claim):
            raise ArtifactError("checkpoint_input_mismatch")
        try:
            artifact = StageArtifact.model_validate_json(artifacts.get(ref.artifact))
            artifact.validate_for(claim)
            if artifact.result.outcome != ref.outcome:
                raise ArtifactError("checkpoint_outcome_mismatch")
            return artifact
        except ValidationError:
            raise ArtifactError("artifact_invalid_document") from None

    def register(self, claim: Task, artifact: StageArtifact, ref: ArtifactRef) -> None:
        artifact.validate_for(claim)
        if reference(artifact.encode()) != ref:
            raise ArtifactError("checkpoint_reference_mismatch")
        with self.database.transaction() as db:
            snapshot = Snapshot.model_validate_json(
                db.execute("SELECT payload FROM state WHERE id=1").fetchone()[0]
            )
            current = require_owner(snapshot, claim, self.clock())
            artifact.validate_for(current)
            existing = db.execute(
                "SELECT * FROM stage_checkpoints WHERE task_id=? AND stage_index=?",
                (claim.id, claim.checkpoint),
            ).fetchone()
            if existing:
                saved = CheckpointRef.model_validate(dict(existing))
                if (
                    saved.input_hash != artifact.input_hash
                    or saved.artifact != ref
                    or saved.outcome != artifact.result.outcome
                ):
                    raise ArtifactError("checkpoint_conflict")
                return
            db.execute(
                "INSERT INTO stage_checkpoints VALUES(?,?,?,?,?,?,?)",
                (
                    claim.id,
                    claim.checkpoint,
                    artifact.input_hash,
                    ref.digest,
                    ref.size,
                    artifact.result.outcome,
                    claim.owner_token,
                ),
            )
            db.execute(
                "INSERT INTO checkpoint_audit(timestamp,task_id,stage_index,event,artifact_hash) "
                "VALUES(?,?,?,?,?)",
                (self.clock(), claim.id, claim.checkpoint, "result_prepared", ref.digest),
            )

    def records(self, *, audit: bool = False) -> list[dict]:
        if not self.database.is_shared and not self.config.state_path.exists():
            return []
        with self.database.transaction(readonly=True) as db:
            if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='checkpoint_schema' AND type='table'"
            ).fetchone():
                return []
            versions = db.execute("SELECT version FROM checkpoint_schema").fetchall()
            if len(versions) != 1 or versions[0][0] != 1:
                raise ValueError("unsupported checkpoint schema")
            table = "checkpoint_audit" if audit else "stage_checkpoints"
            return [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
