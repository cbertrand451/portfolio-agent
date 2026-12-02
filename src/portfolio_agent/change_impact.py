"""Conservative impact planning from approved, immutable analysis artifacts."""

from typing import Literal

from pydantic import Field

from .artwork import identity
from .content_models import Digest, Target
from .evidence import Record
from .feedback import FeedbackMemory
from .generation import GenerationError, _catalog
from .generation_jobs import GenerationJobs, read_draft
from .jobs import AnalysisJobs, read_report
from .models import TaskState


class ImpactPlan(Record):
    contract: Literal["portfolio-change-impact-v1"] = "portfolio-change-impact-v1"
    repository: str
    before_task_id: str
    after_task_id: str
    before_report_sha256: Digest
    after_report_sha256: Digest
    memory_revision: Digest
    generation_config_sha256: Digest
    baseline_task_id: str | None = None
    baseline_draft_sha256: Digest | None = None
    requested_targets: tuple[Target, ...]
    affected_targets: tuple[Target, ...]
    sections: tuple[str, ...]
    classification: Literal[
        "no_portfolio_change",
        "documentation_only",
        "technical_change",
        "structure_change",
        "evidence_refresh",
        "coverage_changed",
        "requested_redesign",
    ]
    changed_files: tuple[str, ...] = Field(max_length=2000)
    uninspected_changes: tuple[str, ...] = Field(max_length=2000)
    redesign_requested: bool
    preserve_visual_identity: bool
    publication_authorized: Literal[False] = False

    @property
    def sha256(self):
        return identity(self.model_dump(mode="json"))


def _semantic(fact):
    return (fact.kind, fact.text, tuple((e.path, e.locator) for e in fact.evidence))


def compare_reports(before, after, requested_targets, *, redesign=False, baseline=None):
    """Report differences never imply features, architecture, test results or deployment."""
    if (
        before.repository.casefold() != after.repository.casefold()
        or before.source.repository_id != after.source.repository_id
    ):
        raise GenerationError("impact_repository_mismatch")
    old, new = ({f.path: f for f in report.files} for report in (before, after))
    # Git blob identities also detect changes to files the analyzer could not inspect.
    old_blobs, new_blobs = before.source.blob_shas, after.source.blob_shas
    paths = sorted(set(old) | set(new) | set(old_blobs) | set(new_blobs))
    changed = tuple(
        path
        for path in paths
        if old.get(path) != new.get(path) or old_blobs.get(path) != new_blobs.get(path)
    )
    uninspected = tuple(
        path
        for path in changed
        if any(
            path in blobs and (path not in inventory or inventory[path].status != "inspected")
            for inventory, blobs in ((old, old_blobs), (new, new_blobs))
        )
    )
    a, b = _catalog(before), _catalog(after)
    meanings_a, meanings_b = {_semantic(x) for x in a}, {_semantic(x) for x in b}
    kinds = {f.kind for f in a + b if (_semantic(f) in meanings_a) != (_semantic(f) in meanings_b)}
    sections = set()
    if kinds & {"project", "language_inventory"}:
        sections.update(("summary", "overview"))
    if kinds & {"dependency", "entry_point"}:
        sections.add("technical_stack")
    if "structure" in kinds:
        sections.add("structure")
    # Same claim with changed evidence needs a fresh binding, even if its words agree.
    if not sections and {f.id for f in a} != {f.id for f in b}:
        sections.add("evidence")
    # Older approved provider output may select any grounded fact in its summary.
    # Do not infer its contents from the decoding schema, which a backend can ignore.
    if baseline is None:
        if sections:
            sections.add("summary")
    elif any(claim.fact_id not in {fact.id for fact in b} for claim in baseline.summary):
        sections.add("summary")
    coverage_changed = (
        before.limits != after.limits
        or before.source_limits != after.source_limits
        or before.skipped != after.skipped
        or before.manifest_errors != after.manifest_errors
        or before.structure.issues != after.structure.issues
        or bool(uninspected)
        or (
            before.source.tree_sha != after.source.tree_sha
            and (any(before.skipped.values()) or any(after.skipped.values()) or not changed)
        )
    )
    if coverage_changed:
        sections.add("limitations")
    affected = set()
    if "summary" in sections:
        affected.add("card")
    if sections:
        affected.add("case_study")
    if redesign:
        affected.update(requested_targets)
        classification = "requested_redesign"
    elif coverage_changed:
        # Do not confidently suppress a target when the inspection scope changed.
        affected.update(requested_targets)
        classification = "coverage_changed"
    elif "structure" in sections:
        classification = "structure_change"
    elif kinds:
        classification = "technical_change"
    elif sections:
        classification = "evidence_refresh"
    elif changed and all(
        (new.get(p) or old.get(p)).role == "documentation" for p in changed if p in new or p in old
    ):
        classification = "documentation_only"
    else:
        classification = "no_portfolio_change"
    return dict(
        classification=classification,
        changed_files=changed,
        uninspected_changes=uninspected,
        sections=tuple(sorted(sections)),
        affected_targets=tuple(sorted(affected & set(requested_targets))),
        redesign_requested=redesign,
        preserve_visual_identity=not redesign,
    )


