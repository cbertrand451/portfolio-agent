"""Validated state and the complete Phase 1 transition graph."""

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from .job_models import AnalysisJob, GenerationJob


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class TaskState(StrEnum):
    QUEUED = "QUEUED"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    RETRY_PENDING = "RETRY_PENDING"
    CANCELLED = "CANCELLED"


TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.QUEUED: frozenset({TaskState.READY, TaskState.CANCELLED}),
    TaskState.READY: frozenset({TaskState.RUNNING, TaskState.CANCELLED}),
    TaskState.RUNNING: frozenset(
        {
            TaskState.READY,
            TaskState.WAITING_FOR_USER,
            TaskState.COMPLETED,
            TaskState.RETRY_PENDING,
            TaskState.FAILED,
        }
    ),
    TaskState.WAITING_FOR_USER: frozenset({TaskState.READY, TaskState.CANCELLED}),
    TaskState.RETRY_PENDING: frozenset({TaskState.READY, TaskState.CANCELLED}),
    TaskState.FAILED: frozenset(),
    TaskState.COMPLETED: frozenset(),
    TaskState.CANCELLED: frozenset(),
}


class Task(Model):
    id: str = Field(min_length=1)
    repository: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    idempotency_key: str = Field(min_length=1, max_length=200)
    sequence: int = Field(ge=0)
    priority: int = Field(default=0, ge=-100, le=100)
    state: TaskState = TaskState.QUEUED
    stages: list[Literal["analyze", "approval", "render", "generate"]] = Field(
        default_factory=lambda: ["analyze", "approval", "render"], min_length=1
    )
    checkpoint: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    available_at: float = 0
    owner_token: str | None = None
    lease_until: float | None = None
    fail_once: bool = False
    simulated_failure_seen: bool = False
    last_error: str | None = None
    # Small simulation outputs or immutable report references; bodies live in artifacts.
    outputs: dict[str, str] = Field(default_factory=dict)
    analysis_job: AnalysisJob | None = None
    generation_job: GenerationJob | None = None
    reviewed_draft_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_serializer(mode="wrap")
    def preserve_legacy_format(self, handler):
        data = handler(self)
        if self.analysis_job is None:
            data.pop("analysis_job", None)
        if self.generation_job is None:
            data.pop("generation_job", None)
        if self.reviewed_draft_sha256 is None:
            data.pop("reviewed_draft_sha256", None)
        return data

    @model_validator(mode="after")
    def checkpoint_in_range(self) -> "Task":
        if self.checkpoint > len(self.stages):
            raise ValueError("checkpoint exceeds stage count")
        if self.generation_job:
            job = self.generation_job
            if (
                self.analysis_job is not None
                or self.stages != ["generate", "approval"]
                or self.fail_once
                or self.simulated_failure_seen
                or self.repository.casefold() != job.analysis_job.repository.casefold()
                or not set(job.targets) <= set(job.analysis_job.targets)
                or set(self.outputs) - {"0:generate"}
            ):
                raise ValueError("invalid generation pipeline or scope")
            if self.checkpoint and not re.fullmatch(
                r"draft:[0-9a-f]{64}:[1-9][0-9]{0,6}", self.outputs.get("0:generate", "")
            ):
                raise ValueError("missing durable draft reference")
            if self.state == TaskState.QUEUED and self.checkpoint:
                raise ValueError("queued generation cannot have progress")
            if self.reviewed_draft_sha256 is not None and (
                self.checkpoint != len(self.stages)
                or self.outputs.get("0:generate", "").split(":")[1] != self.reviewed_draft_sha256
            ):
                raise ValueError("reviewed draft does not match current content")
        elif "generate" in self.stages:
            raise ValueError("generation stage requires an explicit job")
        elif self.reviewed_draft_sha256 is not None:
            raise ValueError("content approval requires a generation job")
        if self.analysis_job and (self.stages != ["analyze", "approval"] or self.fail_once):
            raise ValueError("invalid analysis pipeline")
        if (
            self.analysis_job
            and self.repository.casefold() != self.analysis_job.repository.casefold()
        ):
            raise ValueError("analysis repository mismatch")
        if self.analysis_job:
            if set(self.outputs) - {"0:analyze"}:
                raise ValueError("invalid analysis output keys")
            if self.checkpoint and not re.fullmatch(
                r"analysis:[0-9a-f]{64}:[1-9][0-9]{0,6}", self.outputs.get("0:analyze", "")
            ):
                raise ValueError("missing durable analysis reference")
        return self


class AuditEvent(Model):
    sequence: int
    timestamp: float
    task_id: str
    repository: str
    actor: str
    event: str
    previous: TaskState | None
    current: TaskState
    checkpoint: int
    retry_count: int


class Snapshot(Model):
    schema_version: Literal[1, 2, 3] = 1
    tasks: dict[str, Task] = Field(default_factory=dict)
    audit: list[AuditEvent] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_ownership(self) -> "Snapshot":
        running = 0
        identities = set()
        for task_id, task in self.tasks.items():
            if task.analysis_job and self.schema_version < 2:
                raise ValueError("analysis jobs require snapshot version 2")
            if task.generation_job:
                job = task.generation_job
                parent = self.tasks.get(job.analysis_task_id)
                if (
                    self.schema_version != 3
                    or parent is None
                    or parent.state != TaskState.COMPLETED
                    or parent.analysis_job != job.analysis_job
                    or parent.outputs.get("0:analyze") != job.analysis_ref
                    or parent.checkpoint != len(parent.stages)
                ):
                    raise ValueError("generation requires approved immutable analysis")
                if job.refinement is not None:
                    baseline = self.tasks.get(job.refinement.baseline_task_id)
                    if (
                        baseline is None
                        or baseline.sequence >= task.sequence
                        or baseline.state != TaskState.COMPLETED
                        or baseline.generation_job is None
                        or baseline.repository.casefold() != task.repository.casefold()
                        or baseline.generation_job.analysis_job.repository_id
                        != job.analysis_job.repository_id
                        or baseline.reviewed_draft_sha256 != job.refinement.baseline_draft_sha256
                        or not set(job.targets) <= set(baseline.generation_job.targets)
                    ):
                        raise ValueError("refinement requires earlier approved scoped content")
                if (
                    task.checkpoint == len(task.stages)
                    and task.state
                    in {
                        TaskState.READY,
                        TaskState.RUNNING,
                        TaskState.RETRY_PENDING,
                        TaskState.FAILED,
                        TaskState.COMPLETED,
                    }
                    and task.reviewed_draft_sha256 is None
                ):
                    raise ValueError("generation completion requires content approval")
                if (
                    task.state == TaskState.WAITING_FOR_USER
                    and task.reviewed_draft_sha256 is not None
                ):
                    raise ValueError("approved content cannot remain awaiting review")
            if task_id != task.id:
                raise ValueError("task dictionary key must match its ID")
            identity = (task.repository.casefold(), task.idempotency_key)
            if identity in identities:
                raise ValueError("duplicate repository idempotency key")
            identities.add(identity)
            if task.state == TaskState.RUNNING:
                running += 1
                if not task.owner_token or task.lease_until is None:
                    raise ValueError("running task requires ownership and lease")
            elif task.owner_token is not None or task.lease_until is not None:
                raise ValueError("only running tasks can hold ownership")
        if running > 1:
            raise ValueError("only one task may be running")
        return self
