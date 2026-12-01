"""Strict, non-secret JSON configuration."""

from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator


def repository_path(value: str) -> str:
    if value.split("/")[-1] in {".", ".."}:
        raise ValueError("invalid repository path")
    return value


AccountName = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")]
RepositoryName = Annotated[
    str,
    Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$"),
    AfterValidator(repository_path),
]


class DiscoveryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    account: AccountName
    account_type: Literal["user", "organization"] = "user"
    issue_repository: RepositoryName
    source_repository: RepositoryName
    exclude_repositories: tuple[RepositoryName, ...] = ()
    include_forks: bool = False
    include_archived: bool = False
    mentions: tuple[AccountName, ...] = ()


class IssueCommandsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Opt in explicitly; discovery mentions and repository ownership grant no authority.
    authorized_users: tuple[AccountName, ...] = ()


class SharedStateConfig(BaseModel):
    """Opt-in remote storage; existing runtime commands remain local in Phase 4a."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    repository: RepositoryName
    # A deliberately simple dedicated branch name; no URL/ref/path metacharacters.
    branch: str = Field(
        default="portfolio-agent-state", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$"
    )


class DispatchConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    repository: RepositoryName
    workflow: str = Field(
        default="portfolio-worker.yml", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,70}\.ya?ml$"
    )
    ref: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")
    max_attempts: int = Field(default=5, ge=1, le=20)
    retry_base_seconds: int = Field(default=30, ge=1, le=3600)
    retry_cap_seconds: int = Field(default=3600, ge=1, le=86400)
    lease_seconds: int = Field(default=180, ge=1, le=3600)
    redispatch_seconds: int = Field(default=600, ge=1, le=86400)


class ExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    stage_timeout_seconds: float = Field(default=300, ge=0.05, le=5400)
    heartbeat_seconds: float = Field(default=30, ge=0.01, le=300)
    stop_grace_seconds: float = Field(default=2, ge=0.05, le=10)
    commit_reserve_seconds: float = Field(default=30, ge=0, le=300)


class AnalysisLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    max_entries: int = Field(default=10000, ge=1, le=50000)
    max_files: int = Field(default=300, ge=1, le=1000)
    max_depth: int = Field(default=20, ge=1, le=40)
    max_file_bytes: int = Field(default=131072, ge=1, le=1048576)
    max_total_bytes: int = Field(default=2097152, ge=1, le=8388608)
    max_dependencies: int = Field(default=200, ge=1, le=500)
    max_structure_facts: int = Field(default=200, ge=1, le=500)
    max_parse_nodes: int = Field(default=10000, ge=1, le=50000)
    timeout_seconds: float = Field(default=10.0, ge=0.05, le=60)


class SourceLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    max_requests: int = Field(default=100, ge=4, le=1000)
    timeout_seconds: float = Field(default=120.0, ge=1, le=600)


class GenerationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)

    provider: Literal["mock", "ollama", "llama_cpp"] = "mock"
    model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")
    endpoint: str | None = Field(default=None, max_length=100)
    max_output_tokens: int = Field(default=2048, ge=128, le=8192)
    context_tokens: int = Field(default=16384, ge=1024, le=131072)
    ollama_gpu_layers: int | None = Field(default=None, ge=0, le=1000, strict=True)
    max_facts: int = Field(default=100, ge=1, le=200)
    max_claims: int = Field(default=20, ge=1, le=50)
    max_context_bytes: int = Field(default=32768, ge=1024, le=65536)
    max_response_bytes: int = Field(default=32768, ge=256, le=65536)
    max_draft_bytes: int = Field(default=131072, ge=1024, le=262144)
    timeout_seconds: float = Field(default=5.0, ge=0.05, le=600)

    @field_validator("endpoint")
    @classmethod
    def local_endpoint(cls, value):
        if value is None:
            return value
        parsed = urlsplit(value)
        if (
            parsed.scheme != "http"
            or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
            or "?" in value
            or "#" in value
            or parsed.port is None
            or not 1 <= parsed.port <= 65535
        ):
            raise ValueError("explicit loopback HTTP endpoint required")
        host = "[::1]" if parsed.hostname == "::1" else "127.0.0.1"
        return f"http://{host}:{parsed.port}"

    @model_validator(mode="after")
    def provider_settings(self):
        if self.ollama_gpu_layers is not None and self.provider != "ollama":
            raise ValueError("GPU layer option requires Ollama")
        if self.provider == "mock" and (self.model is not None or self.endpoint is not None):
            raise ValueError("mock has no model or endpoint")
        if self.provider != "mock" and (not self.model or self.model.endswith("-cloud")):
            raise ValueError("explicit local model required")
        if self.max_output_tokens >= self.context_tokens:
            raise ValueError("context must exceed output budget")
        return self


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state_path: Path = Path(".portfolio-agent/state.sqlite3")
    max_retries: int = Field(default=3, ge=0, le=20)
    retry_base_seconds: int = Field(default=30, ge=1, le=3600)
    retry_cap_seconds: int = Field(default=3600, ge=1, le=86400)
    lease_seconds: int = Field(default=300, ge=1, le=86400)
    job_budget_seconds: int = Field(default=5400, ge=1, le=21600)
    discovery: DiscoveryConfig | None = None
    issue_commands: IssueCommandsConfig = Field(default_factory=IssueCommandsConfig)
    shared_state: SharedStateConfig | None = None
    dispatch: DispatchConfig | None = None
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    analysis: AnalysisLimits = Field(default_factory=AnalysisLimits)
    source: SourceLimits = Field(default_factory=SourceLimits)
    generation: GenerationConfig = Field(default_factory=GenerationConfig)

    @classmethod
    def load(cls, path: Path | None = None) -> "AgentConfig":
        return cls() if path is None else cls.model_validate_json(path.read_text())
