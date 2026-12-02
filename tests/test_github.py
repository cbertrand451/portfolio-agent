import io
import json
from urllib.error import HTTPError, URLError

import pytest
from pydantic import ValidationError

from portfolio_agent.github import GitHubClient, GitHubError, NoRedirects


class Opener:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.requests = []

    def open(self, request, timeout):
        self.requests.append((request, timeout))
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, io.BytesIO):
            return reply
        return io.BytesIO(json.dumps(reply).encode())


def client(*replies):
    api = GitHubClient("secret-token")
    api._opener = Opener(replies)
    return api


def repo(repo_id=1):
    return {
        "id": repo_id,
        "full_name": f"owner/repo{repo_id}",
        "private": False,
        "fork": False,
        "archived": False,
        "size": 0,
        "default_branch": "main",
    }


@pytest.mark.parametrize("account_type,prefix", [("user", "users"), ("organization", "orgs")])
def test_repository_pagination_and_empty_metadata(account_type, prefix):
    api = client([repo(i) for i in range(1, 101)], [repo(101)])
    records = api.repositories("owner", account_type)
    assert len(records) == 101
    assert records[0].size == 0
    urls = [request.full_url for request, _ in api._opener.requests]
    repository_type = "public" if account_type == "organization" else "owner"
    assert urls == [
        f"https://api.github.com/{prefix}/owner/repos?type={repository_type}"
        "&sort=full_name&per_page=100&page=1",
        f"https://api.github.com/{prefix}/owner/repos?type={repository_type}"
        "&sort=full_name&per_page=100&page=2",
    ]
    assert all(timeout == 30 for _, timeout in api._opener.requests)


def test_publication_endpoints_escape_refs_and_create_only_draft_review_objects():
    api = client({"object": {"sha": "a" * 40}}, {"sha": "b" * 40}, {"sha": "c" * 40}, [])
    api.publication_ref("owner/site", "release/one")
    api.publication_create_ref("owner/site", "codex/portfolio-one", "a" * 40)
    api.publication_create_pull(
        "owner/site", {"head": "codex/portfolio-one", "base": "main", "draft": True}
    )
    api.publication_pulls("owner/site", "codex/portfolio-one")
    requests = [request for request, _ in api._opener.requests]
    assert requests[0].full_url.endswith("/git/ref/heads/release/one")
    assert requests[1].method == "POST" and requests[1].full_url.endswith("/git/refs")
    assert json.loads(requests[1].data) == {
        "ref": "refs/heads/codex/portfolio-one",
        "sha": "a" * 40,
    }
    assert json.loads(requests[2].data)["draft"] is True
    assert requests[3].full_url.endswith(
        "/pulls?state=all&head=owner%3Acodex%2Fportfolio-one&per_page=100"
    )
    assert all(request.method != "PATCH" for request in requests)


@pytest.mark.parametrize(
    "method,args",
    [
        ("publication_blob", ("owner/site", "YQ==")),
        ("publication_tree", ("owner/site", [])),
        ("publication_create_commit", ("owner/site", {})),
        ("publication_create_ref", ("owner/site", "codex/one", "a" * 40)),
        ("publication_create_pull", ("owner/site", {"draft": True})),
    ],
)
def test_publication_writes_require_an_explicit_token(method, args):
    api = client()
    api._token = None
    with pytest.raises(GitHubError, match="github_token_required"):
        getattr(api, method)(*args)
    assert not api._opener.requests


def test_release_verification_endpoints_are_read_only():
    api = client({}, {}, {}, [])
    api.publication_checks("owner/site", "a" * 40)
    api.publication_pages("owner/site")
    api.publication_deployment("owner/site", 55)
    api.publication_deployment_statuses("owner/site", 55)
    requests = [r for r, _ in api._opener.requests]
    assert all(r.method == "GET" for r in requests)
    assert requests[0].full_url.endswith(
        f"/commits/{'a' * 40}/check-runs?filter=latest&per_page=100"
    )
    assert requests[-1].full_url.endswith("/deployments/55/statuses?per_page=100")


def test_issue_pagination_uses_all_states_and_post_has_fixed_destination():
    rows = [{"number": i, "body": "example"} for i in range(1, 101)]
    api = client(rows, [], {"number": 101, "body": "body"})
    assert len(api.issues("owner/approvals")) == 100
    assert "state=all" in api._opener.requests[0][0].full_url
    issue = api.create_issue("owner/approvals", "title", "body")
    request, _ = api._opener.requests[-1]
    assert request.method == "POST"
    assert request.full_url == "https://api.github.com/repos/owner/approvals/issues"
    assert json.loads(request.data) == {"title": "title", "body": "body"}
    assert request.get_header("Authorization") == "Bearer secret-token"
    assert issue.number == 101


