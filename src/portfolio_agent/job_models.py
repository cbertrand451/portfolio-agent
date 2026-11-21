"""Immutable, compact execution identity for explicitly opted-in analysis jobs."""

import sys
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import AnalysisLimits, RepositoryName, SourceLimits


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
