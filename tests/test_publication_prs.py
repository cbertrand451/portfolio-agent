import base64
import copy
import json
import subprocess
from types import SimpleNamespace

import pytest
from test_card_reviews import card_runtime as card_runtime
from test_pages import reviewed_source as reviewed_source
from test_publishing import publication_runtime as publication_runtime
from test_source import FakeSourceAPI, tree_document

from portfolio_agent.cli import main
from portfolio_agent.database import validate_database
from portfolio_agent.github import GitHubError, PublicRepository
from portfolio_agent.pages import PageError
from portfolio_agent.publication_git import RemoteGit
from portfolio_agent.publication_models import COMMIT_EMAIL, COMMIT_NAME, commit_sha
from portfolio_agent.publication_prs import PublicationPRs
from portfolio_agent.shared import SharedStateError, SnapshotCommitUncertain
from portfolio_agent.source import git_sha


class WebsiteAPI(FakeSourceAPI):
    def __init__(self, files):
        super().__init__(files)
        self.metadata = PublicRepository(
            id=84,
            full_name="owner/website",
            private=False,
            fork=False,
            archived=False,
            size=1,
            default_branch="main",
        )
        self.actor_id, self.writes, self.pulls = 7, [], []
        self.refs = {"main": self.commit_sha}
        self.commits = {self.commit_sha: {"sha": self.commit_sha, "tree": {"sha": self.root_sha}}}
        self.fail_after, self.fail_pr_before, self.after_pulls = None, False, None

    def repository(self, repository):
        assert repository == "owner/website"
        return self.metadata

    def authenticated_user(self):
        return {"id": self.actor_id}

    def publication_ref(self, repository, branch):
        if branch not in self.refs:
            raise GitHubError("github_not_found")
        return {
            "ref": "refs/heads/" + branch,
            "object": {"sha": self.refs[branch], "type": "commit"},
        }

    def publication_commit(self, repository, sha):
        if sha not in self.commits:
            raise GitHubError("github_not_found")
        return copy.deepcopy(self.commits[sha])

    def _failure(self, stage):
        if self.fail_after == stage:
            self.fail_after = None
            raise GitHubError("github_request_failed")

    def publication_blob(self, repository, content):
        data = base64.b64decode(content)
        sha = git_sha("blob", data)
        self.blobs[sha] = {"sha": sha, "size": len(data), "encoding": "base64", "content": content}
        self.writes.append("blob")
        self._failure("blob")
        return {"sha": sha}

    def publication_tree(self, repository, entries):
        entries = copy.deepcopy(entries)
        for entry in entries:
            if entry["type"] == "blob":
                entry["size"] = self.blobs[entry["sha"]]["size"]
        row = tree_document(entries)
        self.trees[row["sha"]] = row
        self.writes.append("tree")
        self._failure("tree")
        return {"sha": row["sha"]}

    def publication_create_commit(self, repository, body):
        # Independent fixture serialization, checked against the Git executable below.
        author, committer = body["author"], body["committer"]
        from datetime import datetime

        stamp = int(datetime.fromisoformat(author["date"].replace("Z", "+00:00")).timestamp())
        raw = (
            f"tree {body['tree']}\nparent {body['parents'][0]}\n"
            f"author {author['name']} <{author['email']}> {stamp} +0000\n"
            f"committer {committer['name']} <{committer['email']}> {stamp} +0000\n\n"
            f"{body['message']}"
        )
        sha = git_sha("commit", raw.encode())
        self.commits[sha] = {
            **copy.deepcopy(body),
            "sha": sha,
            "tree": {"sha": body["tree"]},
            "parents": [{"sha": p} for p in body["parents"]],
        }
        self.commits[sha]["message"] = body["message"].removesuffix("\n")
        self.writes.append("commit")
        self._failure("commit")
        return copy.deepcopy(self.commits[sha])

    def publication_create_ref(self, repository, branch, sha):
        if branch in self.refs:
            raise GitHubError("github_validation_failed")
        self.refs[branch] = sha
        self.writes.append("ref")
        self._failure("ref")
        return self.publication_ref(repository, branch)

    def publication_pulls(self, repository, branch):
        if self.after_pulls:
            callback, self.after_pulls = self.after_pulls, None
            callback()
        return copy.deepcopy([p for p in self.pulls if p["head"]["ref"] == branch])

    def publication_create_pull(self, repository, body):
        self.writes.append("pr")
        if self.fail_pr_before:
            raise GitHubError("github_request_failed")
        head, base = body["head"], body["base"]
        row = {
            **copy.deepcopy(body),
            "number": len(self.pulls) + 1,
            "state": "open",
            "merged_at": None,
            "html_url": f"https://github.com/{repository}/pull/{len(self.pulls) + 1}",
            "user": {"id": self.actor_id},
            "head": {
                "ref": head,
                "sha": self.refs[head],
                "repo": {"id": self.metadata.id, "full_name": repository},
            },
            "base": {
                "ref": base,
                "sha": self.refs[base],
                "repo": {"id": self.metadata.id, "full_name": repository},
            },
        }
        self.pulls.append(row)
        self._failure("pr")
        return copy.deepcopy(row)

    def publication_pull(self, repository, number):
        return copy.deepcopy(next(p for p in self.pulls if p["number"] == number))


