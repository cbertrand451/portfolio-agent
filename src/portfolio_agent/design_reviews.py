"""Digest-bound design review in the existing local/shared transactional database."""

import sqlite3
import time
from contextlib import closing
from importlib.resources import files
from uuid import uuid4

from .design_models import DesignReview
from .frontend import package_digest, validate_frontend
from .generation_jobs import DRAFT_POINTER, GenerationJobs, read_draft
from .models import Snapshot, TaskState
from .pages import CaseStudyPage, PageError, PageLayout, read_package, render_page


class DesignReviews:
    schema = "design_schema"
    table = "design_reviews"
    audit = "design_audit"
    backup_label = "design-reviews"
    review_model = DesignReview

    def __init__(self, config, database, artifacts):
        self.config, self.database, self.artifacts = config, database, artifacts

    def _package(self, directory):
        manifest, payloads = read_package(directory)
        if manifest.schema_version != 2 or manifest.origin != "approved_generation":
            raise PageError("design_review_requires_current_approved_source")
        page = CaseStudyPage.model_validate_json(payloads["page.json"])
        task = GenerationJobs(self.config, self.database, self.artifacts).task(
            page.generation_task_id
        )
        if (
            task.state != TaskState.COMPLETED
            or task.generation_job is None
            or "case_study" not in task.generation_job.targets
            or task.reviewed_draft_sha256 != page.approved_draft_sha256
        ):
            raise PageError("design_review_requires_completed_content_review")
        wrapper = read_draft(task, self.database, self.artifacts)
        pointer = DRAFT_POINTER.fullmatch(task.outputs.get("0:generate", ""))
        if (
            pointer is None
            or pointer[1] != page.approved_draft_sha256
            or wrapper.draft != page.draft
        ):
            raise PageError("design_review_source_mismatch")
        layout = PageLayout.model_validate_json(payloads["layout.json"])
        stylesheet = files("portfolio_agent").joinpath("page_assets/reader.css").read_bytes()
        if render_page(page, layout) != payloads["index.html"] or stylesheet.replace(
            b"\r\n", b"\n"
        ) != payloads["assets/styles.css"].replace(b"\r\n", b"\n"):
            raise PageError("design_review_renderer_mismatch_rebuild_required")
        return manifest, page, package_digest(payloads), task

    @classmethod
    def _get(cls, db, digest):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name=?", (cls.schema,)).fetchone():
            return None
        row = db.execute(
            f"SELECT payload FROM {cls.table} WHERE package_sha256=?", (digest,)
        ).fetchone()
        return cls.review_model.model_validate_json(row[0]) if row else None

    def status(self, directory):
        digest = self._status_digest(directory)
        with self.database.transaction(readonly=True) as db:
            review = self._get(db, digest)
        return (
            review.model_dump(mode="json")
            if review
            else {
                "package_sha256": digest,
                "state": "not_registered",
                "publication_authorized": False,
            }
        )

    def _backup(self):
        path = self.config.state_path
        if self.database.is_shared or not path.exists():
            return
        with closing(sqlite3.connect(path, timeout=30)) as source:
            if not source.execute(
                "SELECT 1 FROM sqlite_master WHERE name=?", (self.schema,)
            ).fetchone():
                target = path.with_name(
                    f"{path.name}.before-{self.backup_label}-{uuid4().hex}.sqlite3"
                )
                with closing(sqlite3.connect(target)) as backup:
                    source.backup(backup)

    @classmethod
    def _initialize(cls, db):
        db.execute(f"CREATE TABLE IF NOT EXISTS {cls.schema} (version INTEGER NOT NULL)")
        versions = db.execute(f"SELECT version FROM {cls.schema}").fetchall()
        if not versions:
            db.execute(f"INSERT INTO {cls.schema} VALUES (1)")
        elif len(versions) != 1 or versions[0][0] != 1:
            raise PageError("design_review_unsupported_schema")
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {cls.table} "
            "(package_sha256 TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {cls.audit} "
            "(sequence INTEGER PRIMARY KEY, package_sha256 TEXT NOT NULL, "
            "event TEXT NOT NULL, timestamp REAL NOT NULL)"
        )

    @staticmethod
    def _current_task(db, task):
        row = db.execute("SELECT payload FROM state WHERE id=1").fetchone()
        if row is None or Snapshot.model_validate_json(row[0]).tasks.get(task.id) != task:
            raise PageError("design_review_source_changed")

    def _status_digest(self, directory):
        return package_digest(read_package(directory)[1])

    def _validate(self, directory, output):
        return validate_frontend(directory, output)

    def _review_details(self, directory, manifest, digest):
        return {
            "author_context_sha256": manifest.author_context_sha256,
            "author_context_review": manifest.author_context_review,
        }

    def prepare(self, directory, output):
        manifest, page, digest, task = self._package(directory)
        with self.database.transaction(readonly=True) as db:
            existing = self._get(db, digest)
        if existing:
            return existing
        validation = self._validate(directory, output)
        if validation.package_sha256 != digest or self._package(directory)[2] != digest:
            raise PageError("design_review_package_changed")
        review = self.review_model(
            package_sha256=digest,
            repository=page.draft.source.repository,
            generation_task_id=task.id,
            approved_draft_sha256=page.approved_draft_sha256,
            **self._review_details(directory, manifest, digest),
            validation=validation,
            registered_at=time.time(),
        )
        self._backup()
        with self.database.transaction() as db:
            self._current_task(db, task)
            self._initialize(db)
            existing = self._get(db, digest)
            if existing:
                return existing
            db.execute(f"INSERT INTO {self.table} VALUES (?,?)", (digest, review.model_dump_json()))
            db.execute(
                f"INSERT INTO {self.audit}(package_sha256,event,timestamp) VALUES (?,?,?)",
                (digest, "prepared", review.registered_at),
            )
        return review

    def decide(self, directory, digest, decision):
        if decision not in {"approved", "rejected"}:
            raise PageError("design_review_invalid_decision")
        _, _, current, task = self._package(directory)
        if current != digest:
            raise PageError("design_review_package_digest_mismatch")
        with self.database.transaction() as db:
            self._current_task(db, task)
            prior = self._get(db, digest)
            if prior is None or prior.state != "awaiting_design_review":
                raise PageError("design_review_not_pending")
            review = self.review_model.model_validate(
                {
                    **prior.model_dump(),
                    "state": decision,
                    "decided_at": max(time.time(), prior.registered_at),
                    "decision_source": "trusted_cli",
                }
            )
            db.execute(
                f"UPDATE {self.table} SET payload=? WHERE package_sha256=?",
                (review.model_dump_json(), digest),
            )
            db.execute(
                f"INSERT INTO {self.audit}(package_sha256,event,timestamp) VALUES (?,?,?)",
                (digest, decision, review.decided_at),
            )
        return review
