"""Deterministic section refresh; untouched selections are rebound to current evidence."""

import json

from .generation import QUESTIONS, GenerationError, build_request, generate_preview
from .providers import configured_provider


class SelectionReplay:
    def __init__(self, identity, selection_json):
        self.identity, self.selection_json = identity, selection_json

    def generate_structured(self, request, schema):
        return self.selection_json.encode()


def _meaning(claim):
    return (claim.text, tuple((e.path, e.locator) for e in claim.evidence))


def compile_selection(report, source, config, baseline, sections):
    if config.provider != "mock":
        raise GenerationError("refinement_requires_mock_provider")
    provider = configured_provider(config)
    candidate = generate_preview(report, source, config, provider)
    request = build_request(report, source, config, provider)
    lookup = {}
    for fact in request.facts:
        lookup.setdefault(_meaning(fact), []).append(fact.id)
    old = {"summary": baseline.summary, **{s.key: s.claims for s in baseline.sections}}
    new = {"summary": candidate.summary, **{s.key: s.claims for s in candidate.sections}}
    groups = {}
    for key in ("summary", "overview", "technical_stack", "structure"):
        if key != "summary" and "case_study" not in source.targets:
            continue
        if key in sections:
            groups[key] = [c.fact_id for c in new.get(key, ())]
        else:
            ids = []
            for claim in old.get(key, ()):
                choices = lookup.get(_meaning(claim), [])
                if len(choices) != 1:
                    raise GenerationError("refinement_unchanged_claim_unavailable_widen_scope")
                ids.append(choices[0])
            groups[key] = ids
    raw = json.dumps(
        {
            "schema_version": 1,
            "request_sha256": request.request_sha256,
            "summary_fact_ids": groups["summary"],
            "sections": [
                {"key": key, "fact_ids": ids}
                for key, ids in groups.items()
                if key != "summary" and ids
            ],
            "clarification_fields": list(QUESTIONS),
        }
    )
    # Reject collisions, budget overflows or a mismatched section before queueing.
    generate_preview(report, source, config, SelectionReplay(provider.identity, raw))
    return raw
