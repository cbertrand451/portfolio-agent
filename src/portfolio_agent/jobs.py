"""Pinned analysis jobs, report references and explicit opt-in task binding."""

import hashlib
import json
import re
import sqlite3
import time
from contextlib import closing
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from .analysis import CONTRACT, AnalysisError
from .artifacts import MAX_ARTIFACT_BYTES, ArtifactError, ArtifactRef, ArtifactStore
from .config import AgentConfig, RepositoryName
from .discovery import exclusion
from .evidence import Record
from .github import PublicRepository
from .job_models import AnalysisJob
from .models import Snapshot, Task, TaskState
from .outbox import signal
from .scheduler import Scheduler
from .source import (
    SOURCE_CONTRACT,
    CapturedSource,
    Commit,
    GitHubAnalysisReport,
    GitHubAnalyzer,
    SourceError,
    analyze_capture,
)
from .store import SQLiteStateStore
from .structure import StructuralReport
from .worker import StageResult

REPORT_POINTER = re.compile(r"analysis:([0-9a-f]{64}):([1-9][0-9]{0,6})\Z")


class AnalysisResultError(ArtifactError):
    pass


def validate_current(job: AnalysisJob) -> None:
    if (
        job.analysis_contract != CONTRACT
        or job.source_contract != SOURCE_CONTRACT
        or job.structure_contract != "static-evidence-v1"
        or job.parser_runtime != StructuralReport.model_fields["parser_runtime"].default
    ):
        raise ArtifactError("analysis_contract_mismatch")


