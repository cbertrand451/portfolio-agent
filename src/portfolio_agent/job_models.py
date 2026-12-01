"""Immutable, compact execution identity for explicitly opted-in analysis jobs."""

import sys
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import AnalysisLimits, GenerationConfig, RepositoryName, SourceLimits


class AnalysisJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract: Literal["github-analysis-job-v1"] = "github-analysis-job-v1"
    repository: RepositoryName
    repository_id: int = Field(gt=0, strict=True)
    commit_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    tree_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    targets: tuple[Literal["card", "case_study"], ...] = ("card", "case_study")
    analysis_contract: str = "local-repository-analysis-v2"
    source_contract: str = "github-repository-analysis-v2"
    structure_contract: str = "static-evidence-v1"
    parser_runtime: str = (
        f"python-{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    )
    analysis_limits: AnalysisLimits = Field(default_factory=AnalysisLimits)
    source_limits: SourceLimits = Field(default_factory=SourceLimits)

    @field_validator("targets")
    @classmethod
    def canonical_targets(cls, value):
        if not value or len(value) != len(set(value)):
            raise ValueError("empty or duplicate analysis targets")
        return tuple(sorted(value))


class GenerationJob(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract: Literal["portfolio-generation-job-v1"] = "portfolio-generation-job-v1"
    analysis_task_id: str = Field(min_length=1, max_length=200)
    analysis_ref: str = Field(pattern=r"^analysis:[0-9a-f]{64}:[1-9][0-9]{0,6}$")
    analysis_job: AnalysisJob
    targets: tuple[Literal["card", "case_study"], ...]
    generation: GenerationConfig
    model_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    request_contract: str = "portfolio-draft-request-v2"
    draft_contract: str = "portfolio-content-draft-v2"

    @field_validator("targets")
    @classmethod
    def canonical_targets(cls, value):
        if not value or len(value) != len(set(value)):
            raise ValueError("empty or duplicate generation targets")
        return tuple(sorted(value))

    @model_validator(mode="after")
    def valid_scope_and_provider(self):
        if not set(self.targets) <= set(self.analysis_job.targets):
            raise ValueError("generation cannot widen approved targets")
        if self.generation.provider == "mock" and self.model_digest is not None:
            raise ValueError("mock has no model digest")
        return self
