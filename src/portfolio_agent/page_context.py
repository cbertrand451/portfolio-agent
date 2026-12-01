"""Bounded author context; supplying text never creates a content approval."""

import hashlib
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .config import RepositoryName
from .content_models import Digest, UnknownField
from .evidence import Record

CONTEXT_TITLES = {
    "purpose": "Problem and purpose",
    "category": "Project category",
    "intended_users": "Intended users",
    "maturity": "Current maturity",
    "architecture": "Architecture walkthrough",
    "engineering_decisions": "Decisions and tradeoffs",
    "deployment_status": "Deployment",
    "performance_metrics": "Results and evaluation",
}


def draft_content_digest(draft):
    return hashlib.sha256(draft.model_dump_json().encode()).hexdigest()


class AuthorNote(Record):
    field: UnknownField
    text: str = Field(min_length=1, max_length=2000)
    supporting_fact_ids: tuple[Digest, ...] = Field(default=(), max_length=10)

    @field_validator("text")
    @classmethod
    def readable_text(cls, value):
        if not value.strip() or any(not c.isprintable() and c != "\n" for c in value):
            raise ValueError("context must contain readable text")
        return value

    @field_validator("supporting_fact_ids")
    @classmethod
    def unique_references(cls, value):
        if len(value) != len(set(value)):
            raise ValueError("duplicate supporting fact")
        return value


class AuthorContext(Record):
    contract: Literal["case-study-author-context-v1"] = "case-study-author-context-v1"
    status: Literal["unreviewed_author_context"] = "unreviewed_author_context"
    repository: RepositoryName
    report_sha256: Digest
    draft_request_sha256: Digest
    draft_content_sha256: Digest
    notes: tuple[AuthorNote, ...] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def unique_fields(self):
        if len({note.field for note in self.notes}) != len(self.notes):
            raise ValueError("one context note per field")
        return self

    def matches(self, draft):
        facts = {c.fact_id for c in draft.summary}
        facts.update(c.fact_id for section in draft.sections for c in section.claims)
        return (
            self.repository == draft.source.repository
            and self.report_sha256 == draft.source.report_sha256
            and self.draft_request_sha256 == draft.request_sha256
            and self.draft_content_sha256 == draft_content_digest(draft)
            and all(set(note.supporting_fact_ids) <= facts for note in self.notes)
        )