@pytest.mark.parametrize(
    "reply,code",
    [
        (HTTPError("ignored", 429, "secret", {}, None), "github_rate_limited"),
        (HTTPError("ignored", 403, "secret", {}, None), "github_forbidden"),
        (
            HTTPError("ignored", 403, "secret", {"X-RateLimit-Remaining": "0"}, None),
            "github_rate_limited",
        ),
        (HTTPError("ignored", 401, "secret", {}, None), "github_authentication_failed"),
        (HTTPError("ignored", 404, "secret", {}, None), "github_not_found"),
        (HTTPError("ignored", 409, "secret", {}, None), "github_conflict"),
        (HTTPError("ignored", 422, "secret", {}, None), "github_validation_failed"),
        (URLError("secret"), "github_request_failed"),
        (TimeoutError("secret"), "github_request_failed"),
    ],
)
def test_transport_errors_are_safe_and_never_retried(reply, code):
    api = client(reply)
    with pytest.raises(GitHubError) as error:
        api._request("POST", "/repos/owner/project/issues", {})
    assert str(error.value) == code
    assert len(api._opener.requests) == 1


def test_invalid_json_large_payload_and_invalid_pages_fail_closed(monkeypatch):
    api = client()
    monkeypatch.setattr(api._opener, "open", lambda *args, **kwargs: io.BytesIO(b"not JSON"))
    with pytest.raises(GitHubError, match="github_request_failed"):
        api.issues("owner/project")
    monkeypatch.setattr(api._opener, "open", lambda *args, **kwargs: io.BytesIO(b"x" * 4_000_001))
    with pytest.raises(GitHubError, match="github_response_too_large"):
        api.issues("owner/project")
    with pytest.raises(GitHubError, match="github_invalid_response"):
        client({"message": "not a list"}).issues("owner/project")
    with pytest.raises(GitHubError, match="github_invalid_response"):
        client(["not an object"]).issues("owner/project")
    with pytest.raises(ValidationError):
        client([{"id": 1}]).repositories("owner", "user")


def test_page_limit_is_bounded(monkeypatch):
    api = client()
    calls = []

    def reply(method, path):
        calls.append(path)
        return [{}] * 100

    monkeypatch.setattr(api, "_request", reply)
    with pytest.raises(GitHubError, match="github_page_limit"):
        list(api._pages("/example"))
    assert len(calls) == 1000


@pytest.mark.parametrize(
    "overrides",
    [
        {"private": True},
        {"archived": True},
        {"has_issues": False},
    ],
)
def test_destination_must_be_public_unarchived_and_issue_enabled(overrides):
    api = client({**repo(), "has_issues": True, **overrides})
    with pytest.raises(GitHubError, match="github_destination_unavailable"):
        api.check_destination("owner/approvals")


def test_destination_preflight_and_missing_token(monkeypatch):
    client({**repo(), "has_issues": True}).check_destination("owner/approvals")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(GitHubError, match="github_token_required"):
        GitHubClient.from_environment(require_token=True)
    with pytest.raises(GitHubError, match="github_token_required"):
        GitHubClient().create_issue("owner/project", "title", "body")
    assert NoRedirects().redirect_request(None, None, 302, "", {}, "https://elsewhere") is None


def comment_record(comment_id=12):
    return {
        "id": comment_id,
        "body": "/portfolio ready",
        "user": {"id": 42, "login": "owner", "type": "User"},
        "issue_url": "https://api.github.com/repos/owner/approvals/issues/7",
        "created_at": "2026-11-20T12:00:00Z",
        "updated_at": "2026-11-20T12:00:00Z",
    }


def test_command_issue_comment_and_identity_endpoints():
    record = comment_record()
    api = client(
        {"number": 7, "state": "open", "locked": False},
        record,
        [record],
        record["user"],
        repo(),
        record,
    )
    assert api.issue("owner/approvals", 7).state == "open"
    assert api.comment("owner/approvals", 12).user.login == "owner"
    assert len(api.comments("owner/approvals", 7)) == 1
    assert api.authenticated_user().id == 42
    assert api.repository("owner/repo1").id == 1
    assert api.create_comment("owner/approvals", 7, "response").id == 12
    requests = [item[0] for item in api._opener.requests]
    assert [request.full_url for request in requests] == [
        "https://api.github.com/repos/owner/approvals/issues/7",
        "https://api.github.com/repos/owner/approvals/issues/comments/12",
        "https://api.github.com/repos/owner/approvals/issues/7/comments?per_page=100&page=1",
        "https://api.github.com/user",
        "https://api.github.com/repos/owner/repo1",
        "https://api.github.com/repos/owner/approvals/issues/7/comments",
    ]
    assert requests[-1].method == "POST"
    assert json.loads(requests[-1].data) == {"body": "response"}
    assert all(request.get_header("Authorization") == "Bearer secret-token" for request in requests)


