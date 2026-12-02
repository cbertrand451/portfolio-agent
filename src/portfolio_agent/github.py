"""Bounded GitHub REST adapter. Repository data is never executed."""

import json
import os
from collections.abc import Iterator
from http.client import HTTPException
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from .config import AccountName, RepositoryName


class GitHubError(Exception):
    """Fixed, safe codes only; never include response bodies, headers, or tokens."""


class PublicRepository(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int = Field(gt=0, strict=True)
    full_name: RepositoryName
    private: bool = Field(strict=True)
    fork: bool = Field(strict=True)
    archived: bool = Field(strict=True)
    size: int = Field(ge=0, strict=True)
    default_branch: str | None = None


class Issue(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    number: int = Field(gt=0, strict=True)
    body: str | None = None
    pull_request: dict[str, Any] | None = None


class CommentAuthor(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int = Field(gt=0, le=2**63 - 1, strict=True)
    login: str = Field(min_length=1, max_length=100)
    type: Literal["User", "Bot", "Organization", "Mannequin"]


class IssueComment(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    id: int = Field(gt=0, le=2**63 - 1, strict=True)
    body: str = Field(max_length=65536)
    user: CommentAuthor
    issue_url: str = Field(max_length=500)
    created_at: AwareDatetime
    updated_at: AwareDatetime


class CommandIssue(Issue):
    state: Literal["open", "closed"]
    locked: bool = Field(strict=True)


class NoRedirects(HTTPRedirectHandler):
    # Do not forward credentials or repeat a POST to a redirect destination.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class GitHubClient:
    def __init__(self, token: str | None = None):
        self._token = token
        self._opener = build_opener(NoRedirects())

    @classmethod
    def from_environment(
        cls, *, require_token: bool = False, token_variable: str = "GITHUB_TOKEN"
    ) -> "GitHubClient":
        token = os.environ.get(token_variable) or os.environ.get("GITHUB_TOKEN") or None
        if require_token and not token:
            raise GitHubError("github_token_required")
        return cls(token)

    def _request(self, method: str, path: str, body: dict | None = None) -> Any:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "github-portfolio-agent",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        request = Request(f"https://api.github.com{path}", data, headers, method=method)
        try:
            with self._opener.open(request, timeout=30) as response:
                payload = response.read(4_000_001)
                if len(payload) > 4_000_000:
                    raise GitHubError("github_response_too_large")
                if getattr(response, "status", None) == 204 and not payload:
                    return None
                parsed = json.loads(payload)
                if parsed is None:
                    raise GitHubError("github_invalid_response")
                return parsed
        except HTTPError as error:
            limited = error.code == 429 or (
                error.code == 403
                and (
                    error.headers.get("X-RateLimit-Remaining") == "0"
                    or error.headers.get("Retry-After") is not None
                )
            )
            code = (
                "github_rate_limited"
                if limited
                else {
                    401: "github_authentication_failed",
                    403: "github_forbidden",
                    404: "github_not_found",
                    409: "github_conflict",
                    422: "github_validation_failed",
                }.get(error.code, "github_http_error")
            )
            raise GitHubError(code) from None
        except (URLError, OSError, ValueError, HTTPException):
            raise GitHubError("github_request_failed") from None

    def _pages(self, path: str) -> Iterator[dict]:
        # Numeric pagination stays on a fixed host and endpoint; never follow Link URLs.
        separator = "&" if "?" in path else "?"
        for page in range(1, 1001):
            records = self._request("GET", f"{path}{separator}per_page=100&page={page}")
            if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
                raise GitHubError("github_invalid_response")
            yield from records
            if len(records) < 100:
                return
        raise GitHubError("github_page_limit")

    def repositories(self, account: AccountName, account_type: str) -> list[PublicRepository]:
        prefix = "orgs" if account_type == "organization" else "users"
        # The user endpoint accepts owner/all/member; only the org endpoint accepts public.
        repository_type = "public" if account_type == "organization" else "owner"
        records = self._pages(f"/{prefix}/{account}/repos?type={repository_type}&sort=full_name")
        return [PublicRepository.model_validate(record) for record in records]

    def issues(self, repository: RepositoryName) -> list[Issue]:
        records = self._pages(f"/repos/{repository}/issues?state=all&sort=created&direction=asc")
        return [Issue.model_validate(record) for record in records]

    def check_destination(self, repository: RepositoryName) -> None:
        record = self._request("GET", f"/repos/{repository}")
        metadata = PublicRepository.model_validate(record)
        if metadata.private or metadata.archived or record.get("has_issues") is not True:
            raise GitHubError("github_destination_unavailable")

    def create_issue(self, repository: RepositoryName, title: str, body: str) -> Issue:
        if not self._token:
            raise GitHubError("github_token_required")
        record = self._request(
            "POST", f"/repos/{repository}/issues", {"title": title, "body": body}
        )
        return Issue.model_validate(record)

    def repository(self, repository: RepositoryName) -> PublicRepository:
        return PublicRepository.model_validate(self._request("GET", f"/repos/{repository}"))

    def source_commit(self, repository: RepositoryName, ref: str) -> dict:
        return self._request("GET", f"/repos/{repository}/commits/{quote(ref, safe='')}?per_page=1")

    def source_tree(self, repository: RepositoryName, sha: str) -> dict:
        return self._request("GET", f"/repos/{repository}/git/trees/{sha}")

    def source_blob(self, repository: RepositoryName, sha: str) -> dict:
        return self._request("GET", f"/repos/{repository}/git/blobs/{sha}")

    def issue(self, repository: RepositoryName, number: int) -> CommandIssue:
        return CommandIssue.model_validate(
            self._request("GET", f"/repos/{repository}/issues/{number}")
        )

    def comment(self, repository: RepositoryName, comment_id: int) -> IssueComment:
        return IssueComment.model_validate(
            self._request("GET", f"/repos/{repository}/issues/comments/{comment_id}")
        )

    def comments(self, repository: RepositoryName, number: int) -> list[IssueComment]:
        return [
            IssueComment.model_validate(row)
            for row in self._pages(f"/repos/{repository}/issues/{number}/comments")
        ]

    def authenticated_user(self) -> CommentAuthor:
        if not self._token:
            raise GitHubError("github_token_required")
        return CommentAuthor.model_validate(self._request("GET", "/user"))

    def create_comment(self, repository: RepositoryName, number: int, body: str) -> IssueComment:
        if not self._token:
            raise GitHubError("github_token_required")
        return IssueComment.model_validate(
            self._request("POST", f"/repos/{repository}/issues/{number}/comments", {"body": body})
        )

    def branch(self, repository: RepositoryName, branch: str) -> dict:
        return self._request("GET", f"/repos/{repository}/branches/{branch}")

    def state_file(self, repository: RepositoryName, branch: str) -> dict:
        return self._request(
            "GET", f"/repos/{repository}/contents/state/snapshot.json?ref={branch}"
        )

    def update_state_file(
        self,
        repository: RepositoryName,
        branch: str,
        content: str,
        message: str,
        previous_sha: str | None,
    ) -> dict:
        if not self._token:
            raise GitHubError("github_token_required")
        body = {"branch": branch, "content": content, "message": message}
        if previous_sha is not None:
            body["sha"] = previous_sha
        return self._request("PUT", f"/repos/{repository}/contents/state/snapshot.json", body)

    def dispatch_workflow(
        self, repository: RepositoryName, workflow: str, ref: str, generation: int
    ) -> None:
        if not self._token:
            raise GitHubError("github_token_required")
        result = self._request(
            "POST",
            f"/repos/{repository}/actions/workflows/{workflow}/dispatches",
            {"ref": ref, "inputs": {"generation": str(generation)}},
        )
        if result is not None:
            # Newer API responses include a run identity; older versions use 204.
            run_id = result.get("workflow_run_id") if isinstance(result, dict) else None
            if (
                type(run_id) is not int
                or run_id <= 0
                or result.get("run_url")
                != f"https://api.github.com/repos/{repository}/actions/runs/{run_id}"
                or result.get("html_url")
                != f"https://github.com/{repository}/actions/runs/{run_id}"
            ):
                raise GitHubError("github_invalid_response")

    def artifact_file(self, repository: RepositoryName, branch: str, digest: str) -> dict:
        return self._request(
            "GET", f"/repos/{repository}/contents/artifacts/{digest}.json?ref={branch}"
        )

    def publication_ref(self, repository, branch):
        return self._request("GET", f"/repos/{repository}/git/ref/heads/{quote(branch, safe='/')}")

    def publication_commit(self, repository, sha):
        return self._request("GET", f"/repos/{repository}/git/commits/{sha}")

    def _publication_write(self, path, body):
        if not self._token:
            raise GitHubError("github_token_required")
        if len(json.dumps(body).encode()) > 2 * 1024 * 1024:
            raise GitHubError("github_request_too_large")
        return self._request("POST", path, body)

    def publication_blob(self, repository, content):
        return self._publication_write(
            f"/repos/{repository}/git/blobs", {"content": content, "encoding": "base64"}
        )

    def publication_tree(self, repository, entries):
        return self._publication_write(f"/repos/{repository}/git/trees", {"tree": entries})

    def publication_create_commit(self, repository, body):
        return self._publication_write(f"/repos/{repository}/git/commits", body)

    def publication_create_ref(self, repository, branch, sha):
        return self._publication_write(
            f"/repos/{repository}/git/refs", {"ref": "refs/heads/" + branch, "sha": sha}
        )

    def publication_pulls(self, repository, branch):
        head = quote(repository.split("/", 1)[0] + ":" + branch, safe="")
        rows = self._request("GET", f"/repos/{repository}/pulls?state=all&head={head}&per_page=100")
        if not isinstance(rows, list) or len(rows) >= 100:
            raise GitHubError("github_publication_pr_scan_limit")
        return rows

    def publication_pull(self, repository, number):
        return self._request("GET", f"/repos/{repository}/pulls/{number}")

    def publication_create_pull(self, repository, body):
        return self._publication_write(f"/repos/{repository}/pulls", body)

    def publication_checks(self, repository, sha):
        return self._request(
            "GET", f"/repos/{repository}/commits/{sha}/check-runs?filter=latest&per_page=100"
        )

    def publication_pages(self, repository):
        return self._request("GET", f"/repos/{repository}/pages")

    def publication_deployment(self, repository, deployment_id):
        return self._request("GET", f"/repos/{repository}/deployments/{deployment_id}")

    def publication_deployment_statuses(self, repository, deployment_id):
        rows = self._request(
            "GET", f"/repos/{repository}/deployments/{deployment_id}/statuses?per_page=100"
        )
        if not isinstance(rows, list) or len(rows) >= 100:
            raise GitHubError("github_deployment_status_limit")
        return rows

    def create_artifact_file(
        self, repository: RepositoryName, branch: str, digest: str, content: str
    ) -> dict:
        if not self._token:
            raise GitHubError("github_token_required")
        return self._request(
            "PUT",
            f"/repos/{repository}/contents/artifacts/{digest}.json",
            {
                "branch": branch,
                "content": content,
                "message": f"Store immutable stage artifact {digest}",
            },
        )
