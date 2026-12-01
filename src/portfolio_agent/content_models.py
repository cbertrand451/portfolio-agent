"""Versioned, unreviewed content previews built only from referenced catalog facts."""

from typing import Annotated, Literal

from pydantic import ConfigDict, Field, model_validator

from .config import GenerationConfig, RepositoryName
from .evidence import Evidence, Record

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Target = Literal["card", "case_study"]
SectionKey = Literal["overview", "technical_stack", "structure"]
UnknownField = Literal[
    "purpose",
    "category",
    "intended_users",
    "maturity",
    "architecture",
    "engineering_decisions",
    "deployment_status",
    "performance_metrics",
]


class DraftSource(Record):
    kind: Literal["analysis_file", "approved_task"]
    repository: RepositoryName
    report_sha256: Digest
    analysis_input_sha256: Digest
    task_id: str | None = Field(default=None, max_length=200)
    commit_sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    targets: tuple[Target, ...] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def coherent_source(self):
        if len(set(self.targets)) != len(self.targets):
            raise ValueError("duplicate targets")
        if self.kind == "approved_task" and (not self.task_id or not self.commit_sha):
            raise ValueError("approved task provenance required")
        if self.kind == "analysis_file" and self.task_id is not None:
            raise ValueError("file input cannot claim task approval")
        return self


class ProviderIdentity(Record):
    name: str = Field(min_length=1, max_length=100)
    contract: str = Field(min_length=1, max_length=100)
    kind: Literal["mock", "local_model"]
    model: str | None = Field(default=None, max_length=100)


class CatalogFact(Record):
    id: Digest
    kind: Literal["project", "language_inventory", "dependency", "entry_point", "structure"]
    text: str = Field(min_length=1, max_length=700)
    report_locator: str = Field(min_length=1, max_length=300)
    evidence: tuple[Evidence, ...] = Field(max_length=3)


class DraftRequest(Record):
    schema_version: Literal[2] = 2
    contract: Literal["portfolio-draft-request-v2"] = "portfolio-draft-request-v2"
    request_sha256: Digest
    source: DraftSource
    provider: ProviderIdentity
    limits: GenerationConfig
    instructions: str
    facts: tuple[CatalogFact, ...] = Field(max_length=200)
    unknown_fields: tuple[UnknownField, ...] = Field(max_length=8)
    omitted_facts: int = Field(ge=0, strict=True)


class SectionPlan(Record):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    key: SectionKey
    fact_ids: tuple[Digest, ...] = Field(min_length=1, max_length=50)


class DraftPlan(Record):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    schema_version: Literal[1]
    request_sha256: Digest
    summary_fact_ids: tuple[Digest, ...] = Field(max_length=3)
    sections: tuple[SectionPlan, ...] = Field(max_length=3)
    clarification_fields: tuple[UnknownField, ...] = Field(max_length=8)


class GroundedClaim(Record):
    fact_id: Digest
    text: str
    report_locator: str
    evidence: tuple[Evidence, ...]


class DraftSection(Record):
    key: SectionKey
    title: str
    claims: tuple[GroundedClaim, ...]


class DraftParagraph(Record):
    key: Literal["summary", "overview", "technical_stack", "structure"]
    text: str = Field(min_length=1, max_length=35050)
    fact_ids: tuple[Digest, ...] = Field(min_length=1, max_length=50)


class ContentDraft(Record):
    schema_version: Literal[2] = 2
    contract: Literal["portfolio-content-draft-v2"] = "portfolio-content-draft-v2"
    status: Literal["unreviewed_preview"] = "unreviewed_preview"
    request_sha256: Digest
    source: DraftSource
    provider: ProviderIdentity
    summary: tuple[GroundedClaim, ...]
    sections: tuple[DraftSection, ...]
    narrative: tuple[DraftParagraph, ...]
    clarification_questions: tuple[str, ...]
    omitted_facts: int
    limitations: tuple[str, ...] = (
        "Mock output is a deterministic scaffold, not LLM-written prose.",
        "Claims describe bounded analysis evidence, not complete repository coverage.",
        "Declarations do not prove runtime behavior, passing tests, deployment or measured impact.",
        "Analysis-file previews are unapproved and not independently authenticated.",
        "Analysis approval does not approve this content or authorize publication.",
    )
