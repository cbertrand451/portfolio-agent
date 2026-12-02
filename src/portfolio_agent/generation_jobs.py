"""Approved-analysis generation jobs, immutable drafts and digest-bound content review."""

import json
import re
import sqlite3
from contextlib import closing
from typing import Literal
from uuid import uuid4

from pydantic import Field, ValidationError

from .artifacts import MAX_ARTIFACT_BYTES, ArtifactError, ArtifactRef
from .content_models import ContentDraft, DraftSource
from .evidence import Record
from .generation import QUESTIONS, GenerationError, generate_preview
from .job_models import GenerationJob, RefinementSpec
from .jobs import REPORT_POINTER, AnalysisJobs, read_report, validate_current, validate_report
from .models import Snapshot, TaskState
from .providers import ProviderError, configured_provider
from .refinement import SelectionReplay, compile_selection
from .scheduler import Scheduler
from .store import SQLiteStateStore
from .worker import StageResult

DRAFT_POINTER = re.compile(r"draft:([0-9a-f]{64}):([1-9][0-9]{0,6})\Z")


class DraftResultError(ArtifactError):
    pass


class DraftArtifact(Record):
    schema_version: Literal[1] = 1
    task_id: str = Field(min_length=1, max_length=200)
    job: GenerationJob
    draft: ContentDraft

    def encode(self):
        value = self.model_dump_json().encode()
        if len(value) > MAX_ARTIFACT_BYTES:
            raise DraftResultError("generation_artifact_too_large")
        return value


def validate_generation_job(job):
    validate_current(job.analysis_job)
    if (
        job.request_contract != "portfolio-draft-request-v2"
        or job.draft_contract != "portfolio-content-draft-v2"
        or not set(job.targets) <= set(job.analysis_job.targets)
    ):
        raise ArtifactError("generation_contract_mismatch")


def draft_source(job, report):
    validate_generation_job(job)
    validate_report(report, job.analysis_job)
    return DraftSource(
        kind="approved_task",
        repository=report.repository,
        report_sha256=REPORT_POINTER.fullmatch(job.analysis_ref)[1],
        analysis_input_sha256=report.input_sha256,
        task_id=job.analysis_task_id,
        commit_sha=job.analysis_job.commit_sha,
        targets=job.targets,
    )


def generation_source(task, database, artifacts):
    job = task.generation_job
    if job is None:
        raise ArtifactError("generation_job_required")
    validate_generation_job(job)
    parent = AnalysisJobs(None, database).task(job.analysis_task_id)
    if (
        parent.state != TaskState.COMPLETED
        or parent.checkpoint != len(parent.stages)
        or parent.analysis_job != job.analysis_job
        or parent.outputs.get("0:analyze") != job.analysis_ref
    ):
        raise ArtifactError("generation_analysis_not_approved")
    return read_report(parent, artifacts, job.analysis_ref).report


def validate_draft(task, report, draft):
    """Replay only selected IDs through the trusted renderer; never invoke inference."""
    job = task.generation_job
    source = draft_source(job, report)
    identity = configured_provider(job.generation).identity
    if job.refinement is not None:
        try:
            expected = generate_preview(
                report,
                source,
                job.generation,
                SelectionReplay(identity, job.refinement.selection_json),
            )
        except GenerationError:
            raise DraftResultError("generation_refinement_invalid") from None
        if expected != draft:
            raise DraftResultError("generation_refinement_mismatch")
        return

    class Replay:
        def __init__(self):
            self.identity = identity

        def generate_structured(self, request, schema):
            questions = {value: key for key, value in QUESTIONS.items()}
            return json.dumps(
                {
                    "schema_version": 1,
                    "request_sha256": draft.request_sha256,
                    "summary_fact_ids": [claim.fact_id for claim in draft.summary],
                    "sections": [
                        {"key": section.key, "fact_ids": [c.fact_id for c in section.claims]}
                        for section in draft.sections
                    ],
                    "clarification_fields": [questions[q] for q in draft.clarification_questions],
                }
            ).encode()

    try:
        expected = generate_preview(report, source, job.generation, Replay())
        if expected != draft:
            raise DraftResultError("generation_draft_mismatch")
    except (GenerationError, ValueError, KeyError):
        raise DraftResultError("generation_draft_invalid") from None


