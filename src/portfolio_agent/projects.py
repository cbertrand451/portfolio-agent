"""Project decisions composed atomically with the local or shared simulated queue."""

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from enum import StrEnum
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .commands import CommandError, PortfolioCommand, parse_authorized_command
from .config import AccountName, AgentConfig, RepositoryName
from .database import Database, LocalDatabase
from .discovery import Registry, exclusion
from .github import PublicRepository
from .models import Snapshot, TaskState
from .scheduler import Scheduler
from .store import SQLiteStateStore

TERMINAL = {TaskState.COMPLETED, TaskState.CANCELLED, TaskState.FAILED}


class ProjectState(StrEnum):
    DISCOVERED = "discovered"
    DEFERRED = "deferred"
    READY = "ready"
    DRAFT = "draft"
    PUBLISHED = "published"
    EXCLUDED = "excluded"


PROJECT_TRANSITIONS = {
    ProjectState.DISCOVERED: {ProjectState.READY, ProjectState.DEFERRED, ProjectState.EXCLUDED},
    ProjectState.DEFERRED: {ProjectState.READY, ProjectState.DRAFT, ProjectState.EXCLUDED},
    ProjectState.EXCLUDED: {ProjectState.READY, ProjectState.DRAFT, ProjectState.DEFERRED},
    ProjectState.READY: {ProjectState.DRAFT, ProjectState.DEFERRED, ProjectState.EXCLUDED},
    ProjectState.DRAFT: {
        ProjectState.READY,
        ProjectState.DEFERRED,
        ProjectState.EXCLUDED,
        ProjectState.PUBLISHED,
    },
    ProjectState.PUBLISHED: {ProjectState.DEFERRED, ProjectState.EXCLUDED},
}


