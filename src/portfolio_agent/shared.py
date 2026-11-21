"""Versioned, bounded shared SQLite snapshots using conditional GitHub file writes.

Database materialization and runtime selection live in database.py and the CLI.
This storage contract does not dispatch workflows or retry application transactions.
"""

import base64
import binascii
import hashlib
from dataclasses import dataclass
from typing import Annotated, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import SharedStateConfig
from .github import GitHubError, PublicRepository

# Leave room for two base64 layers inside the existing 4 MB HTTP response bound.
# The actual Git file remains below the Contents API's 1 MB full-feature boundary.
MAX_DATABASE_BYTES = 512 * 1024
MAX_DOCUMENT_BYTES = 750 * 1024
SQLITE_HEADER = b"SQLite format 3\x00"
GitSHA = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class SharedStateError(Exception):
    """Safe fixed codes; no payloads, headers, tokens, or repository contents."""


class SnapshotConflict(SharedStateError):
    """The write was definitively rejected and a different revision is current."""

    def __init__(self):
        super().__init__("shared_state_conflict")


class SnapshotCommitUncertain(SharedStateError):
    """A write may have committed; caller must stop side effects and reconcile."""

    def __init__(self, operation_id: str):
        super().__init__("shared_state_commit_uncertain")
        self.operation_id = operation_id


@dataclass(frozen=True)
class StoredSnapshot:
    scope: str
    revision: str | None
    database: bytes | None
    operation_id: str | None


class SharedSnapshotStore(Protocol):
    def load(self) -> StoredSnapshot: ...
    def compare_and_swap(self, previous: StoredSnapshot, database: bytes) -> StoredSnapshot: ...


class SharedStateAPI(Protocol):
    def repository(self, repository: str) -> PublicRepository: ...
    def branch(self, repository: str, branch: str) -> dict: ...
    def state_file(self, repository: str, branch: str) -> dict: ...
    def update_state_file(
        self,
        repository: str,
        branch: str,
        content: str,
        message: str,
        previous_sha: str | None,
    ) -> dict: ...


class SnapshotDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    operation_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    database_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    database_base64: str = Field(max_length=MAX_DATABASE_BYTES * 4 // 3 + 4)


class ContentFile(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    type: Literal["file"]
    path: Literal["state/snapshot.json"]
    encoding: Literal["base64"]
    sha: GitSHA
    size: int = Field(gt=0, le=MAX_DOCUMENT_BYTES, strict=True)
    content: str = Field(max_length=MAX_DOCUMENT_BYTES * 2)


def _validate_database(database: bytes) -> None:
    # Full SQLite integrity and application-schema checks belong to the runtime
    # materialization step, before this opaque snapshot can execute any policy.
    if not isinstance(database, bytes) or not database.startswith(SQLITE_HEADER):
        raise SharedStateError("shared_state_invalid_database")
    if len(database) > MAX_DATABASE_BYTES:
        raise SharedStateError("shared_state_too_large")


def _decode(content: str) -> bytes:
    try:
        return base64.b64decode(content.replace("\n", "").replace("\r", ""), validate=True)
    except (ValueError, binascii.Error):
        raise SharedStateError("shared_state_invalid_encoding") from None


def _git_blob_sha(document: bytes) -> str:
    header = b"blob " + str(len(document)).encode("ascii") + b"\0"
    return hashlib.sha1(header + document, usedforsecurity=False).hexdigest()


class GitHubSnapshotStore:
    """One private repository, existing dedicated branch, fixed state file.

    The Git blob SHA is the compare-and-swap token. Every candidate document also
    has a fresh operation ID, including when the database bytes are unchanged.
    Remote writes are attempted once. Ambiguity never silently becomes a retry.
    """

    def __init__(self, config: SharedStateConfig, api: SharedStateAPI):
        self.config, self.api = config, api
        self.repository = config.repository.casefold()
        self.scope = f"github:{self.repository}:{config.branch}:state/snapshot.json"

    def check_location(self) -> None:
        try:
            repository = self.api.repository(self.repository)
            if (
                not repository.private
                or repository.archived
                or repository.fork
                or repository.full_name.casefold() != self.repository
            ):
                raise SharedStateError("shared_state_repository_unavailable")
            branch = self.api.branch(self.repository, self.config.branch)
            if not isinstance(branch, dict) or branch.get("name") != self.config.branch:
                raise SharedStateError("shared_state_branch_unavailable")
        except (GitHubError, ValidationError):
            raise SharedStateError("shared_state_unavailable") from None

    def load(self) -> StoredSnapshot:
        self.check_location()
        try:
            record = self.api.state_file(self.repository, self.config.branch)
        except GitHubError as error:
            if str(error) == "github_not_found":
                # Repository and branch were checked separately. No default state
                # is invented: caller must explicitly initialize an absent file.
                return StoredSnapshot(self.scope, None, None, None)
            raise SharedStateError("shared_state_unavailable") from None
        try:
            file = ContentFile.model_validate(record)
            document_bytes = _decode(file.content)
            if len(document_bytes) != file.size:
                raise SharedStateError("shared_state_size_mismatch")
            if _git_blob_sha(document_bytes) != file.sha:
                raise SharedStateError("shared_state_revision_mismatch")
            document = SnapshotDocument.model_validate_json(document_bytes)
            database = _decode(document.database_base64)
            _validate_database(database)
            if hashlib.sha256(database).hexdigest() != document.database_sha256:
                raise SharedStateError("shared_state_checksum_mismatch")
        except ValidationError:
            raise SharedStateError("shared_state_invalid_document") from None
        return StoredSnapshot(self.scope, file.sha, database, document.operation_id)

    def compare_and_swap(self, previous: StoredSnapshot, database: bytes) -> StoredSnapshot:
        if previous.scope != self.scope:
            raise SharedStateError("shared_state_scope_mismatch")
        if previous.revision is not None and (
            len(previous.revision) != 40
            or any(character not in "0123456789abcdef" for character in previous.revision)
        ):
            raise SharedStateError("shared_state_invalid_revision")
        _validate_database(database)
        operation_id = uuid4().hex
        document = (
            SnapshotDocument(
                schema_version=1,
                operation_id=operation_id,
                database_sha256=hashlib.sha256(database).hexdigest(),
                database_base64=base64.b64encode(database).decode("ascii"),
            )
            .model_dump_json()
            .encode()
        )
        self.check_location()
        try:
            reply = self.api.update_state_file(
                self.repository,
                self.config.branch,
                base64.b64encode(document).decode("ascii"),
                f"Persist portfolio agent state {operation_id}",
                previous.revision,
            )
        except GitHubError as error:
            if str(error) in {
                "github_token_required",
                "github_authentication_failed",
                "github_forbidden",
                "github_not_found",
                "github_rate_limited",
            }:
                raise SharedStateError("shared_state_write_rejected") from None
            return self._reconcile(previous, database, operation_id, str(error))
        try:
            # Validate the returned file identity without requiring inline content
            # (the write endpoint does not return that field).
            identity = ContentFile.model_validate(
                {
                    **reply["content"],
                    "content": base64.b64encode(document).decode("ascii"),
                    "encoding": "base64",
                }
            )
            if identity.size != len(document) or identity.sha != _git_blob_sha(document):
                raise ValueError("unexpected file identity")
        except (ValidationError, ValueError, KeyError, TypeError):
            return self._reconcile(previous, database, operation_id, "invalid_write_reply")
        return StoredSnapshot(self.scope, identity.sha, database, operation_id)

    def _reconcile(
        self, previous: StoredSnapshot, database: bytes, operation_id: str, error_code: str
    ) -> StoredSnapshot:
        try:
            current = self.load()
        except SharedStateError:
            raise SnapshotCommitUncertain(operation_id) from None
        if current.operation_id == operation_id and current.database == database:
            return current
        if error_code in {"github_conflict", "github_validation_failed"}:
            if current.revision != previous.revision:
                raise SnapshotConflict()
            raise SharedStateError("shared_state_write_rejected")
        # Even if another writer is now current, this write may have committed
        # first and then been superseded. Never replay the caller's transaction.
        raise SnapshotCommitUncertain(operation_id)

    def status(self) -> dict:
        snapshot = self.load()
        return {
            "repository": self.repository,
            "branch": self.config.branch,
            "path": "state/snapshot.json",
            "exists": snapshot.revision is not None,
            "revision": snapshot.revision,
            "operation_id": snapshot.operation_id,
            "database_bytes": len(snapshot.database) if snapshot.database is not None else 0,
            "runtime_backend": "local_sqlite",
            "shared_runtime_available": True,
        }
