"""Explicit REST-verified comment intake and conservative response delivery.

IDs are lookup hints only. Author, body, timestamps and Issue association come
from GitHub over the fixed-host adapter, never from a supplied event payload.
"""

import hashlib
import json
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from .commands import CommandError, PortfolioCommand, parse_authorized_command
from .config import AgentConfig
from .database import Database, LocalDatabase
from .discovery import exclusion
from .github import CommandIssue, CommentAuthor, GitHubError, IssueComment, PublicRepository
from .projects import CommentContext, ProjectCommands


class CommentAPI(Protocol):
    def check_destination(self, repository: str) -> None: ...
    def issue(self, repository: str, number: int) -> CommandIssue: ...
    def comment(self, repository: str, comment_id: int) -> IssueComment: ...
    def repository(self, repository: str) -> PublicRepository: ...
    def authenticated_user(self) -> CommentAuthor: ...
    def comments(self, repository: str, number: int) -> list[IssueComment]: ...
    def create_comment(self, repository: str, number: int, body: str) -> IssueComment: ...


class CommentRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    issue_number: int = Field(gt=0, le=2**63 - 1, strict=True)
    comment_id: int = Field(gt=0, le=2**63 - 1, strict=True)


@dataclass(frozen=True)
class VerifiedComment:
    context: CommentContext
    body: str
    author_id: int
    repository_id: int
    command: PortfolioCommand | None
    error: str | None

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps(
                [
                    self.context.issue_number,
                    self.author_id,
                    self.context.verified_actor.casefold(),
                    self.body,
                ]
            ).encode()
        ).hexdigest()


def response_marker(comment_id: int) -> str:
    return f"<!-- portfolio-agent:comment:{comment_id} -->"


def response_body(comment_id: int, result: dict) -> str:
    if result["status"] == "rejected":
        text = f"Portfolio request rejected: `{result['error']}`."
    else:
        text = (
            f"Portfolio command `/portfolio {result['command']}` accepted.\n\n"
            f"Project state: **{result['state']}**."
        )
        tasks = result.get("tasks", [])
        if tasks:
            task = next((item for item in tasks if item["id"] == result.get("task_id")), tasks[-1])
            targets = ", ".join(task["targets"])
            text += (
                f"\n\nSimulated task `{task['id']}`: **{task['state']}**. "
                f"Targets: {targets}. Checkpoint: {task['checkpoint']}/{len(task['stages'])}."
            )
            if task["state"] == "WAITING_FOR_USER":
                text += " Waiting for simulated stage approval through the trusted local CLI."
    return f"{text}\n\nNo publication has been authorized.\n\n{response_marker(comment_id)}\n"