class CommentContext(BaseModel):
    """Trusted local input; the REST ingress independently verifies remote provenance."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    destination: RepositoryName
    issue_number: int = Field(gt=0, le=2**63 - 1, strict=True)
    comment_id: int = Field(gt=0, le=2**63 - 1, strict=True)
    verified_actor: AccountName


class ProjectCommands:
    def __init__(self, config: AgentConfig, *, database: Database | None = None):
        if config.discovery is None:
            raise ValueError("discovery configuration required")
        self.config = config
        self.database = database or LocalDatabase(config.state_path)
        self.backup_path = None
        path = config.state_path
        # SQLite's backup API includes committed WAL data. Preserve existing state
        # before the first additive Phase 3 migration; never replace an old backup.
        if not self.database.is_shared and path.exists():
            with closing(sqlite3.connect(path, timeout=30)) as source:
                exists = source.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_schema'"
                ).fetchone()
                if not exists:
                    self.backup_path = path.with_name(
                        f"{path.name}.before-commands-{uuid4().hex}.sqlite3"
                    )
                    with closing(sqlite3.connect(self.backup_path)) as target:
                        source.backup(target)
        self.registry = Registry(path, database=self.database)
        self.store = SQLiteStateStore(path, database=self.database)
        self.scheduler = Scheduler(self.store, config)
        with self.registry.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS project_schema (version INTEGER NOT NULL)")
            versions = db.execute("SELECT version FROM project_schema").fetchall()
            if not versions:
                db.execute("INSERT INTO project_schema VALUES (1)")
            elif len(versions) != 1 or versions[0][0] != 1:
                raise ValueError("unsupported project schema")
            db.execute(
                "CREATE TABLE IF NOT EXISTS projects "
                "(repository_id INTEGER PRIMARY KEY, state TEXT NOT NULL, initial_task_id TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS project_tasks "
                "(task_id TEXT PRIMARY KEY, repository_id INTEGER NOT NULL, targets TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS project_commands "
                "(destination TEXT NOT NULL, comment_id INTEGER NOT NULL, "
                "issue_number INTEGER NOT NULL, actor TEXT NOT NULL, command TEXT NOT NULL, "
                "fingerprint TEXT NOT NULL, "
                "result TEXT NOT NULL, PRIMARY KEY(destination,comment_id))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS project_audit "
                "(sequence INTEGER PRIMARY KEY, timestamp REAL NOT NULL, "
                "repository_id INTEGER NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL, "
                "previous TEXT NOT NULL, current TEXT NOT NULL)"
            )

    @staticmethod
    def _change(db, repository_id, previous, current, event, actor):
        previous, current = ProjectState(previous), ProjectState(current)
        if current != previous and current not in PROJECT_TRANSITIONS[previous]:
            raise CommandError("invalid_project_transition")
        db.execute("UPDATE projects SET state=? WHERE repository_id=?", (current, repository_id))
        db.execute(
            "INSERT INTO project_audit(timestamp,repository_id,actor,event,previous,current) "
            "VALUES(?,?,?,?,?,?)",
            (time.time(), repository_id, actor, event, previous, current),
        )

    def _view(self, db, snapshot: Snapshot, repository_id: int) -> dict:
        project = db.execute(
            "SELECT * FROM projects WHERE repository_id=?", (repository_id,)
        ).fetchone()
        state = ProjectState(project["state"]) if project else ProjectState.DISCOVERED
        tasks = []
        for row in db.execute(
            "SELECT * FROM project_tasks WHERE repository_id=? ORDER BY rowid", (repository_id,)
        ):
            task = snapshot.tasks[row["task_id"]]
            tasks.append({**task.model_dump(mode="json"), "targets": json.loads(row["targets"])})
        # A simulation can make a draft, never a publication. Refresh lazily after
        # worker progress, atomically with the read/command that observes it.
        initial = snapshot.tasks.get(project["initial_task_id"]) if project else None
        if state == ProjectState.READY and initial and initial.checkpoint > 0:
            self._change(db, repository_id, state, ProjectState.DRAFT, "draft_started", "scheduler")
            state = ProjectState.DRAFT
        return {"repository_id": repository_id, "state": state, "tasks": tasks}

    def process(self, context: CommentContext, body: str) -> dict:
        with self.registry.transaction() as db, self.store.snapshot_in(db) as snapshot:
            return self.process_in_snapshot(db, snapshot, context, body)

    def process_in_snapshot(
        self, db: sqlite3.Connection, snapshot: Snapshot, context: CommentContext, body: str
    ) -> dict:
        """Apply inside a caller-owned transaction, including a remote response intent."""
        if not db.in_transaction:
            raise ValueError("decision requires an active transaction")
        command = parse_authorized_command(
            body, verified_actor=context.verified_actor, config=self.config.issue_commands
        )
        if command is None:
            return {"status": "ignored"}
        discovery = self.config.discovery
        destination = context.destination.casefold()
        if destination != discovery.issue_repository.casefold():
            raise CommandError("unrelated_destination")
        fingerprint = hashlib.sha256(
            json.dumps([context.issue_number, context.verified_actor.casefold(), body]).encode()
        ).hexdigest()
        previous = db.execute(
            "SELECT * FROM project_commands WHERE destination=? AND comment_id=?",
            (destination, context.comment_id),
        ).fetchone()
        if previous:
            if previous["fingerprint"] != fingerprint:
                raise CommandError("comment_identity_conflict")
            return {**json.loads(previous["result"]), "replayed": True}
        links = db.execute(
            "SELECT r.* FROM repositories r JOIN notifications n ON r.id=n.repository_id "
            "WHERE n.destination=? AND n.issue_number=? AND n.status='linked'",
            (destination, context.issue_number),
        ).fetchall()
        if len(links) != 1:
            raise CommandError("unlinked_or_ambiguous_issue")
        record = links[0]
        repository = PublicRepository.model_validate_json(record["payload"])
        repository_id = repository.id
        if command.targets and (
            not record["present"] or exclusion(repository, discovery) is not None
        ):
            raise CommandError("repository_not_eligible")
        db.execute(
            "INSERT OR IGNORE INTO projects VALUES(?,?,NULL)",
            (repository_id, ProjectState.DISCOVERED),
        )
        view = self._view(db, snapshot, repository_id)
        state = ProjectState(view["state"])
        active = [task for task in view["tasks"] if task["state"] not in TERMINAL]
        actor = context.verified_actor.casefold()
        task_id = None
        if command in {PortfolioCommand.DEFER, PortfolioCommand.IGNORE}:
            if any(task["state"] == TaskState.RUNNING for task in active):
                raise CommandError("task_is_running")
            for task in active:
                self.scheduler.decide_in_snapshot(snapshot, task["id"], "reject", actor)
            target = (
                ProjectState.DEFERRED
                if command == PortfolioCommand.DEFER
                else ProjectState.EXCLUDED
            )
            self._change(db, repository_id, state, target, command, actor)
        elif command.targets:
            if command == PortfolioCommand.READY and state == ProjectState.PUBLISHED:
                raise CommandError("project_already_published")
            initial = db.execute(
                "SELECT initial_task_id FROM projects WHERE repository_id=?", (repository_id,)
            ).fetchone()[0]
            existing = snapshot.tasks.get(initial)
            if (
                command == PortfolioCommand.READY
                and existing
                and existing.state not in {TaskState.CANCELLED, TaskState.FAILED}
            ):
                task_id = existing.id
                if state in {ProjectState.DEFERRED, ProjectState.EXCLUDED}:
                    target = ProjectState.DRAFT if existing.checkpoint else ProjectState.READY
                    self._change(db, repository_id, state, target, command, actor)
            else:
                if command != PortfolioCommand.READY and state not in {
                    ProjectState.DRAFT,
                    ProjectState.PUBLISHED,
                }:
                    raise CommandError("project_not_ready_for_update")
                if active:
                    raise CommandError("project_has_active_work")
                task = self.scheduler.enqueue_in_snapshot(
                    snapshot,
                    repository.full_name,
                    f"portfolio:{repository_id}:{destination}:{context.comment_id}",
                    actor=actor,
                )
                task_id = task.id
                self.scheduler.decide_in_snapshot(snapshot, task_id, "ready", actor)
                db.execute(
                    "INSERT INTO project_tasks VALUES(?,?,?)",
                    (task_id, repository_id, json.dumps(command.targets)),
                )
                if command == PortfolioCommand.READY:
                    db.execute(
                        "UPDATE projects SET initial_task_id=? WHERE repository_id=?",
                        (task_id, repository_id),
                    )
                    self._change(db, repository_id, state, ProjectState.READY, command, actor)
        view = self._view(db, snapshot, repository_id)
        result = {
            "status": "accepted",
            "command": command,
            "task_id": task_id,
            "replayed": False,
            **view,
        }
        # Even status and no-op ready decisions have a durable audit entry.
        self._change(db, repository_id, view["state"], view["state"], f"command:{command}", actor)
        db.execute(
            "INSERT INTO project_commands VALUES(?,?,?,?,?,?,?)",
            (
                destination,
                context.comment_id,
                context.issue_number,
                actor,
                command,
                fingerprint,
                json.dumps(result),
            ),
        )
        return result

    def projects(self) -> list[dict]:
        with self.registry.transaction() as db, self.store.snapshot_in(db) as snapshot:
            return [
                self._view(db, snapshot, row[0])
                for row in db.execute("SELECT id FROM repositories ORDER BY id").fetchall()
            ]

    def audit(self) -> list[dict]:
        with self.registry.transaction() as db:
            return [
                dict(row) for row in db.execute("SELECT * FROM project_audit ORDER BY sequence")
            ]
