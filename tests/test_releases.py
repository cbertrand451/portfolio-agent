import base64
import copy
import json
from datetime import UTC, datetime

import pytest
from test_card_reviews import card_runtime as card_runtime
from test_pages import reviewed_source as reviewed_source
from test_publication_prs import pr_runtime as pr_runtime
from test_publishing import publication_runtime as publication_runtime

from portfolio_agent.cli import main
from portfolio_agent.database import validate_database
from portfolio_agent.live_site import LiveSite
from portfolio_agent.pages import PageError
from portfolio_agent.release_models import pages_url
from portfolio_agent.releases import Releases
from portfolio_agent.shared import SharedStateError, SnapshotCommitUncertain
from portfolio_agent.source import git_sha


class SiteResponse:
    def __init__(self, url, body, content_type):
        self.url, self.body, self.status = url, body, 200
        self.headers = {"Content-Type": content_type, "Content-Encoding": "identity"}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def geturl(self):
        return self.url

    def read(self, maximum):
        return self.body[:maximum]


class SiteHTTP:
    def __init__(self):
        self.files, self.requests, self.redirect, self.bad_mime = {}, [], False, False
        self.after_open = None

    def open(self, request, timeout):
        assert "Authorization" not in request.headers and "Cookie" not in request.headers
        assert 0 < timeout <= 15
        self.requests.append(request.full_url)
        if self.after_open:
            callback, self.after_open = self.after_open, None
            callback()
        path = request.full_url.split("/website/", 1)[-1]
        kind = {
            "html": "text/html",
            "css": "text/css",
            "svg": "image/svg+xml",
            "png": "image/png",
            "jpg": "image/jpeg",
        }.get(path.rsplit(".", 1)[-1], "text/plain")
        response = SiteResponse(
            request.full_url, self.files[path], "text/plain" if self.bad_mime else kind
        )
        if self.redirect:
            response.url = "https://unrelated.example/"
        return response


@pytest.fixture
def release_runtime(pr_runtime):
    publisher, bundle, api, backend = pr_runtime
    request = publisher.bind(bundle, "owner/website", "main")
    publisher.open(request.request_sha256, apply=True)
    api.pulls[0].update(merged=False, merge_commit_sha=None, merged_by=None)
    api.ci_rows = [
        {
            "id": 12,
            "name": "site-ci",
            "head_sha": request.commit_sha,
            "status": "completed",
            "conclusion": "success",
            "app": {"id": 15368},
        }
    ]
    api.publication_checks = lambda repo, sha: {
        "total_count": len(api.ci_rows),
        "check_runs": copy.deepcopy(api.ci_rows),
    }
    api.site_url = "https://owner.github.io/website/"
    api.publication_pages = lambda repo: {"html_url": api.site_url}
    api.deployments, api.statuses = {}, {}
    api.publication_deployment = lambda repo, key: copy.deepcopy(api.deployments[key])
    api.publication_deployment_statuses = lambda repo, key: copy.deepcopy(api.statuses.get(key, []))
    now = [1700000100]
    http = SiteHTTP()
    service = Releases(
        publisher.config,
        publisher.database,
        publisher.artifacts,
        api,
        clock=lambda: now[0],
        live_site=LiveSite(http),
    )
    return service, request, api, now, http, backend


def authorize(runtime):
    service, request, _, _, _, _ = runtime
    preview = service.authorize(
        request.request_sha256, request.commit_sha, "https://owner.github.io/website/", ["site-ci"]
    )
    return service.authorize(
        request.request_sha256,
        request.commit_sha,
        "https://owner.github.io/website/",
        ["site-ci"],
        apply=True,
        authorization_sha256=preview["authorization_sha256"],
    )


def human_merge(runtime, *, wrong_tree=False):
    _, request, api, now, http, _ = runtime
    now[0] += 100
    sha = git_sha("commit", b"Human merge fixture")
    api.commits[sha] = {
        "sha": sha,
        "tree": {"sha": request.base_tree if wrong_tree else request.tree_sha},
        "parents": [{"sha": request.base_sha}, {"sha": request.commit_sha}],
    }
    api.refs[request.base_branch] = sha
    api.refs.pop(request.branch, None)  # GitHub may delete the review branch after merging.
    api.pulls[0].update(
        state="closed",
        draft=False,
        merged=True,
        merge_commit_sha=sha,
        merged_by={"id": 7},
        merged_at=datetime.fromtimestamp(now[0], UTC).isoformat(),
    )
    api.pulls[0]["base"]["sha"] = sha
    api.deployments[55] = {"id": 55, "sha": sha, "environment": "github-pages"}
    api.statuses[55] = [
        {
            "id": 100,
            "state": "success",
            "environment_url": api.site_url,
            "deployment_url": "https://api.github.com/repos/owner/website/deployments/55",
        }
    ]

    def walk(tree, prefix=""):
        for entry in api.trees[tree]["tree"]:
            path = prefix + entry["path"]
            if entry["type"] == "tree":
                walk(entry["sha"], path + "/")
            else:
                http.files[path] = base64.b64decode(api.blobs[entry["sha"]]["content"])

    walk(request.tree_sha)
    return sha


