"""Durable website PR requests with explicit identities and one reserved PR POST."""

import re
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from .config import RepositoryName
from .content_models import Digest
from .evidence import Record
from .publishing import PackageBinding, identity
from .source import GitSHA, git_sha


def branch_name(value):
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/_.-]{0,120}", value)
        or ".." in value
        or any(not p or p.endswith((".", ".lock")) for p in value.split("/"))
    ):
        raise ValueError("invalid publication base branch")
    if value.startswith("codex/portfolio-"):
        raise ValueError("review branches cannot be publication bases")
    return value


BaseBranch = Annotated[str, AfterValidator(branch_name)]
KEYS = (
    "plan_sha256",
    "repository",
    "repository_id",
    "base_branch",
    "base_sha",
    "base_tree",
    "tree_sha",
    "actor_id",
)
COMMIT_NAME = "Portfolio Agent"
COMMIT_EMAIL = "portfolio-agent@users.noreply.github.com"


def commit_message(request):
    return f"Prepare portfolio review {request.request_sha256}\n"


def commit_body(request):
    person = {
        "name": COMMIT_NAME,
        "email": COMMIT_EMAIL,
        "date": datetime.fromtimestamp(request.bound_at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return {
        "message": commit_message(request),
        "tree": request.tree_sha,
        "parents": [request.base_sha],
        "author": person,
        "committer": person,
    }


def commit_sha(request):
    person = f"{COMMIT_NAME} <{COMMIT_EMAIL}> {request.bound_at} +0000"
    data = (
        f"tree {request.tree_sha}\nparent {request.base_sha}\nauthor {person}\n"
        f"committer {person}\n\n{commit_message(request)}"
    )
    return git_sha("commit", data.encode())


class PublicationRequest(Record):
    contract: Literal["portfolio-publication-pr-v1"] = "portfolio-publication-pr-v1"
    request_sha256: Digest
    plan_sha256: Digest
    plan_directory: str = Field(min_length=1, max_length=2000)
    repository: RepositoryName
    repository_id: int = Field(gt=0, strict=True)
    base_branch: BaseBranch
    base_sha: GitSHA
    base_tree: GitSHA
    tree_sha: GitSHA
    actor_id: int = Field(gt=0, strict=True)
    packages: tuple[PackageBinding, ...] = Field(min_length=1, max_length=2)
    bound_at: int = Field(ge=0, le=4102444800, strict=True)
    state: Literal["prepared", "pr_reserved", "opened"] = "prepared"
    reserved_at: int | None = Field(default=None, ge=0, strict=True)
    opened_at: int | None = Field(default=None, ge=0, strict=True)
    pr_number: int | None = Field(default=None, gt=0, strict=True)
    publication_authorized: Literal[False] = False

    @property
    def branch(self):
        return "codex/portfolio-" + self.request_sha256[:32]

    @property
    def commit_sha(self):
        return commit_sha(self)

    @property
    def pr_url(self):
        return (
            f"https://github.com/{self.repository}/pull/{self.pr_number}"
            if self.pr_number
            else None
        )

    @model_validator(mode="after")
    def coherent(self):
        if self.repository != self.repository.casefold() or self.request_sha256 != identity(
            {key: getattr(self, key) for key in KEYS}
        ):
            raise ValueError("publication request identity mismatch")
        if (
            len({(p.repository.casefold(), p.target) for p in self.packages}) != len(self.packages)
            or len({p.repository.casefold() for p in self.packages}) != 1
        ):
            raise ValueError("invalid request package scope")
        if (self.reserved_at is None) != (self.state == "prepared") or (self.state == "opened") != (
            self.opened_at is not None and self.pr_number is not None
        ):
            raise ValueError("invalid publication PR state")
        if self.state != "opened" and (self.opened_at is not None or self.pr_number is not None):
            raise ValueError("unexpected publication PR identity")
        if (
            self.reserved_at is not None
            and self.reserved_at < self.bound_at
            or self.opened_at is not None
            and self.opened_at < self.reserved_at
        ):
            raise ValueError("invalid publication PR timestamps")
        return self


def request_summary(request):
    return {
        **request.model_dump(mode="json"),
        "branch": request.branch,
        "commit_sha": request.commit_sha,
        "pr_url": request.pr_url,
    }


def pull_body(request, plan):
    project = request.packages[0].repository
    targets = ", ".join(p.target for p in request.packages)
    title = f"Update portfolio: {project} ({targets})"
    changed = "\n".join(f"- {c.action}: `{c.path}`" for c in plan.changes[:60])
    more = (
        f"\n- Plus {len(plan.changes) - 60} additional files in the verified plan."
        if len(plan.changes) > 60
        else ""
    )
    evidence = "\n".join(
        f"- {p.kind}: package `{p.package_sha256}`, design receipt `{p.review_sha256}`."
        for p in request.packages
    )
    body = (
        f"<!-- portfolio-publication:{request.request_sha256} -->\n"
        f"Prepares reviewed portfolio output for `{project}` ({targets}).\n\n"
        f"Plan: `{request.plan_sha256}`\nBase: `{request.base_sha}`\n"
        f"Proposed commit: `{request.commit_sha}`\n\n"
        f"Changed files ({len(plan.changes)}):\n{changed}{more}\n\n"
        f"Validation and review identities:\n{evidence}\n\n"
        "Content and exact-package design approval were independently rechecked. "
        "The change is scoped to generated output and its ownership index. "
        "Unresolved questions remain disclosed in the packages.\n\n"
        "This is a draft for human review. Final publication, merge and deployment "
        "are not authorized by this request."
    )
    return {
        "title": title,
        "body": body,
        "head": request.branch,
        "base": request.base_branch,
        "draft": True,
        "maintainer_can_modify": False,
    }