def test_comment_pagination_and_missing_token():
    api = client([comment_record(i) for i in range(1, 101)], [comment_record(101)])
    assert len(api.comments("owner/approvals", 7)) == 101
    with pytest.raises(GitHubError, match="github_token_required"):
        GitHubClient().authenticated_user()
    with pytest.raises(GitHubError, match="github_token_required"):
        GitHubClient().create_comment("owner/approvals", 7, "response")


@pytest.mark.parametrize(
    "changes",
    [
        {"user": {"login": "owner", "type": "User"}},
        {"created_at": "not a date"},
        {"issue_url": "x" * 501},
        {"id": "12"},
    ],
)
def test_comment_metadata_is_validated(changes):
    with pytest.raises(ValidationError):
        client({**comment_record(), **changes}).comment("owner/approvals", 12)


def test_shared_state_endpoints_use_explicit_branch_and_file_sha():
    api = client(
        {"name": "portfolio-agent-state"},
        {"type": "file"},
        {"content": {"sha": "a" * 40}},
        {"content": {"sha": "b" * 40}},
    )
    api.branch("owner/state", "portfolio-agent-state")
    api.state_file("owner/state", "portfolio-agent-state")
    api.update_state_file("owner/state", "portfolio-agent-state", "encoded", "initial", None)
    api.update_state_file("owner/state", "portfolio-agent-state", "encoded", "update", "a" * 40)
    requests = [row[0] for row in api._opener.requests]
    assert (
        requests[0].full_url
        == "https://api.github.com/repos/owner/state/branches/portfolio-agent-state"
    )
    assert requests[1].full_url == (
        "https://api.github.com/repos/owner/state/contents/state/snapshot.json?ref=portfolio-agent-state"
    )
    assert requests[2].method == requests[3].method == "PUT"
    assert "sha" not in json.loads(requests[2].data)
    assert json.loads(requests[3].data) == {
        "branch": "portfolio-agent-state",
        "content": "encoded",
        "message": "update",
        "sha": "a" * 40,
    }
    with pytest.raises(GitHubError, match="github_token_required"):
        GitHubClient().update_state_file("owner/state", "portfolio-agent-state", "x", "x", None)


class NoContent(io.BytesIO):
    status = 204


def test_workflow_dispatch_accepts_legacy_no_content_and_verified_run_response():
    api = client(
        NoContent(b""),
        {
            "workflow_run_id": 91,
            "run_url": "https://api.github.com/repos/owner/agent/actions/runs/91",
            "html_url": "https://github.com/owner/agent/actions/runs/91",
        },
    )
    api.dispatch_workflow("owner/agent", "portfolio-worker.yml", "develop", 7)
    api.dispatch_workflow("owner/agent", "portfolio-worker.yml", "develop", 7)
    assert len(api._opener.requests) == 2
    request = api._opener.requests[0][0]
    assert (
        request.full_url
        == "https://api.github.com/repos/owner/agent/actions/workflows/portfolio-worker.yml/dispatches"
    )
    assert json.loads(request.data) == {"ref": "develop", "inputs": {"generation": "7"}}
    assert request.method == "POST"
    with pytest.raises(GitHubError, match="github_token_required"):
        GitHubClient().dispatch_workflow("owner/agent", "portfolio-worker.yml", "develop", 7)


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {},
        {"workflow_run_id": True},
        {"workflow_run_id": 91, "run_url": "https://evil.example", "html_url": "secret"},
    ],
)
def test_invalid_dispatch_response_is_not_treated_as_confirmed(reply):
    with pytest.raises(GitHubError, match="github_invalid_response"):
        client(reply).dispatch_workflow("owner/agent", "portfolio-worker.yml", "develop", 7)


def test_separate_state_and_dispatch_credentials_keep_legacy_fallback(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "legacy-test-token")
    monkeypatch.setenv("PORTFOLIO_STATE_TOKEN", "state-test-token")
    monkeypatch.setenv("PORTFOLIO_DISPATCH_TOKEN", "dispatch-test-token")
    for variable, expected in [
        ("GITHUB_TOKEN", "legacy-test-token"),
        ("PORTFOLIO_STATE_TOKEN", "state-test-token"),
        ("PORTFOLIO_DISPATCH_TOKEN", "dispatch-test-token"),
    ]:
        api = GitHubClient.from_environment(require_token=True, token_variable=variable)
        api._opener = Opener([{}])
        api._request("GET", "/example")
        assert api._opener.requests[0][0].get_header("Authorization") == f"Bearer {expected}"
    monkeypatch.delenv("PORTFOLIO_STATE_TOKEN")
    api = GitHubClient.from_environment(require_token=True, token_variable="PORTFOLIO_STATE_TOKEN")
    api._opener = Opener([{}])
    api._request("GET", "/example")
    assert api._opener.requests[0][0].get_header("Authorization") == "Bearer legacy-test-token"