def test_exact_authorization_merge_and_deployment_evidence(
    release_runtime, tmp_path, monkeypatch, capsys
):
    service, request, api, _, http, backend = release_runtime
    before_writes = list(api.writes)
    preview = service.authorize(
        request.request_sha256, request.commit_sha, api.site_url, ["site-ci"]
    )
    assert preview["apply_required"] and not preview["publication_authorized"]
    with pytest.raises(PageError, match="not_found"):
        service.get(preview["authorization_sha256"])
    with pytest.raises(PageError, match="digest_mismatch"):
        service.authorize(
            request.request_sha256,
            request.commit_sha,
            api.site_url,
            ["site-ci"],
            apply=True,
            authorization_sha256="0" * 64,
        )
    record = authorize(release_runtime)
    key = record["authorization_sha256"]
    assert record["publication_authorized"] and not record["publication_verified"]
    with pytest.raises(PageError, match="digest_mismatch"):
        service.authorize(
            request.request_sha256,
            request.commit_sha,
            api.site_url,
            ["site-ci"],
            apply=True,
            authorization_sha256="0" * 64,
        )
    assert service.observe_merge(key)["observation_status"] == "awaiting_manual_merge"
    sha = human_merge(release_runtime)
    assert service.observe_merge(key)["state"] == "merged"
    verified = service.verify(key, 55)
    assert verified["currently_verified"] and verified["state"] == "verified"
    assert verified["verification"]["commit_sha"] == sha
    assert verified["verification"]["scope"] == "github_pages_static_output_v1"
    assert len(http.requests) == len(verified["verification"]["files"])
    assert api.writes == before_writes  # No finalization method writes to GitHub.
    assert service.verify(key, 55)["currently_verified"]
    with service.database.transaction(readonly=True) as db:
        assert "publication_releases" in validate_database(db)
        assert [r[0] for r in db.execute("SELECT event FROM release_audit")] == [
            "authorized",
            "merged",
            "verified",
        ]
    if not backend:
        assert (
            len(list(service.config.state_path.parent.glob("*.before-publication-releases-*"))) == 1
        )
        monkeypatch.setattr(
            "portfolio_agent.cli.GitHubClient.from_environment",
            lambda **kwargs: pytest.fail("status must be offline"),
        )
        capsys.readouterr()
        assert (
            main(["--state", str(service.config.state_path), "publication-release-status", key])
            == 0
        )
        status = json.loads(capsys.readouterr().out)
        assert status["targets"][0]["repository"] == "owner/project"


@pytest.mark.parametrize("change", ["head", "ci", "duplicate_ci", "site", "actor"])
def test_changed_inputs_cannot_be_authorized(release_runtime, change):
    service, request, api, _, _, _ = release_runtime
    if change == "head":
        api.pulls[0]["head"]["sha"] = "b" * 40
    elif change == "ci":
        api.ci_rows[0]["conclusion"] = "failure"
    elif change == "duplicate_ci":
        api.ci_rows.append(copy.deepcopy(api.ci_rows[0]))
    elif change == "site":
        api.site_url = "https://owner.github.io/other/"
    elif change == "actor":
        api.actor_id = 99
    before = list(api.writes)
    with pytest.raises(PageError):
        service.authorize(
            request.request_sha256,
            request.commit_sha,
            "https://owner.github.io/website/",
            ["site-ci"],
        )
    assert api.writes == before


def test_revocation_works_even_when_ci_fails_and_is_permanent(release_runtime):
    service, request, api, _, _, _ = release_runtime
    record = authorize(release_runtime)
    key = record["authorization_sha256"]
    assert service.revoke(key)["apply_required"]
    api.ci_rows[0]["conclusion"] = "failure"
    revoked = service.revoke(key, apply=True)
    assert revoked["state"] == "revoked" and not revoked["publication_authorized"]
    with pytest.raises(PageError, match="revoked"):
        service.observe_merge(key)
    api.ci_rows[0]["conclusion"] = "success"
    repeated = service.authorize(
        request.request_sha256,
        request.commit_sha,
        api.site_url,
        ["site-ci"],
        apply=True,
        authorization_sha256=key,
    )
    assert repeated["state"] == "revoked"


def test_merge_must_match_authorized_tree_and_parents(release_runtime):
    service, _, _, _, _, _ = release_runtime
    record = authorize(release_runtime)
    human_merge(release_runtime, wrong_tree=True)
    with pytest.raises(PageError, match="tree_or_base_changed"):
        service.observe_merge(record["authorization_sha256"])
    assert service.get(record["authorization_sha256"]).state == "authorized"


def test_failed_deployments_and_changed_bytes_preserve_approved_artifacts(release_runtime):
    service, _, api, _, http, _ = release_runtime
    record = authorize(release_runtime)
    key = record["authorization_sha256"]
    human_merge(release_runtime)
    api.statuses[55][0]["state"] = "failure"
    assert not service.verify(key, 55)["currently_verified"]
    assert service.get(key).state == "merged" and not http.requests
    api.statuses[55][0]["state"] = "success"
    path = "portfolio-generated/owner/project/card/index.html"
    original = http.files[path]
    http.files[path] = b"Stale CDN copy"
    result = service.verify(key, 55)
    assert not result["currently_verified"] and result["reason"] == "publication_site_file_mismatch"
    assert service.get(key).state == "merged"
    http.files[path] = original
    assert service.verify(key, 55)["currently_verified"]


