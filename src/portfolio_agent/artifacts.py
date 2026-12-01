"""Bounded, immutable stage-result artifacts, separate from the queue snapshot."""

import base64
import hashlib
import os
from pathlib import Path
from tempfile import mkstemp
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import SharedStateConfig
from .github import GitHubError
from .models import Task
from .shared import GitHubSnapshotStore, SharedStateAPI, SharedStateError, _decode, _git_blob_sha
from .worker import StageResult, stage_input_hash

MAX_ARTIFACT_BYTES = 256 * 1024
MAX_RESULT_BYTES = 128 * 1024
MAX_ANALYSIS_RESULT_BYTES = 1024 * 1024


class ArtifactError(Exception):
    """Fixed safe codes, never untrusted result bodies."""


class ResultData(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    outcome: Literal["completed", "approval", "failure"]
    output: str | None = Field(default=None, max_length=65536)
    analysis: str | None = Field(default=None, max_length=MAX_ARTIFACT_BYTES)
    draft: str | None = Field(default=None, max_length=MAX_ARTIFACT_BYTES)

    def stage_result(self) -> StageResult:
        return StageResult(self.outcome, self.output, self.analysis, self.draft)


class ArtifactRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(gt=0, le=MAX_ARTIFACT_BYTES, strict=True)


class StageArtifact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1]
    task_id: str = Field(min_length=1, max_length=200)
    repository: str
    stage_index: int = Field(ge=0, strict=True)
    stage_name: Literal["analyze", "approval", "render", "generate"]
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    result: ResultData

    @classmethod
    def create(cls, task: Task, result: StageResult) -> "StageArtifact":
        if result.analysis is not None or result.draft is not None:
            raise ArtifactError("artifact_stage_mismatch")
        artifact = cls(
            schema_version=1,
            task_id=task.id,
            repository=task.repository,
            stage_index=task.checkpoint,
            stage_name=task.stages[task.checkpoint],
            input_hash=stage_input_hash(task),
            result=ResultData(outcome=result.outcome, output=result.output),
        )
        artifact.validate_for(task)
        return artifact

    def validate_for(self, task: Task) -> None:
        if (
            task.checkpoint >= len(task.stages)
            or self.task_id != task.id
            or self.repository != task.repository
            or self.stage_index != task.checkpoint
            or self.stage_name != task.stages[task.checkpoint]
            or self.input_hash != stage_input_hash(task)
            or self.result.outcome == "failure"
            or self.result.analysis is not None
            or self.result.draft is not None
            or (self.stage_name == "approval") != (self.result.outcome == "approval")
            or (self.result.outcome == "approval" and self.result.output is not None)
        ):
            raise ArtifactError("artifact_stage_mismatch")

    def encode(self) -> bytes:
        # Preserve canonical version-1 stage blobs, including legacy prepared references.
        value = self.model_dump_json(exclude={"result": {"analysis", "draft"}}).encode()
        if len(value) > MAX_ARTIFACT_BYTES:
            raise ArtifactError("artifact_too_large")
        return value


class ArtifactStore(Protocol):
    def put(self, value: bytes) -> ArtifactRef: ...
    def get(self, ref: ArtifactRef) -> bytes: ...


class CheckpointRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    task_id: str = Field(min_length=1, max_length=200)
    stage_index: int = Field(ge=0, strict=True)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_size: int = Field(gt=0, le=MAX_ARTIFACT_BYTES, strict=True)
    outcome: Literal["completed", "approval"]
    producer_token: str = Field(min_length=1, max_length=200)

    @property
    def artifact(self) -> ArtifactRef:
        return ArtifactRef(digest=self.artifact_hash, size=self.artifact_size)


def reference(value: bytes) -> ArtifactRef:
    if not isinstance(value, bytes) or not 0 < len(value) <= MAX_ARTIFACT_BYTES:
        raise ArtifactError("artifact_too_large")
    return ArtifactRef(digest=hashlib.sha256(value).hexdigest(), size=len(value))


def verify(value: bytes, ref: ArtifactRef) -> bytes:
    if len(value) != ref.size or hashlib.sha256(value).hexdigest() != ref.digest:
        raise ArtifactError("artifact_integrity_failed")
    return value


class LocalArtifactStore:
    def __init__(self, path: Path):
        self.path = path

    def get(self, ref: ArtifactRef) -> bytes:
        try:
            with (self.path / f"{ref.digest}.json").open("rb") as stream:
                return verify(stream.read(MAX_ARTIFACT_BYTES + 1), ref)
        except OSError:
            raise ArtifactError("artifact_unavailable") from None

    def put(self, value: bytes) -> ArtifactRef:
        ref = reference(value)
        self.path.mkdir(parents=True, exist_ok=True)
        descriptor, pending = mkstemp(prefix="_pending_", suffix=".tmp", dir=self.path)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(value)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(pending, self.path / f"{ref.digest}.json")
            except FileExistsError:
                pass
            self.get(ref)
            return ref
        except OSError:
            raise ArtifactError("artifact_write_failed") from None
        finally:
            Path(pending).unlink(missing_ok=True)


class ArtifactAPI(SharedStateAPI, Protocol):
    def artifact_file(self, repository: str, branch: str, digest: str) -> dict: ...
    def create_artifact_file(
        self, repository: str, branch: str, digest: str, content: str
    ) -> dict: ...


class ArtifactFile(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    type: Literal["file"]
    path: str
    sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    encoding: Literal["base64"]
    size: int = Field(gt=0, le=MAX_ARTIFACT_BYTES, strict=True)
    content: str = Field(max_length=MAX_ARTIFACT_BYTES * 2)


class GitHubArtifactStore:
    def __init__(self, config: SharedStateConfig, api: ArtifactAPI):
        self.config, self.api = config, api
        self.location = GitHubSnapshotStore(config, api)

    def get(self, ref: ArtifactRef) -> bytes:
        self.location.check_location()
        try:
            row = ArtifactFile.model_validate(
                self.api.artifact_file(self.config.repository, self.config.branch, ref.digest)
            )
            value = _decode(row.content)
            if (
                row.path != f"artifacts/{ref.digest}.json"
                or row.size != len(value)
                or row.sha != _git_blob_sha(value)
            ):
                raise ArtifactError("artifact_integrity_failed")
            return verify(value, ref)
        except GitHubError as error:
            if str(error) == "github_not_found":
                raise ArtifactError("artifact_not_found") from None
            raise ArtifactError("artifact_unavailable") from None
        except (ValidationError, ValueError, SharedStateError):
            raise ArtifactError("artifact_invalid_document") from None

    def put(self, value: bytes) -> ArtifactRef:
        ref = reference(value)
        try:
            self.get(ref)
            return ref
        except ArtifactError as error:
            if str(error) != "artifact_not_found":
                raise
        try:
            # No previous SHA: an existing content-addressed file cannot be overwritten.
            self.api.create_artifact_file(
                self.config.repository,
                self.config.branch,
                ref.digest,
                base64.b64encode(value).decode("ascii"),
            )
        except GitHubError:
            pass  # A race or lost response is resolved only by verifying the exact bytes.
        try:
            self.get(ref)
        except ArtifactError as error:
            if str(error) in {"artifact_not_found", "artifact_unavailable"}:
                raise ArtifactError("artifact_commit_uncertain") from None
            raise
        return ref