def persist_draft(task, result, report, artifacts):
    if result.outcome != "completed" or result.output is not None or result.analysis is not None:
        raise DraftResultError("generation_result_invalid")
    try:
        draft = ContentDraft.model_validate_json(result.draft or "")
        validate_draft(task, report, draft)
        wrapper = DraftArtifact(task_id=task.id, job=task.generation_job, draft=draft)
        ref = artifacts.put(wrapper.encode())
    except ValidationError:
        raise DraftResultError("generation_result_invalid") from None
    return StageResult("completed", f"draft:{ref.digest}:{ref.size}")


def read_draft(task, database, artifacts, pointer=None, report=None):
    match = DRAFT_POINTER.fullmatch(
        pointer if pointer is not None else task.outputs.get("0:generate", "")
    )
    if task.generation_job is None or not match:
        raise ArtifactError("generation_draft_unavailable")
    try:
        wrapper = DraftArtifact.model_validate_json(
            artifacts.get(ArtifactRef(digest=match[1], size=int(match[2])))
        )
        if (
            wrapper.schema_version != 1
            or wrapper.task_id != task.id
            or wrapper.job != task.generation_job
        ):
            raise ArtifactError("generation_draft_identity_mismatch")
        report = report if report is not None else generation_source(task, database, artifacts)
        validate_draft(task, report, wrapper.draft)
        return wrapper
    except ValidationError:
        raise ArtifactError("generation_artifact_invalid") from None


class GenerationWorker:
    def __init__(self, report):
        self.report = report

    def execute(self, task):
        job = task.generation_job
        source = draft_source(job, self.report)
        if task.stages[task.checkpoint] != "generate":
            raise ValueError("invalid generation stage")
        try:
            provider = configured_provider(job.generation)
            if job.refinement is not None:
                provider = SelectionReplay(provider.identity, job.refinement.selection_json)
            if job.model_digest is not None:
                provider.health()
                if provider.model_digest != job.model_digest:
                    return StageResult("failure")
            draft = generate_preview(self.report, source, job.generation, provider)
            if job.model_digest is not None and provider.model_digest != job.model_digest:
                return StageResult("failure")
            return StageResult("completed", draft=draft.model_dump_json())
        except (GenerationError, ProviderError):
            return StageResult("failure")


class ContentReviewWorker:
    def execute(self, task):
        if task.generation_job is None or task.stages[task.checkpoint] != "approval":
            raise ValueError("invalid content review")
        return StageResult("approval")