class ChangeImpact:
    def __init__(self, config, database, artifacts):
        self.config, self.database, self.artifacts = config, database, artifacts

    def plan(
        self, before_id, after_id, targets=("case_study",), *, redesign=False, baseline_task_id=None
    ):
        jobs = AnalysisJobs(self.config, self.database)
        before, after = jobs.task(before_id), jobs.task(after_id)
        chosen = tuple(sorted(targets))
        if (
            not chosen
            or len(set(chosen)) != len(chosen)
            or not set(chosen) <= {"card", "case_study"}
        ):
            raise GenerationError("impact_invalid_targets")
        for task in (before, after):
            if (
                task.analysis_job is None
                or task.state != TaskState.COMPLETED
                or task.checkpoint != len(task.stages)
            ):
                raise GenerationError("impact_requires_approved_analysis")
            if not set(chosen) <= set(task.analysis_job.targets):
                raise GenerationError("impact_scope_mismatch")
        old, new = (read_report(task, self.artifacts) for task in (before, after))
        baseline_digest = None
        baseline_draft = None
        if baseline_task_id is not None:
            baseline = jobs.task(baseline_task_id)
            if (
                baseline.state != TaskState.COMPLETED
                or baseline.generation_job is None
                or baseline.generation_job.analysis_task_id != before_id
                or baseline.reviewed_draft_sha256 is None
                or not set(chosen) <= set(baseline.generation_job.targets)
            ):
                raise GenerationError("impact_invalid_baseline")
            baseline_draft = read_draft(baseline, self.database, self.artifacts).draft
            baseline_digest = baseline.reviewed_draft_sha256
        details = compare_reports(
            old.report, new.report, chosen, redesign=redesign, baseline=baseline_draft
        )
        revision = FeedbackMemory(self.config, self.database).history()["revision"]
        return ImpactPlan(
            repository=new.report.repository,
            before_task_id=before.id,
            after_task_id=after.id,
            before_report_sha256=before.outputs["0:analyze"].split(":")[1],
            after_report_sha256=after.outputs["0:analyze"].split(":")[1],
            memory_revision=revision,
            generation_config_sha256=identity(self.config.generation.model_dump(mode="json")),
            baseline_task_id=baseline_task_id,
            baseline_draft_sha256=baseline_digest,
            requested_targets=chosen,
            **details,
        )

    def enqueue(
        self, before_id, after_id, targets, plan_sha256, *, redesign=False, baseline_task_id=None
    ):
        plan = self.plan(
            before_id, after_id, targets, redesign=redesign, baseline_task_id=baseline_task_id
        )
        if plan.sha256 != plan_sha256:
            raise GenerationError("impact_plan_changed")
        if not plan.affected_targets:
            return {
                "plan_sha256": plan.sha256,
                "queued": False,
                "reason": plan.classification,
                "publication_authorized": False,
            }
        # Existing durable jobs preserve their separate ready/content/design gates.
        sections = tuple(
            s for s in plan.sections if s in {"summary", "overview", "technical_stack", "structure"}
        )
        if redesign:
            sections = ("summary", "overview", "technical_stack", "structure")
        task = GenerationJobs(self.config, self.database, self.artifacts).enqueue(
            after_id,
            "impact-" + plan.sha256,
            targets=plan.affected_targets,
            baseline_task_id=baseline_task_id,
            refinement_sections=sections,
            impact_sha256=plan.sha256,
            expected_feedback_revision=plan.memory_revision,
        )
        return {
            "plan_sha256": plan.sha256,
            "queued": True,
            "task_id": task.id,
            "targets": list(plan.affected_targets),
            "sections": list(plan.sections),
            "preserve_visual_identity": plan.preserve_visual_identity,
            "publication_authorized": False,
        }