class CommentIngress:
    def __init__(self, config: AgentConfig, api: CommentAPI, *, database: Database | None = None):
        if config.discovery is None:
            raise ValueError("discovery configuration required")
        self.config, self.api = config, api
        self.database = database or LocalDatabase(config.state_path)
        self.destination = config.discovery.issue_repository.casefold()

    def inspect(self, ref: CommentRef) -> VerifiedComment | None:
        """Read-only preview; refuses an unlinked Issue before contacting GitHub."""
        if not self.database.is_shared and not self.config.state_path.exists():
            raise CommandError("unlinked_or_ambiguous_issue")
        with self.database.transaction(readonly=True) as db:
            rows = db.execute(
                "SELECT r.* FROM repositories r JOIN notifications n ON r.id=n.repository_id "
                "WHERE n.destination=? AND n.issue_number=? AND n.status='linked'",
                (self.destination, ref.issue_number),
            ).fetchall()
        if len(rows) != 1:
            raise CommandError("unlinked_or_ambiguous_issue")
        source = PublicRepository.model_validate_json(rows[0]["payload"])
        self.api.check_destination(self.destination)
        issue = self.api.issue(self.destination, ref.issue_number)
        if issue.number != ref.issue_number or issue.pull_request is not None:
            raise CommandError("not_an_approval_issue")
        if issue.state != "open" or issue.locked:
            raise CommandError("issue_not_open")
        comment = self.api.comment(self.destination, ref.comment_id)
        expected = f"https://api.github.com/repos/{self.destination}/issues/{ref.issue_number}"
        if comment.id != ref.comment_id or comment.issue_url.casefold() != expected:
            raise CommandError("comment_issue_mismatch")
        if comment.user.type != "User":
            return None
        if comment.user.login.casefold() not in {
            user.casefold() for user in self.config.issue_commands.authorized_users
        }:
            raise CommandError("unauthorized_actor")
        if comment.created_at != comment.updated_at:
            raise CommandError("edited_comment_not_supported")
        context = CommentContext(
            destination=self.destination,
            issue_number=ref.issue_number,
            comment_id=ref.comment_id,
            verified_actor=comment.user.login,
        )
        error = None
        try:
            command = parse_authorized_command(
                comment.body, verified_actor=comment.user.login, config=self.config.issue_commands
            )
        except CommandError as failure:
            command, error = None, str(failure)
        if command is None and error is None:
            return None
        if command and command.targets:
            current = self.api.repository(source.full_name)
            if (
                current.id != source.id
                or not rows[0]["present"]
                or current.full_name.casefold() != source.full_name.casefold()
                or exclusion(current, self.config.discovery) is not None
            ):
                error = "repository_not_eligible"
        return VerifiedComment(context, comment.body, comment.user.id, source.id, command, error)

    def preview(self, ref: CommentRef) -> dict:
        verified = self.inspect(ref)
        if verified is None:
            return {"status": "ignored"}
        return {
            "status": "preview",
            "repository_id": verified.repository_id,
            "issue_number": ref.issue_number,
            "comment_id": ref.comment_id,
            "actor": verified.context.verified_actor,
            "command": verified.command,
            "error": verified.error,
        }

    @staticmethod
    def _migrate(service: ProjectCommands) -> None:
        if not service.database.is_shared:
            CommentIngress._backup(service)
        with service.registry.transaction() as db:
            CommentIngress._create_schema(db)

    @staticmethod
    def _backup(service: ProjectCommands) -> None:
        with closing(sqlite3.connect(service.config.state_path, timeout=30)) as source:
            exists = source.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='comment_schema'"
            ).fetchone()
            if not exists:
                backup = service.config.state_path.with_name(
                    f"{service.config.state_path.name}.before-comments-{uuid4().hex}.sqlite3"
                )
                with closing(sqlite3.connect(backup)) as target:
                    source.backup(target)

    @staticmethod
    def _create_schema(db: sqlite3.Connection) -> None:
        db.execute("CREATE TABLE IF NOT EXISTS comment_schema (version INTEGER NOT NULL)")
        versions = db.execute("SELECT version FROM comment_schema").fetchall()
        if not versions:
            db.execute("INSERT INTO comment_schema VALUES(1)")
        elif len(versions) != 1 or versions[0][0] != 1:
            raise ValueError("unsupported comment schema")
        db.execute(
            "CREATE TABLE IF NOT EXISTS comment_receipts "
            "(destination TEXT NOT NULL, comment_id INTEGER NOT NULL, "
            "issue_number INTEGER NOT NULL, "
            "fingerprint TEXT NOT NULL, result TEXT NOT NULL, response_body TEXT NOT NULL, "
            "delivery_status TEXT NOT NULL CHECK(delivery_status IN "
            "('pending','uncertain','delivered')), responder_id INTEGER, response_id INTEGER, "
            "CHECK(delivery_status='pending' OR responder_id IS NOT NULL), "
            "CHECK(delivery_status!='delivered' OR response_id IS NOT NULL), "
            "PRIMARY KEY(destination,comment_id))"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS comment_audit "
            "(sequence INTEGER PRIMARY KEY, timestamp REAL NOT NULL, "
            "destination TEXT NOT NULL, "
            "comment_id INTEGER NOT NULL, event TEXT NOT NULL)"
        )

    @staticmethod
    def _audit(db, destination: str, comment_id: int, event: str) -> None:
        db.execute(
            "INSERT INTO comment_audit(timestamp,destination,comment_id,event) VALUES(?,?,?,?)",
            (time.time(), destination, comment_id, event),
        )

    def apply(self, ref: CommentRef) -> dict:
        verified = self.inspect(ref)
        if verified is None:
            return {"status": "ignored"}
        responder = self.api.authenticated_user()
        service = ProjectCommands(self.config, database=self.database)
        self._migrate(service)
        with service.registry.transaction() as db:
            prior = db.execute(
                "SELECT * FROM comment_receipts WHERE destination=? AND comment_id=?",
                (self.destination, ref.comment_id),
            ).fetchone()
            if prior:
                if prior["fingerprint"] != verified.fingerprint:
                    raise CommandError("comment_identity_conflict")
                result = {**json.loads(prior["result"]), "replayed": True}
            else:
                db.execute("SAVEPOINT decision")
                try:
                    if verified.error:
                        raise CommandError(verified.error)
                    with service.store.snapshot_in(db) as snapshot:
                        result = service.process_in_snapshot(
                            db, snapshot, verified.context, verified.body
                        )
                except CommandError as failure:
                    db.execute("ROLLBACK TO decision")
                    result = {"status": "rejected", "error": str(failure), "replayed": False}
                db.execute("RELEASE decision")
                db.execute(
                    "INSERT INTO comment_receipts VALUES(?,?,?,?,?,?,?,NULL,NULL)",
                    (
                        self.destination,
                        ref.comment_id,
                        ref.issue_number,
                        verified.fingerprint,
                        json.dumps(result),
                        response_body(ref.comment_id, result),
                        "pending",
                    ),
                )
                self._audit(db, self.destination, ref.comment_id, "decision_recorded")
        delivery = self._deliver(service, ref, responder)
        return {"decision": result, "delivery": delivery}

    def deliver(self, ref: CommentRef) -> dict:
        """Recover only a committed response; never parse or execute the command again."""
        records = [
            row
            for row in self.deliveries()
            if row["destination"] == self.destination
            and row["comment_id"] == ref.comment_id
            and row["issue_number"] == ref.issue_number
        ]
        if len(records) != 1:
            raise CommandError("response_not_recorded")
        self.api.check_destination(self.destination)
        issue = self.api.issue(self.destination, ref.issue_number)
        if issue.number != ref.issue_number or issue.pull_request is not None:
            raise CommandError("not_an_approval_issue")
        responder = self.api.authenticated_user()
        service = ProjectCommands(self.config, database=self.database)
        self._migrate(service)
        return self._deliver(service, ref, responder, allow_post=not issue.locked)

    def _deliver(
        self,
        service: ProjectCommands,
        ref: CommentRef,
        responder: CommentAuthor,
        *,
        allow_post: bool = True,
    ) -> dict:
        with service.registry.transaction() as db:
            receipt = dict(
                db.execute(
                    "SELECT * FROM comment_receipts WHERE destination=? AND comment_id=?",
                    (self.destination, ref.comment_id),
                ).fetchone()
            )
        if receipt["delivery_status"] == "delivered":
            return {"status": "delivered", "response_id": receipt["response_id"]}
        comments = self.api.comments(self.destination, ref.issue_number)
        expected_url = f"https://api.github.com/repos/{self.destination}/issues/{ref.issue_number}"
        with service.registry.transaction() as db:
            current_row = db.execute(
                "SELECT * FROM comment_receipts WHERE destination=? AND comment_id=?",
                (self.destination, ref.comment_id),
            ).fetchone()
            current = current_row["delivery_status"]
            if current == "delivered":
                row = db.execute(
                    "SELECT response_id FROM comment_receipts WHERE destination=? AND comment_id=?",
                    (self.destination, ref.comment_id),
                ).fetchone()
                return {"status": "delivered", "response_id": row[0]}
            author_id = current_row["responder_id"] or responder.id
            matches = [
                comment
                for comment in comments
                if comment.user.id == author_id
                and comment.issue_url.casefold() == expected_url
                and comment.body == receipt["response_body"]
            ]
            if matches:
                response_id = min(comment.id for comment in matches)
                db.execute(
                    "UPDATE comment_receipts SET delivery_status='delivered', "
                    "response_id=?,responder_id=? "
                    "WHERE destination=? AND comment_id=?",
                    (response_id, author_id, self.destination, ref.comment_id),
                )
                self._audit(db, self.destination, ref.comment_id, "response_reconciled")
                return {"status": "delivered", "response_id": response_id}
            if current == "uncertain":
                return {"status": "uncertain", "response_id": None}
            if not allow_post:
                return {"status": "blocked", "response_id": None}
            db.execute(
                "UPDATE comment_receipts SET delivery_status='uncertain',responder_id=? "
                "WHERE destination=? AND comment_id=?",
                (responder.id, self.destination, ref.comment_id),
            )
            self._audit(db, self.destination, ref.comment_id, "response_reserved")
        # No transaction is held across HTTP. A timeout leaves a durable reservation.
        response = self.api.create_comment(
            self.destination, ref.issue_number, receipt["response_body"]
        )
        if (
            response.user.id != responder.id
            or response.issue_url.casefold() != expected_url
            or response.body != receipt["response_body"]
        ):
            raise GitHubError("github_response_identity_mismatch")
        with service.registry.transaction() as db:
            db.execute(
                "UPDATE comment_receipts SET delivery_status='delivered',response_id=? "
                "WHERE destination=? AND comment_id=?",
                (response.id, self.destination, ref.comment_id),
            )
            self._audit(db, self.destination, ref.comment_id, "response_delivered")
        return {"status": "delivered", "response_id": response.id}

    def deliveries(self, *, audit: bool = False) -> list[dict]:
        if not self.database.is_shared and not self.config.state_path.exists():
            return []
        with self.database.transaction(readonly=True) as db:
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='comment_schema'"
            ).fetchone()
            if not exists:
                return []
            versions = db.execute("SELECT version FROM comment_schema").fetchall()
            if len(versions) != 1 or versions[0][0] != 1:
                raise ValueError("unsupported comment schema")
            table = "comment_audit" if audit else "comment_receipts"
            return [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