class GenerationJobs:
    def __init__(self, config, database, artifacts):
        self.config, self.database, self.artifacts = config, database, artifacts

    def task(self, task_id):
        return AnalysisJobs(self.config, self.database).task(task_id)

    def _backup(self):
        path = self.config.state_path
        if self.database.is_shared or not path.exists():
            return
        with closing(sqlite3.connect(path, timeout=30)) as db:
            row = db.execute("SELECT payload FROM state WHERE id=1").fetchone()
            if row is not None and Snapshot.model_validate_json(row[0]).schema_version < 3:
                backup = path.with_name(f"{path.name}.before-generation-jobs-{uuid4().hex}.sqlite3")
                with closing(sqlite3.connect(backup)) as target:
                    db.backup(target)

    def enqueue(
        self,
        analysis_task_id,
        key,
        *,
        targets=None,
        priority=0,
        baseline_task_id=None,
        refinement_sections=(),
        impact_sha256=None,
        expected_feedback_revision=None,
    ):
        parent = self.task(analysis_task_id)
        if (
            parent.analysis_job is None
            or parent.state != TaskState.COMPLETED
            or parent.checkpoint != len(parent.stages)
        ):
            raise GenerationError("generation_analysis_not_approved")
        report = read_report(parent, self.artifacts).report
        chosen = tuple(sorted(targets if targets is not None else parent.analysis_job.targets))
        if (
            not chosen
            or len(set(chosen)) != len(chosen)
            or not set(chosen) <= set(parent.analysis_job.targets)
        ):
            raise GenerationError("generation_scope_mismatch")
        provider = configured_provider(self.config.generation)
        if hasattr(provider, "health"):
            provider.health()
        job = GenerationJob(
            analysis_task_id=parent.id,
            analysis_ref=parent.outputs["0:analyze"],
            analysis_job=parent.analysis_job,
            targets=chosen,
            generation=self.config.generation,
            model_digest=getattr(provider, "model_digest", None),
        )
        baseline = None
        if baseline_task_id is not None:
            baseline = self.task(baseline_task_id)
            if (
                baseline.state != TaskState.COMPLETED
                or baseline.generation_job is None
                or baseline.repository.casefold() != parent.repository.casefold()
                or baseline.generation_job.analysis_job.repository_id
                != parent.analysis_job.repository_id
                or baseline.reviewed_draft_sha256 is None
                or not set(chosen) <= set(baseline.generation_job.targets)
            ):
                raise GenerationError("refinement_requires_approved_baseline")
            prior_draft = read_draft(baseline, self.database, self.artifacts).draft
            selection = compile_selection(
                report, draft_source(job, report), job.generation, prior_draft, refinement_sections
            )
            spec = RefinementSpec(
                baseline_task_id=baseline.id,
                baseline_draft_sha256=baseline.reviewed_draft_sha256,
                impact_sha256=impact_sha256,
                sections=refinement_sections,
                selection_json=selection,
            )
            job = GenerationJob.model_validate(
                {**job.model_dump(), "contract": "portfolio-generation-job-v2", "refinement": spec}
            )
        validate_generation_job(job)
        self._backup()
        store = SQLiteStateStore(self.config.state_path, database=self.database)
        scheduler = Scheduler(store, self.config)
        with self.database.transaction() as db, store.snapshot_in(db) as snapshot:
            if expected_feedback_revision is not None:
                from .feedback import memory_revision, read_entries

                if memory_revision(read_entries(db)) != expected_feedback_revision:
                    raise GenerationError("impact_memory_changed")
            current = snapshot.tasks[analysis_task_id]
            if current != parent:
                raise ArtifactError("generation_analysis_changed")
            if baseline is not None and snapshot.tasks.get(baseline.id) != baseline:
                raise ArtifactError("generation_baseline_changed")
            return scheduler.enqueue_in_snapshot(
                snapshot,
                parent.repository,
                key,
                priority=priority,
                generation_job=job,
            )

    def report(self, task_id):
        task = self.task(task_id)
        wrapper = read_draft(task, self.database, self.artifacts)
        review = (
            "rejected"
            if task.state == TaskState.CANCELLED
            else "approved"
            if task.reviewed_draft_sha256 is not None
            else "awaiting_content_review"
        )
        return {
            **wrapper.model_dump(mode="json"),
            "review_state": review,
            "draft_sha256": DRAFT_POINTER.fullmatch(task.outputs["0:generate"])[1],
        }

    def approve(self, task_id, digest):
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise GenerationError("generation_review_requires_draft_digest")
        prior = self.task(task_id)
        read_draft(prior, self.database, self.artifacts)
        if DRAFT_POINTER.fullmatch(prior.outputs.get("0:generate", ""))[1] != digest:
            raise GenerationError("generation_review_digest_mismatch")
        store = SQLiteStateStore(self.config.state_path, database=self.database)
        scheduler = Scheduler(store, self.config)
        with self.database.transaction() as db, store.snapshot_in(db) as snapshot:
            task = snapshot.tasks[task_id]
            if (
                task != prior
                or task.state != TaskState.WAITING_FOR_USER
                or task.checkpoint != len(task.stages)
            ):
                raise GenerationError("generation_content_not_awaiting_review")
            task.reviewed_draft_sha256 = digest
            scheduler._transition(snapshot, task, TaskState.READY, "content_approved", "local-user")
            return task.model_copy(deep=True)
