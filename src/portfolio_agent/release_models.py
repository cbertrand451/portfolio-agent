"""Exact publication authorization and separate merge/deployment evidence."""

import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, model_validator

from .config import RepositoryName
from .content_models import Digest
from .evidence import Record
from .publishing import ManagedFile, identity
from .source import GitSHA


def pages_url(value):
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or not re.fullmatch(r"[a-z0-9-]+\.github\.io", parts.hostname)
        or parts.port is not None
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
    ):
        raise ValueError("an HTTPS GitHub Pages URL is required")
    path = parts.path or "/"
    if not re.fullmatch(r"/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]*", path) or any(
        p in {".", ".."} for p in path.split("/")
    ):
        raise ValueError("invalid Pages base path")
    return f"https://{parts.hostname}" + path.rstrip("/") + "/"


PagesURL = Annotated[str, AfterValidator(pages_url)]


class CheckRequirement(Record):
    name: str = Field(min_length=1, max_length=200)
    app_id: int = Field(gt=0, strict=True)


class CheckEvidence(CheckRequirement):
    run_id: int = Field(gt=0, strict=True)
    head_sha: GitSHA


class StaticVerification(Record):
    scope: Literal["github_pages_static_output_v1"] = "github_pages_static_output_v1"
    deployment_id: int = Field(gt=0, strict=True)
    deployment_status_id: int = Field(gt=0, strict=True)
    commit_sha: GitSHA
    site_url: PagesURL
    files: tuple[ManagedFile, ...] = Field(min_length=1, max_length=201)
    checked_at: int = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def complete_files(self):
        paths = [f.path.casefold() for f in self.files]
        if len(paths) != len(set(paths)) or "portfolio-generated/index.json" not in paths:
            raise ValueError("incomplete static verification")
        return self


AUTH_KEYS = (
    "request_sha256",
    "request_digest",
    "repository",
    "repository_id",
    "actor_id",
    "pr_number",
    "head_sha",
    "base_sha",
    "tree_sha",
    "plan_sha256",
    "site_url",
    "required_checks",
)


class PublicationRelease(Record):
    contract: Literal["portfolio-publication-release-v1"] = "portfolio-publication-release-v1"
    authorization_sha256: Digest
    request_sha256: Digest
    request_digest: Digest
    repository: RepositoryName
    repository_id: int = Field(gt=0, strict=True)
    actor_id: int = Field(gt=0, strict=True)
    pr_number: int = Field(gt=0, strict=True)
    head_sha: GitSHA
    base_sha: GitSHA
    tree_sha: GitSHA
    plan_sha256: Digest
    site_url: PagesURL
    required_checks: tuple[CheckRequirement, ...] = Field(min_length=1, max_length=10)
    authorization_checks: tuple[CheckEvidence, ...] = Field(min_length=1, max_length=10)
    authorized_at: int = Field(ge=0, strict=True)
    state: Literal["authorized", "revoked", "merged", "verified"] = "authorized"
    revoked_at: int | None = Field(default=None, ge=0, strict=True)
    merged_at: int | None = Field(default=None, ge=0, strict=True)
    merge_commit_sha: GitSHA | None = None
    merger_id: int | None = Field(default=None, gt=0, strict=True)
    verification: StaticVerification | None = None

    @model_validator(mode="after")
    def coherent(self):
        context = self.model_dump(mode="json", include=set(AUTH_KEYS))
        if self.authorization_sha256 != identity(context):
            raise ValueError("authorization identity mismatch")
        owner, name = self.repository.split("/", 1)
        site = urlsplit(self.site_url)
        expected_path = "/" if name == owner + ".github.io" else f"/{name}/"
        if (
            self.repository != self.repository.casefold()
            or site.hostname != owner + ".github.io"
            or site.path.casefold() != expected_path
        ):
            raise ValueError("authorization site scope mismatch")
        policy = [(p.name, p.app_id) for p in self.required_checks]
        if (
            len({p.name for p in self.required_checks}) != len(policy)
            or policy != [(p.name, p.app_id) for p in self.authorization_checks]
            or any(p.head_sha != self.head_sha for p in self.authorization_checks)
        ):
            raise ValueError("incomplete publication check evidence")
        merged = self.state in {"merged", "verified"}
        if (self.revoked_at is not None) != (self.state == "revoked") or merged != (
            self.merged_at is not None
            and self.merge_commit_sha is not None
            and self.merger_id is not None
        ):
            raise ValueError("inconsistent release state")
        if (
            not merged
            and any(v is not None for v in (self.merged_at, self.merge_commit_sha, self.merger_id))
            or (self.verification is not None) != (self.state == "verified")
        ):
            raise ValueError("unexpected release evidence")
        if any(t is not None and t < self.authorized_at for t in (self.revoked_at, self.merged_at)):
            raise ValueError("invalid release timestamps")
        if self.verification and (
            self.verification.commit_sha != self.merge_commit_sha
            or self.verification.site_url != self.site_url
            or self.verification.checked_at < self.merged_at
        ):
            raise ValueError("deployment does not match the merged release")
        return self


def release_summary(release):
    return {
        **release.model_dump(mode="json"),
        "publication_authorized": release.state != "revoked",
        "publication_verified": release.state == "verified",
        "pr_url": f"https://github.com/{release.repository}/pull/{release.pr_number}",
    }
