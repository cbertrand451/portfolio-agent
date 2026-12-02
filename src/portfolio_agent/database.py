"""Local and shared whole-database units of work, with verified materialization."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Protocol

from pydantic import ValidationError

from .artifacts import CheckpointRef
from .github import PublicRepository
from .models import Snapshot
from .outbox import read_queue
from .shared import MAX_DATABASE_BYTES, SharedSnapshotStore, SharedStateError

# Column inventory and primary-key order for the existing version-1 families.
# No executable views, triggers, virtual tables, foreign keys or custom indexes
# are part of the application format.
TABLES = {
    "state": ("id payload", "id"),
    "discovery_schema": ("version", ""),
    "repositories": ("id account payload present observed_at", "id"),
    "notifications": ("repository_id destination status issue_number", "repository_id destination"),
    "discovery_audit": ("sequence timestamp event repository_id destination", "sequence"),
    "project_schema": ("version", ""),
    "projects": ("repository_id state initial_task_id", "repository_id"),
    "project_tasks": ("task_id repository_id targets", "task_id"),
    "project_commands": (
        "destination comment_id issue_number actor command fingerprint result",
        "destination comment_id",
    ),
    "project_audit": ("sequence timestamp repository_id actor event previous current", "sequence"),
    "comment_schema": ("version", ""),
    "comment_receipts": (
        "destination comment_id issue_number fingerprint result response_body "
        "delivery_status responder_id response_id",
        "destination comment_id",
    ),
    "comment_audit": ("sequence timestamp destination comment_id event", "sequence"),
    "dispatch_schema": ("version", ""),
    "dispatch_queue": (
        "id generation acknowledged_generation attempts next_attempt_at owner_token "
        "lease_until last_dispatched_at last_error",
        "id",
    ),
    "dispatch_audit": ("sequence timestamp event generation attempt owner_token error", "sequence"),
    "checkpoint_schema": ("version", ""),
    "stage_checkpoints": (
        "task_id stage_index input_hash artifact_hash artifact_size outcome producer_token",
        "task_id stage_index",
    ),
    "checkpoint_audit": ("sequence timestamp task_id stage_index event artifact_hash", "sequence"),
    "design_schema": ("version", ""),
    "design_reviews": ("package_sha256 payload", "package_sha256"),
    "design_audit": ("sequence package_sha256 event timestamp", "sequence"),
    "scene_design_schema": ("version", ""),
    "scene_design_reviews": ("package_sha256 payload", "package_sha256"),
    "scene_design_audit": ("sequence package_sha256 event timestamp", "sequence"),
    "card_design_schema": ("version", ""),
    "card_design_reviews": ("package_sha256 payload", "package_sha256"),
    "card_design_audit": ("sequence package_sha256 event timestamp", "sequence"),
    "publication_schema": ("version", ""),
    "publication_requests": ("request_sha256 payload", "request_sha256"),
    "publication_audit": ("sequence request_sha256 event timestamp", "sequence"),
    "release_schema": ("version", ""),
    "publication_releases": ("authorization_sha256 payload", "authorization_sha256"),
    "release_audit": ("sequence authorization_sha256 event timestamp", "sequence"),
    "feedback_schema": ("version", ""),
    "feedback_entries": ("sequence entry_sha256 payload", "sequence"),
}
FAMILIES = {
    "discovery_schema": {"discovery_schema", "repositories", "notifications", "discovery_audit"},
    "project_schema": {
        "project_schema",
        "projects",
        "project_tasks",
        "project_commands",
        "project_audit",
    },
    "comment_schema": {"comment_schema", "comment_receipts", "comment_audit"},
    "dispatch_schema": {"dispatch_schema", "dispatch_queue", "dispatch_audit"},
    "checkpoint_schema": {"checkpoint_schema", "stage_checkpoints", "checkpoint_audit"},
    "design_schema": {"design_schema", "design_reviews", "design_audit"},
    "scene_design_schema": {"scene_design_schema", "scene_design_reviews", "scene_design_audit"},
    "card_design_schema": {"card_design_schema", "card_design_reviews", "card_design_audit"},
    "publication_schema": {"publication_schema", "publication_requests", "publication_audit"},
    "release_schema": {"release_schema", "publication_releases", "release_audit"},
    "feedback_schema": {"feedback_schema", "feedback_entries"},
}
PROJECT_STATES = {"discovered", "deferred", "ready", "draft", "published", "excluded"}


class Database(Protocol):
    is_shared: bool

    def transaction(
        self, *, readonly: bool = False
    ) -> AbstractContextManager[sqlite3.Connection]: ...


def _connection(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    target = path.resolve().as_uri() + "?mode=ro" if readonly else str(path)
    db = sqlite3.connect(target, uri=readonly, timeout=30)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        if readonly:
            db.execute("PRAGMA query_only=ON")
    except BaseException:
        db.close()
        raise
    return db


class LocalDatabase:
    is_shared = False

    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def transaction(self, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
        if not readonly:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        db = _connection(self.path, readonly=readonly)
        try:
            db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()


def validate_database(db: sqlite3.Connection) -> list[str]:
    """Reject unsupported/corrupt application images before running any policy."""
    try:
        objects = db.execute("SELECT name,type,sql FROM sqlite_master").fetchall()
        names = set()
        for obj in objects:
            if (
                obj["type"] == "index"
                and obj["name"].startswith("sqlite_autoindex_")
                and obj["sql"] is None
            ):
                continue
            if (
                obj["type"] != "table"
                or obj["name"] not in TABLES
                or "VIRTUAL" in (obj["sql"] or "").upper()
            ):
                raise SharedStateError("shared_database_unsupported_schema")
            names.add(obj["name"])
        if not names:
            raise SharedStateError("shared_database_empty")
        for name in names:
            columns, primary = TABLES[name]
            info = db.execute(f"PRAGMA table_xinfo({name})").fetchall()
            keys = [row["name"] for row in sorted(info, key=lambda row: row["pk"]) if row["pk"]]
            if (
                [row["name"] for row in info] != columns.split()
                or keys != primary.split()
                or any(row["hidden"] or row["dflt_value"] is not None for row in info)
                or db.execute(f"PRAGMA foreign_key_list({name})").fetchall()
            ):
                raise SharedStateError("shared_database_unsupported_schema")
        for marker, family in FAMILIES.items():
            if names & family:
                if not family <= names:
                    raise SharedStateError("shared_database_incomplete_schema")
                versions = db.execute(f"SELECT version FROM {marker}").fetchall()
                if len(versions) != 1 or type(versions[0][0]) is not int or versions[0][0] != 1:
                    raise SharedStateError("shared_database_unsupported_version")
        if "project_schema" in names and not {"state", "discovery_schema"} <= names:
            raise SharedStateError("shared_database_incomplete_schema")
        if "comment_schema" in names and "project_schema" not in names:
            raise SharedStateError("shared_database_incomplete_schema")
        if [row[0] for row in db.execute("PRAGMA quick_check(1)")] != ["ok"]:
            raise SharedStateError("shared_database_corrupt")
        snapshot = Snapshot()
        if "feedback_schema" in names:
            from .feedback import read_entries

            try:
                read_entries(db)
            except ValueError:
                raise SharedStateError("shared_database_invalid_feedback") from None
        if "state" in names:
            rows = db.execute("SELECT id,payload FROM state").fetchall()
            if len(rows) != 1 or rows[0][0] != 1:
                raise SharedStateError("shared_database_invalid_state")
            snapshot = Snapshot.model_validate_json(rows[0][1])
        if "dispatch_schema" in names:
            if "state" not in names:
                raise SharedStateError("shared_database_incomplete_schema")
            read_queue(db)
        if "checkpoint_schema" in names:
            if "state" not in names:
                raise SharedStateError("shared_database_incomplete_schema")
            for row in db.execute("SELECT * FROM stage_checkpoints"):
                ref = CheckpointRef.model_validate(dict(row))
                task = snapshot.tasks.get(ref.task_id)
                if task is None or ref.stage_index >= len(task.stages):
                    raise SharedStateError("shared_database_invalid_checkpoint")
        for prefix in ("design", "scene_design", "card_design"):
            if prefix + "_schema" not in names:
                continue
            from .design_models import DesignReview

            review_model = DesignReview
            if prefix == "scene_design":
                from .scene_reviews import SceneDesignReview

                review_model = SceneDesignReview
            elif prefix == "card_design":
                from .card_reviews import CardDesignReview

                review_model = CardDesignReview
            if "state" not in names:
                raise SharedStateError("shared_database_incomplete_schema")
            reviews = {}
            for row in db.execute(f"SELECT * FROM {prefix}_reviews"):
                review = review_model.model_validate_json(row["payload"])
                task = snapshot.tasks.get(review.generation_task_id)
                if (
                    row["package_sha256"] != review.package_sha256
                    or task is None
                    or task.generation_job is None
                    or task.state.value != "COMPLETED"
                    or task.repository != review.repository
                    or ("card" if prefix == "card_design" else "case_study")
                    not in task.generation_job.targets
                    or task.reviewed_draft_sha256 != review.approved_draft_sha256
                ):
                    raise SharedStateError("shared_database_invalid_design_review")
                reviews[review.package_sha256] = review
            events = {digest: [] for digest in reviews}
            for row in db.execute(f"SELECT * FROM {prefix}_audit ORDER BY sequence"):
                if (
                    row["package_sha256"] not in reviews
                    or type(row["sequence"]) is not int
                    or row["sequence"] <= 0
                ):
                    raise SharedStateError("shared_database_invalid_design_review")
                events[row["package_sha256"]].append((row["event"], row["timestamp"]))
            for digest, review in reviews.items():
                expected = [("prepared", review.registered_at)]
                if review.state != "awaiting_design_review":
                    expected.append((review.state, review.decided_at))
                if events[digest] != expected:
                    raise SharedStateError("shared_database_invalid_design_review")
        if "publication_schema" in names:
            from .pages import PageError
            from .publication_prs import validate_publication_rows

            if "state" not in names:
                raise SharedStateError("shared_database_incomplete_schema")
            try:
                validate_publication_rows(db)
            except PageError:
                raise SharedStateError("shared_database_invalid_publication") from None
        if "release_schema" in names:
            from .pages import PageError
            from .releases import validate_release_rows

            if "publication_schema" not in names:
                raise SharedStateError("shared_database_incomplete_schema")
            try:
                validate_release_rows(db)
            except PageError:
                raise SharedStateError("shared_database_invalid_release") from None
        repository_ids = set()
        if "repositories" in names:
            for row in db.execute("SELECT * FROM repositories"):
                repository = PublicRepository.model_validate_json(row["payload"])
                if repository.id != row["id"] or row["present"] not in {0, 1}:
                    raise SharedStateError("shared_database_invalid_registry")
                repository_ids.add(repository.id)
            for row in db.execute("SELECT * FROM notifications"):
                if (
                    row["repository_id"] not in repository_ids
                    or row["status"] not in {"linked", "uncertain"}
                    or (row["status"] == "linked" and not row["issue_number"])
                ):
                    raise SharedStateError("shared_database_invalid_registry")
        if "projects" in names:
            for row in db.execute("SELECT * FROM projects"):
                if (
                    row["repository_id"] not in repository_ids
                    or row["state"] not in PROJECT_STATES
                    or (
                        row["initial_task_id"] is not None
                        and row["initial_task_id"] not in snapshot.tasks
                    )
                ):
                    raise SharedStateError("shared_database_invalid_project")
            for row in db.execute("SELECT * FROM project_tasks"):
                targets = json.loads(row["targets"])
                if (
                    row["task_id"] not in snapshot.tasks
                    or row["repository_id"] not in repository_ids
                    or not isinstance(targets, list)
                    or not targets
                    or len(set(targets)) != len(targets)
                    or not set(targets) <= {"case_study", "card"}
                ):
                    raise SharedStateError("shared_database_invalid_project")
                task = snapshot.tasks[row["task_id"]]
                if task.analysis_job and (
                    task.analysis_job.repository_id != row["repository_id"]
                    or task.analysis_job.targets != tuple(sorted(targets))
                ):
                    raise SharedStateError("shared_database_invalid_project")
                if task.generation_job and (
                    task.generation_job.analysis_job.repository_id != row["repository_id"]
                    or task.generation_job.targets != tuple(sorted(targets))
                ):
                    raise SharedStateError("shared_database_invalid_project")
        if "comment_receipts" in names:
            for row in db.execute("SELECT * FROM comment_receipts"):
                if (
                    row["delivery_status"] not in {"pending", "uncertain", "delivered"}
                    or not isinstance(json.loads(row["result"]), dict)
                    or (row["delivery_status"] != "pending" and row["responder_id"] is None)
                    or (row["delivery_status"] == "delivered" and row["response_id"] is None)
                ):
                    raise SharedStateError("shared_database_invalid_receipt")
        return sorted(names)
    except (sqlite3.Error, ValidationError, ValueError, TypeError):
        raise SharedStateError("shared_database_invalid") from None


class SharedDatabase:
    """One isolated work file per transaction; no local fallback and no replay."""

    is_shared = True

    def __init__(self, backend: SharedSnapshotStore):
        self.backend = backend

    @contextmanager
    def transaction(self, *, readonly: bool = False) -> Iterator[sqlite3.Connection]:
        prior = self.backend.load()
        if prior.database is None:
            raise SharedStateError("shared_database_not_initialized")
        with TemporaryDirectory(prefix="portfolio-shared-") as directory:
            path = Path(directory) / "work.sqlite3"
            path.write_bytes(prior.database)
            try:
                db = _connection(path)
            except sqlite3.Error:
                raise SharedStateError("shared_database_invalid") from None
            try:
                validate_database(db)
                db.execute("PRAGMA journal_mode=DELETE")
                if readonly:
                    db.execute("PRAGMA query_only=ON")
                schema_before = db.execute("PRAGMA schema_version").fetchone()[0]
                changes_before = db.total_changes
                db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
                yield db
                validate_database(db)
                changed = (
                    db.total_changes != changes_before
                    or db.execute("PRAGMA schema_version").fetchone()[0] != schema_before
                )
                db.commit()
                if changed:
                    self.backend.compare_and_swap(prior, path.read_bytes())
            except BaseException:
                db.rollback()
                raise
            finally:
                db.close()

    def initialize(self, source: Path | None, *, apply: bool = False) -> dict:
        """Explicit bootstrap only; refuse to replace any established remote image."""
        prior = self.backend.load()
        if prior.revision is not None or prior.database is not None:
            raise SharedStateError("shared_database_already_initialized")
        with TemporaryDirectory(prefix="portfolio-bootstrap-") as directory:
            path = Path(directory) / "initial.sqlite3"
            if source is None:
                # Import here avoids the database/store dependency cycle.
                from .store import SQLiteStateStore

                SQLiteStateStore(path)
            else:
                if not source.is_file():
                    raise SharedStateError("shared_database_source_missing")
                try:
                    with closing(_connection(source, readonly=True)) as original:
                        with closing(sqlite3.connect(path)) as target:
                            original.backup(target)
                except sqlite3.Error:
                    raise SharedStateError("shared_database_invalid") from None
            with closing(_connection(path)) as db:
                tables = validate_database(db)
                db.execute("PRAGMA journal_mode=DELETE")
            image = path.read_bytes()
            if len(image) > MAX_DATABASE_BYTES:
                raise SharedStateError("shared_state_too_large")
            result = {
                "status": "preview",
                "database_bytes": len(image),
                "tables": tables,
                "source": "empty" if source is None else "existing_database",
            }
            if apply:
                stored = self.backend.compare_and_swap(prior, image)
                result.update(status="initialized", revision=stored.revision)
            return result
