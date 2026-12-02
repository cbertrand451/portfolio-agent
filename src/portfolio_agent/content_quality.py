"""Inspectable evidence-selection metrics; no claim of visual or editorial judgment."""

from .benchmarks import evaluate
from .generation import build_request
from .generation_jobs import DRAFT_POINTER, GenerationJobs, generation_source, read_draft
from .providers import configured_provider


def content_quality(task_id, config, database, artifacts):
    task = GenerationJobs(config, database, artifacts).task(task_id)
    report = generation_source(task, database, artifacts)
    draft = read_draft(task, database, artifacts, report=report).draft
    job = task.generation_job
    request = build_request(
        report, draft.source, job.generation, configured_provider(job.generation)
    )
    available = {f.kind for f in request.facts}
    if "case_study" not in job.targets:
        available &= {"project", "language_inventory"}
    evaluation = evaluate(draft, request, available)
    selected = [*draft.summary, *(c for s in draft.sections for c in s.claims)]
    facts = {f.id: f for f in request.facts}
    kinds = {facts[c.fact_id].kind for c in selected}
    coverage = round(100 * len(kinds & available) / len(available)) if available else 100
    grounded = all(
        c.fact_id in facts
        and c.text == facts[c.fact_id].text
        and c.evidence == facts[c.fact_id].evidence
        for c in selected
    )
    # Weights are explicit; these metrics never replace content/design approval.
    score = (
        (60 if grounded and selected else 0)
        + round(0.3 * coverage)
        + (10 if "unknowns_not_preserved" not in evaluation["issues"] else 0)
    )
    return {
        "contract": "portfolio-content-quality-v1",
        "task_id": task_id,
        "draft_sha256": DRAFT_POINTER.fullmatch(task.outputs["0:generate"])[1],
        "request_sha256": request.request_sha256,
        "evidence_selection_score": score,
        "weights": {
            "grounded_nonempty_claims": 60,
            "available_kind_coverage": 30,
            "preserved_unknowns": 10,
        },
        "available_kinds": sorted(available),
        "selected_kinds": sorted(kinds),
        "kind_coverage_percent": coverage,
        "claim_count": len(selected),
        "omitted_fact_count": request.omitted_facts,
        "issues": evaluation["issues"],
        "scope": "bounded_evidence_selection_only",
        "publication_authorized": False,
    }