@pytest.fixture
def pr_runtime(publication_runtime, tmp_path):
    publishing, site, card, _, runtime, backend = publication_runtime
    bundle = tmp_path / "publication"
    publishing.prepare(site, bundle, card=card)
    files = {p.relative_to(site).as_posix(): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    files[".github/workflows/site.yml"] = b"Existing website workflow; preserve."
    files["images/old.png"] = b"unchanged existing image"
    api = WebsiteAPI(files)
    config = runtime[0]
    service = PublicationPRs(
        config, publishing.database, publishing.artifacts, api, clock=lambda: 1700000000
    )
    return service, bundle, api, backend


def test_binding_preview_and_delivery_are_durable_scoped_and_idempotent(
    pr_runtime, tmp_path, capsys, monkeypatch
):
    service, bundle, api, backend = pr_runtime
    base_sha = api.refs["main"]
    request = service.bind(bundle, "owner/website", "main")
    assert request.state == "prepared" and not api.writes
    assert service.bind(bundle, "owner/website", "main") == request
    preview = service.open(request.request_sha256)
    assert preview["proposed_pull_request"]["draft"] and not api.writes
    result = service.open(request.request_sha256, apply=True)
    assert result["state"] == "opened" and not result["publication_authorized"]
    assert api.refs["main"] == base_sha and api.refs[request.branch] == request.commit_sha
    remote = RemoteGit(api, "owner/website")
    assert remote.lookup(request.tree_sha, ".github/workflows/site.yml").sha == git_sha(
        "blob", b"Existing website workflow; preserve."
    )
    assert remote.lookup(request.tree_sha, "images/old.png").sha == git_sha(
        "blob", b"unchanged existing image"
    )
    assert remote.lookup(request.tree_sha, "portfolio-generated/owner/project/card/index.html")
    assert len(api.pulls) == 1 and api.pulls[0]["draft"]
    assert "plan_directory" not in api.pulls[0]["body"] and str(bundle) not in api.pulls[0]["body"]
    writes = list(api.writes)
    assert service.open(request.request_sha256, apply=True) == result
    assert api.writes == writes
    with service.database.transaction(readonly=True) as db:
        assert "publication_requests" in validate_database(db)
        assert [r[0] for r in db.execute("SELECT event FROM publication_audit")] == [
            "bound",
            "pr_reserved",
            "opened",
        ]
    if not backend:
        assert len(list(service.config.state_path.parent.glob("*.before-publication-prs-*"))) == 1

        def publisher_api(**kwargs):
            assert kwargs == {"require_token": True, "token_variable": "PORTFOLIO_PUBLISH_TOKEN"}
            return api

        monkeypatch.setattr("portfolio_agent.cli.GitHubClient.from_environment", publisher_api)
        capsys.readouterr()
        base = ["--state", str(service.config.state_path)]
        assert (
            main(
                [
                    *base,
                    "prepare-publication-pr",
                    str(bundle),
                    "--repository",
                    "owner/website",
                    "--base",
                    "main",
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["request_sha256"] == request.request_sha256
        assert main([*base, "open-publication-pr", request.request_sha256]) == 0
        assert json.loads(capsys.readouterr().out)["state"] == "opened"
        monkeypatch.setattr(
            "portfolio_agent.cli.GitHubClient.from_environment",
            lambda **kwargs: pytest.fail("status must not require a publishing token"),
        )
        capsys.readouterr()
        assert (
            main(
                [
                    "--state",
                    str(service.config.state_path),
                    "publication-pr-status",
                    request.request_sha256,
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["pr_number"] == 1


@pytest.mark.parametrize("stage", ["blob", "tree", "commit", "ref", "pr"])
def test_interrupted_remote_writes_recover_without_duplicate_prs(pr_runtime, stage):
    service, bundle, api, _ = pr_runtime
    request = service.bind(bundle, "owner/website", "main")
    api.fail_after = stage
    try:
        service.open(request.request_sha256, apply=True)
    except GitHubError:
        pass
    result = service.open(request.request_sha256, apply=True)
    assert result["state"] == "opened"
    assert len(api.pulls) == 1 and api.writes.count("pr") == 1


def test_uncertain_pr_with_no_match_is_never_posted_twice(pr_runtime):
    service, bundle, api, _ = pr_runtime
    request = service.bind(bundle, "owner/website", "main")
    api.fail_pr_before = True
    with pytest.raises(GitHubError):
        service.open(request.request_sha256, apply=True)
    api.fail_pr_before = False
    result = service.open(request.request_sha256, apply=True)
    assert (
        result["state"] == "pr_reserved" and result["reconciliation"] == "uncertain_no_matching_pr"
    )
    assert not api.pulls and api.writes.count("pr") == 1


def test_reserved_pr_cannot_adopt_edited_or_wrong_author_results(pr_runtime):
    service, bundle, api, _ = pr_runtime
    request = service.bind(bundle, "owner/website", "main")
    api.fail_after = "pr"
    with pytest.raises(GitHubError):
        service.open(request.request_sha256, apply=True)
    api.pulls[0]["user"]["id"] = 99
    with pytest.raises(PageError, match="identity_conflict"):
        service.open(request.request_sha256, apply=True)
    assert api.writes.count("pr") == 1


@pytest.mark.parametrize("change", ["base", "actor", "repository", "branch"])
def test_changed_remote_identity_stops_delivery(pr_runtime, change):
    service, bundle, api, _ = pr_runtime
    request = service.bind(bundle, "owner/website", "main")
    if change == "base":
        api.refs["main"] = "b" * 40
    elif change == "actor":
        api.actor_id = 99
    elif change == "repository":
        api.metadata = api.metadata.model_copy(update={"id": 99})
    else:
        api.refs[request.branch] = "b" * 40
    with pytest.raises(PageError):
        service.open(request.request_sha256, apply=True)
    assert not api.writes and service.get(request.request_sha256).state == "prepared"


def test_remote_namespace_collisions_and_dirty_planned_files_stop_binding(pr_runtime):
    service, bundle, api, _ = pr_runtime
    nested = {
        "portfolio-generated": {
            "owner": {"project": {"card": {"index.html": b"manual remote content"}}}
        }
    }
    api.commits[api.refs["main"]]["tree"]["sha"] = api._build(nested)
    with pytest.raises(PageError, match="destination_mismatch"):
        service.bind(bundle, "owner/website", "main")
    assert not api.writes


def test_shared_uncertain_reservation_never_sends_pr(pr_runtime):
    service, bundle, api, backend = pr_runtime
    if backend is None:
        return
    request = service.bind(bundle, "owner/website", "main")
    api.after_pulls = lambda: setattr(backend, "uncertain", True)
    with pytest.raises(SnapshotCommitUncertain):
        service.open(request.request_sha256, apply=True)
    backend.uncertain = False
    assert service.get(request.request_sha256).state == "pr_reserved"
    result = service.open(request.request_sha256, apply=True)
    assert result["state"] == "pr_reserved" and not api.pulls and "pr" not in api.writes


def test_corrupt_publication_audit_is_rejected(pr_runtime):
    service, bundle, _, _ = pr_runtime
    service.bind(bundle, "owner/website", "main")
    with pytest.raises(SharedStateError):
        with service.database.transaction() as db:
            db.execute("DELETE FROM publication_audit")
            validate_database(db)


def test_commit_identity_matches_git_hash_object(tmp_path):
    request = SimpleNamespace(
        tree_sha="4b825dc642cb6eb9a060e54bf8d69288fbee4904",
        base_sha="a" * 40,
        bound_at=1700000000,
        request_sha256="b" * 64,
    )
    raw = (
        f"tree {request.tree_sha}\nparent {'a' * 40}\n"
        f"author {COMMIT_NAME} <{COMMIT_EMAIL}> 1700000000 +0000\n"
        f"committer {COMMIT_NAME} <{COMMIT_EMAIL}> 1700000000 +0000\n\n"
        f"Prepare portfolio review {'b' * 64}\n"
    ).encode()
    result = subprocess.run(
        ["git", "hash-object", "-t", "commit", "--stdin"],
        input=raw,
        capture_output=True,
        check=True,
        cwd=tmp_path,
    )
    assert commit_sha(request) == result.stdout.decode().strip()


def test_tree_overlay_deletes_only_requested_paths_and_preserves_other_modes():
    from portfolio_agent.publishing import PlannedChange

    api = WebsiteAPI(
        {
            "folder/old.txt": b"old",
            "folder/manual.txt": b"manual",
            "linked": (b"../outside", "120000"),
            "run.sh": (b"echo original", "100755"),
        }
    )
    remote = RemoteGit(api, "owner/website")
    result = remote.overlay(
        api.root_sha, [PlannedChange(path="folder/old.txt", action="delete")], {}
    )
    for sha, entries in remote.new_trees.items():
        row = tree_document([entry.model_dump(exclude_none=True) for entry in entries])
        assert row["sha"] == sha
        api.trees[sha] = row
    inspected = RemoteGit(api, "owner/website")
    assert inspected.lookup(result, "folder/old.txt") is None
    assert inspected.lookup(result, "folder/manual.txt").sha == git_sha("blob", b"manual")
    assert inspected.lookup(result, "linked").mode == "120000"
    assert inspected.lookup(result, "run.sh").mode == "100755"
    assert not api.writes


def test_remote_git_refuses_path_aliases_corrupt_blobs_and_exhausted_budgets():
    from portfolio_agent.publishing import Precondition, digest_bytes

    api = WebsiteAPI({"Folder/file.txt": b"original"})
    remote = RemoteGit(api, "owner/website")
    with pytest.raises(PageError, match="path_collision"):
        remote.lookup(api.root_sha, "folder/file.txt")
    sha = git_sha("blob", b"original")
    api.blobs[sha]["content"] = "!"
    plan = SimpleNamespace(
        preconditions=(Precondition(path="Folder/file.txt", sha256=digest_bytes(b"original")),)
    )
    with pytest.raises(PageError, match="blob_invalid"):
        remote.verify_preconditions(plan, api.root_sha)
    remote.requests = 512
    with pytest.raises(PageError, match="budget_exceeded"):
        remote.ref("main")
    assert not api.writes