def validate_report(report: GitHubAnalysisReport, job: AnalysisJob, captured=None) -> None:
    if (
        report.repository != job.repository.casefold()
        or report.source.repository_id != job.repository_id
        or report.source.commit_sha != job.commit_sha
        or report.source.tree_sha != job.tree_sha
        or report.contract != job.source_contract
        or report.inventory_contract != job.analysis_contract
        or report.structure.contract != job.structure_contract
        or report.structure.parser_runtime != job.parser_runtime
        or report.limits != job.analysis_limits
        or report.source_limits != job.source_limits
    ):
        raise AnalysisResultError("analysis_report_identity_mismatch")
    ledger = {record.path: record for record in report.files}
    if len(ledger) != len(report.files) or set(ledger) != set(report.source.blob_shas):
        raise AnalysisResultError("analysis_report_evidence_mismatch")
    for record in report.files:
        if record.status == "inspected" and (
            record.sha256 is None or record.path not in report.source.verified_blob_paths
        ):
            raise AnalysisResultError("analysis_report_evidence_mismatch")
    evidence = [
        item.evidence
        for group in (
            report.dependencies,
            report.project_declarations,
            report.entry_points,
            report.structure.facts,
            report.structure.candidate_imports,
            report.structure.issues,
        )
        for item in group
    ]
    for ref in evidence:
        record = ledger.get(ref.path)
        if record is None or record.status != "inspected" or record.sha256 != ref.sha256:
            raise AnalysisResultError("analysis_report_evidence_mismatch")
    if captured is not None:
        if report.source != captured.source:
            raise AnalysisResultError("analysis_report_identity_mismatch")
        for record in report.files:
            if (
                record.status == "inspected"
                and record.sha256 != hashlib.sha256(captured.downloaded[record.path]).hexdigest()
            ):
                raise AnalysisResultError("analysis_report_evidence_mismatch")
    inventory = {
        "contract": job.analysis_contract,
        "repository": report.repository,
        "limits": report.limits.model_dump(),
        "files": [item.model_dump() for item in report.files],
        "skipped": report.skipped,
        "structure": report.structure.model_dump(),
    }
    inventory_sha = hashlib.sha256(
        json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    value = {
        "contract": report.contract,
        "source": report.source.model_dump(),
        "source_limits": report.source_limits.model_dump(),
        "inventory_sha256": inventory_sha,
    }
    if (
        report.input_sha256
        != hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    ):
        raise AnalysisResultError("analysis_report_fingerprint_mismatch")


class ReportArtifact(Record):
    schema_version: Literal[1] = 1
    task_id: str
    job: AnalysisJob
    report: GitHubAnalysisReport

    def encode(self) -> bytes:
        value = self.model_dump_json().encode()
        if len(value) > MAX_ARTIFACT_BYTES:
            raise AnalysisResultError("analysis_report_too_large")
        return value


def persist_report(
    task: Task, result: StageResult, captured: CapturedSource, artifacts: ArtifactStore
):
    if (
        result.outcome != "completed"
        or result.output is not None
        or result.analysis is None
        or captured is None
    ):
        raise AnalysisResultError("analysis_result_invalid")
    if len(result.analysis.encode()) > MAX_ARTIFACT_BYTES:
        raise AnalysisResultError("analysis_report_too_large")
    try:
        report = GitHubAnalysisReport.model_validate_json(result.analysis)
        validate_report(report, task.analysis_job, captured)
        wrapper = ReportArtifact(task_id=task.id, job=task.analysis_job, report=report)
        value = wrapper.encode()
    except (ValidationError, KeyError):
        raise AnalysisResultError("analysis_result_invalid") from None
    ref = artifacts.put(value)
    return StageResult("completed", f"analysis:{ref.digest}:{ref.size}")


def read_report(task: Task, artifacts: ArtifactStore, pointer: str | None = None) -> ReportArtifact:
    value = pointer if pointer is not None else task.outputs.get("0:analyze", "")
    match = REPORT_POINTER.fullmatch(value)
    if task.analysis_job is None or not match:
        raise ArtifactError("analysis_report_unavailable")
    try:
        ref = ArtifactRef(digest=match[1], size=int(match[2]))
        wrapper = ReportArtifact.model_validate_json(artifacts.get(ref))
        if wrapper.task_id != task.id or wrapper.job != task.analysis_job:
            raise ArtifactError("analysis_report_identity_mismatch")
        validate_report(wrapper.report, wrapper.job)
        return wrapper
    except ValidationError:
        raise ArtifactError("analysis_artifact_invalid") from None


class AnalysisWorker:
    def __init__(self, captured: CapturedSource):
        self.captured = captured

    def execute(self, task):
        validate_current(task.analysis_job)
        report = analyze_capture(self.captured)
        return StageResult("completed", analysis=report.encode())


class ReviewWorker:
    def execute(self, task):
        if task.analysis_job is None or task.stages[task.checkpoint] != "approval":
            raise ValueError("invalid analysis review")
        return StageResult("approval")


class AnalysisJobs:
    def __init__(self, config: AgentConfig, database, api=None):
        self.config, self.database, self.api = config, database, api

    def task(self, task_id):
        with self.database.transaction(readonly=True) as db:
            return (
                Snapshot.model_validate_json(
                    db.execute("SELECT payload FROM state WHERE id=1").fetchone()[0]
                )
                .tasks[task_id]
                .model_copy(deep=True)
            )

    def pin(
        self, repository: RepositoryName, ref=None, targets=("card", "case_study"), project_id=None
    ):
        from pydantic import TypeAdapter

        repository = TypeAdapter(RepositoryName).validate_python(repository).casefold()
        deadline = time.monotonic() + self.config.source.timeout_seconds

        def call(method, *args):
            if time.monotonic() >= deadline:
                raise SourceError("source_deadline_exceeded")
            value = method(repository, *args)
            if time.monotonic() >= deadline:
                raise SourceError("source_deadline_exceeded")
            return value

        if ref is not None:
            GitHubAnalyzer._ref(ref)
        metadata = GitHubAnalyzer._metadata(repository, call(self.api.repository))
        ref = ref if ref is not None else metadata.default_branch
        if ref is None:
            raise SourceError("source_empty_repository")
        GitHubAnalyzer._ref(ref)
        commit = Commit.model_validate(call(self.api.source_commit, ref))
        if re.fullmatch(r"[0-9a-fA-F]{40}", ref) and ref.casefold() != commit.sha:
            raise SourceError("source_commit_mismatch")
        current = GitHubAnalyzer._metadata(repository, call(self.api.repository))
        if metadata.id != current.id or (
            project_id is not None
            and (
                project_id != current.id
                or self.config.discovery is None
                or exclusion(current, self.config.discovery) is not None
            )
        ):
            raise SourceError("source_repository_changed")
        return AnalysisJob(
            repository=repository,
            repository_id=current.id,
            commit_sha=commit.sha,
            tree_sha=commit.commit.tree.sha,
            targets=targets,
            analysis_limits=self.config.analysis,
            source_limits=self.config.source,
        )

    def _backup(self):
        path = self.config.state_path
        if self.database.is_shared or not path.exists():
            return
        with closing(sqlite3.connect(path, timeout=30)) as source:
            row = source.execute("SELECT payload FROM state WHERE id=1").fetchone()
            if row is not None and Snapshot.model_validate_json(row[0]).schema_version == 1:
                backup = path.with_name(f"{path.name}.before-analysis-jobs-{uuid4().hex}.sqlite3")
                with closing(sqlite3.connect(backup)) as target:
                    source.backup(target)

    def enqueue(self, repository, key, *, ref=None, targets=("card", "case_study"), priority=0):
        job = self.pin(repository, ref, targets)
        self._backup()
        scheduler = Scheduler(
            SQLiteStateStore(self.config.state_path, database=self.database), self.config
        )
        return scheduler.enqueue(repository, key, priority=priority, analysis_job=job)

    def _scope(self, db, task):
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        row = (
            db.execute(
                "SELECT repository_id,targets FROM project_tasks WHERE task_id=?", (task.id,)
            ).fetchone()
            if "project_tasks" in tables
            else None
        )
        if row is None:
            return ("card", "case_study"), None
        if self.config.discovery is None:
            raise AnalysisError("analysis_project_configuration_required")
        record = db.execute(
            "SELECT present,payload FROM repositories WHERE id=?", (row["repository_id"],)
        ).fetchone()
        if record is None or not record["present"]:
            raise AnalysisError("analysis_project_not_eligible")
        repository = PublicRepository.model_validate_json(record["payload"])
        if (
            repository.full_name.casefold() != task.repository.casefold()
            or exclusion(repository, self.config.discovery) is not None
        ):
            raise AnalysisError("analysis_project_not_eligible")
        return tuple(sorted(json.loads(row["targets"]))), row["repository_id"]

    @staticmethod
    def _unprepared(db, task_id):
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='stage_checkpoints' AND type='table'"
        ).fetchone()
        if (
            exists
            and db.execute(
                "SELECT 1 FROM stage_checkpoints WHERE task_id=? LIMIT 1", (task_id,)
            ).fetchone()
        ):
            raise ArtifactError("analysis_binding_requires_unstarted_task")

    def bind(self, task_id, commit, *, apply=False):
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise AnalysisError("analysis_binding_requires_full_commit")
        with self.database.transaction(readonly=True) as db:
            task = Snapshot.model_validate_json(
                db.execute("SELECT payload FROM state WHERE id=1").fetchone()[0]
            ).tasks[task_id]
            self._bindable(task)
            self._unprepared(db, task_id)
            targets, project_id = self._scope(db, task)
        job = self.pin(task.repository, commit, targets, project_id)
        if task.analysis_job is not None and task.analysis_job != job:
            raise ArtifactError("analysis_job_is_immutable")
        result = {
            "status": "preview",
            "task_id": task_id,
            "analysis_job": job.model_dump(mode="json"),
        }
        if not apply:
            return result
        self._backup()
        store = SQLiteStateStore(self.config.state_path, database=self.database)
        scheduler = Scheduler(store, self.config)
        with self.database.transaction() as db, store.snapshot_in(db) as snapshot:
            current = snapshot.tasks[task_id]
            self._bindable(current)
            self._unprepared(db, task_id)
            if self._scope(db, current) != (targets, project_id):
                raise ArtifactError("analysis_scope_changed")
            if current.analysis_job is not None:
                if current.analysis_job != job:
                    raise ArtifactError("analysis_job_is_immutable")
                return {**result, "status": "already_bound"}
            if current.repository != task.repository:
                raise ArtifactError("analysis_scope_changed")
            snapshot.schema_version = max(2, snapshot.schema_version)
            bound = Task.model_validate(
                {**current.model_dump(), "analysis_job": job, "stages": ["analyze", "approval"]}
            )
            snapshot.tasks[task_id] = bound
            scheduler._event(snapshot, bound, "analysis_source_bound", "local-user")
            if bound.state == TaskState.READY:
                signal(db, event="analysis_source_bound", now=time.time())
        return {**result, "status": "bound"}

    @staticmethod
    def _bindable(task):
        if (
            task.generation_job is not None
            or task.state not in {TaskState.QUEUED, TaskState.READY}
            or task.checkpoint
            or task.outputs
            or task.retries
            or task.fail_once
            or task.simulated_failure_seen
        ):
            raise ArtifactError("analysis_binding_requires_unstarted_task")