def test_ci_producer_and_deployment_identity_remain_fenced(release_runtime):
    service, _, api, _, _, _ = release_runtime
    record = authorize(release_runtime)
    key = record["authorization_sha256"]
    api.ci_rows[0]["app"]["id"] = 999
    with pytest.raises(PageError, match="producer_changed"):
        service.observe_merge(key)
    api.ci_rows[0]["app"]["id"] = 15368
    human_merge(release_runtime)
    api.deployments[55]["sha"] = "b" * 40
    with pytest.raises(PageError, match="deployment_identity_mismatch"):
        service.verify(key, 55)
    assert service.get(key).state == "merged"


def test_newer_failed_status_and_concurrent_base_changes_do_not_verify(release_runtime):
    service, request, api, _, http, _ = release_runtime
    key = authorize(release_runtime)["authorization_sha256"]
    human_merge(release_runtime)
    api.statuses[55].append({**api.statuses[55][0], "id": 101, "state": "failure"})
    assert not service.verify(key, 55)["currently_verified"]
    assert not http.requests
    api.statuses[55].pop()
    http.after_open = lambda: api.refs.update({request.base_branch: "b" * 40})
    with pytest.raises(PageError, match="changed_during_verification"):
        service.verify(key, 55)
    assert service.get(key).state == "merged"


@pytest.mark.parametrize("state", ["draft", "deferred"])
def test_verified_registry_update_is_atomic_and_preserves_deferred_projects(release_runtime, state):
    from portfolio_agent.config import DiscoveryConfig
    from portfolio_agent.discovery import Registry
    from portfolio_agent.github import PublicRepository
    from portfolio_agent.projects import ProjectCommands

    service, _, _, _, _, _ = release_runtime
    config = service.config.model_copy(
        update={
            "discovery": DiscoveryConfig(
                account="owner", source_repository="owner/agent", issue_repository="owner/approvals"
            )
        }
    )
    registry = Registry(config.state_path, database=service.database)
    registry.observe(
        "owner",
        [
            PublicRepository(
                id=42,
                full_name="owner/project",
                private=False,
                fork=False,
                archived=False,
                size=1,
                default_branch="main",
            )
        ],
    )
    ProjectCommands(config, database=service.database)
    with service.database.transaction() as db:
        db.execute("INSERT INTO projects VALUES (42,?,NULL)", (state,))
    key = authorize(release_runtime)["authorization_sha256"]
    human_merge(release_runtime)
    assert service.verify(key, 55)["currently_verified"]
    with service.database.transaction(readonly=True) as db:
        assert db.execute("SELECT state FROM projects WHERE repository_id=42").fetchone()[0] == (
            "published" if state == "draft" else "deferred"
        )
        assert "publication_releases" in validate_database(db)


def test_corrupt_release_audit_and_shared_uncertainty_fail_closed(release_runtime):
    service, _, _, _, _, backend = release_runtime
    record = authorize(release_runtime)
    with pytest.raises(SharedStateError):
        with service.database.transaction() as db:
            db.execute("DELETE FROM release_audit")
            validate_database(db)
    if backend:
        backend.uncertain = True
        with pytest.raises(SnapshotCommitUncertain):
            service.revoke(record["authorization_sha256"], apply=True)
        backend.uncertain = False
        assert service.get(record["authorization_sha256"]).state == "revoked"


@pytest.mark.parametrize(
    "url",
    [
        "http://owner.github.io/",
        "https://localhost/",
        "https://127.0.0.1/",
        "https://owner.github.io:443/",
        "https://owner.github.io/../private",
        "https://owner.github.io/?token=x",
        "https://owner.github.io.evil.test/",
    ],
)
def test_pages_urls_cannot_escape_the_public_scope(url):
    with pytest.raises(ValueError):
        pages_url(url)


def test_live_byte_navigation_redirect_and_content_type_checks():
    http = SiteHTTP()
    prefix = "portfolio-generated/owner/project/card/"
    html = b'<main id="main"><a href="#main">Main</a><img src="assets/image.png"></main>'
    payloads = {prefix + "index.html": html, prefix + "assets/image.png": b"fixture"}
    http.files = dict(payloads)
    site = LiveSite(http)
    assert len(site.verify("https://owner.github.io/website/", payloads)) == 2
    http.redirect = True
    with pytest.raises(PageError, match="response_invalid"):
        site.verify("https://owner.github.io/website/", payloads)
    http.redirect, http.bad_mime = False, True
    with pytest.raises(PageError, match="content_type_invalid"):
        site.verify("https://owner.github.io/website/", payloads)
    http.bad_mime = False
    payloads[prefix + "index.html"] = b'<a href="missing.html">Missing</a>'
    http.files = dict(payloads)
    with pytest.raises(PageError, match="navigation_mismatch"):
        site.verify("https://owner.github.io/website/", payloads)
