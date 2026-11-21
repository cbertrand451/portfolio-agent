import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from portfolio_agent.cli import main
from portfolio_agent.commands import CommandError
from portfolio_agent.config import AgentConfig, DiscoveryConfig, IssueCommandsConfig
from portfolio_agent.demo import initialize_demo
from portfolio_agent.discovery import Discovery, Registry
from portfolio_agent.github import (
    CommandIssue,
    CommentAuthor,
    GitHubClient,
    GitHubError,
    IssueComment,
    PublicRepository,
)
from portfolio_agent.ingress import CommentIngress, CommentRef
from portfolio_agent.projects import CommentContext, ProjectCommands


def comment(comment_id=101, body="/portfolio ready", **overrides):
    return IssueComment.model_validate(
        {
            "id": comment_id,
            "body": body,
            "user": {"id": 42, "login": "demo-owner", "type": "User"},
            "issue_url": "https://api.github.com/repos/demo/approvals/issues/1",
            "created_at": "2026-11-20T12:00:00Z",
            "updated_at": "2026-11-20T12:00:00Z",
            **overrides,
        }
    )


class FakeAPI:
    def __init__(self, source):
        self.source = source
        self.incoming = comment()
        self.target_issue = CommandIssue(number=1, state="open", locked=False)
        self.sender = CommentAuthor(id=42, login="demo-owner", type="User")
        self.remote_comments = []
        self.posts = []
        self.fail_post = False
        self.fail_after_post = False
        self.fail_list = False
        self.fail_identity = False
        self.after_list = None
        self.on_post = None
        self.calls = []

    def check_destination(self, repository):
        assert repository == "demo/approvals"
        self.calls.append("destination")

    def issue(self, repository, number):
        self.calls.append("issue")
        return self.target_issue

    def comment(self, repository, comment_id):
        self.calls.append("comment")
        return self.incoming

    def repository(self, repository):
        self.calls.append("source")
        return self.source

    def authenticated_user(self):
        self.calls.append("identity")
        if self.fail_identity:
            raise GitHubError("github_authentication_failed")
        return self.sender

    def comments(self, repository, number):
        self.calls.append("list")
        if self.fail_list:
            raise GitHubError("github_request_failed")
        result = list(self.remote_comments)
        if self.after_list:
            self.after_list()
        return result

    def create_comment(self, repository, number, body):
        self.calls.append("post")
        self.posts.append(body)
        if self.on_post:
            self.on_post()
        if self.fail_post:
            raise GitHubError("github_request_failed")
        response = comment(1000 + len(self.posts), body, user=self.sender.model_dump())
        self.remote_comments.append(response)
        if self.fail_after_post:
            raise GitHubError("github_request_failed")
        return response


@pytest.fixture
def setup(tmp_path):
    config = AgentConfig(
        state_path=tmp_path / "ingress.sqlite3",
        discovery=DiscoveryConfig(
            account="demo", source_repository="demo/agent", issue_repository="demo/approvals"
        ),
        issue_commands=IssueCommandsConfig(authorized_users=("demo-owner",)),
    )
    initialize_demo(config)
    service = ProjectCommands(config)
    source = PublicRepository.model_validate(service.registry.records()[0])
    api = FakeAPI(source)
    return CommentIngress(config, api), service, api


def dump(service):
    with closing(sqlite3.connect(service.config.state_path)) as db:
        return list(db.iterdump())


def ref():
    return CommentRef(issue_number=1, comment_id=101)


def test_preview_is_read_only_and_authorship_is_from_github(setup):
    ingress, service, api = setup
    before = dump(service)
    result = ingress.preview(ref())
    assert result["status"] == "preview"
    assert result["actor"] == "demo-owner"
    assert result["command"] == "ready"
    assert dump(service) == before
    assert api.posts == []
    assert "identity" not in api.calls
    assert ingress.deliveries() == ingress.deliveries(audit=True) == []


def test_apply_enqueues_and_delivers_once_across_restarts(setup):
    ingress, service, api = setup

    def assert_durable_before_post():
        rows = ingress.deliveries()
        assert rows[0]["delivery_status"] == "uncertain"
        assert len(service.scheduler.snapshot().tasks) == 1
        assert service.projects()[0]["state"] == "ready"

    api.on_post = assert_durable_before_post
    result = ingress.apply(ref())
    assert result["decision"]["status"] == "accepted"
    assert result["delivery"] == {"status": "delivered", "response_id": 1001}
    again = CommentIngress(ingress.config, api).apply(ref())
    assert again["decision"]["replayed"] is True
    assert again["decision"]["task_id"] == result["decision"]["task_id"]
    assert len(api.posts) == len(service.scheduler.snapshot().tasks) == 1
    assert "No publication has been authorized" in api.posts[0]
    assert "<!-- portfolio-agent:comment:101 -->" in api.posts[0]
    assert [row["event"] for row in ingress.deliveries(audit=True)] == [
        "decision_recorded",
        "response_reserved",
        "response_delivered",
    ]


@pytest.mark.parametrize(
    "change,error",
    [
        ({"user": {"id": 99, "login": "stranger", "type": "User"}}, "unauthorized_actor"),
        ({"id": 102}, "comment_issue_mismatch"),
        (
            {"issue_url": "https://api.github.com/repos/demo/other/issues/1"},
            "comment_issue_mismatch",
        ),
        (
            {"issue_url": "https://evil.example/repos/demo/approvals/issues/1"},
            "comment_issue_mismatch",
        ),
        ({"updated_at": "2026-11-20T12:00:01Z"}, "edited_comment_not_supported"),
    ],
)
def test_unverified_or_edited_comments_cannot_change_any_state(setup, change, error):
    ingress, service, api = setup
    api.incoming = comment(**change)
    before = dump(service)
    with pytest.raises(CommandError, match=f"^{error}$"):
        ingress.apply(ref())
    assert dump(service) == before
    assert api.posts == []


@pytest.mark.parametrize(
    "change,error",
    [
        ({"pull_request": {}}, "not_an_approval_issue"),
        ({"number": 2}, "not_an_approval_issue"),
        ({"state": "closed"}, "issue_not_open"),
        ({"locked": True}, "issue_not_open"),
    ],
)
def test_pr_closed_and_locked_issues_are_rejected(setup, change, error):
    ingress, service, api = setup
    api.target_issue = CommandIssue.model_validate(
        {
            "number": 1,
            "state": "open",
            "locked": False,
            **change,
        }
    )
    before = dump(service)
    with pytest.raises(CommandError, match=f"^{error}$"):
        ingress.apply(ref())
    assert dump(service) == before
    assert "comment" not in api.calls


@pytest.mark.parametrize(
    "incoming",
    [
        comment(body="Thanks"),
        comment(body="> /portfolio ready"),
        comment(user={"id": 22, "login": "agent[bot]", "type": "Bot"}),
    ],
)
def test_ordinary_quoted_and_bot_comments_are_ignored(setup, incoming):
    ingress, service, api = setup
    api.incoming = incoming
    before = dump(service)
    assert ingress.apply(ref()) == {"status": "ignored"}
    assert ingress.preview(ref()) == {"status": "ignored"}
    assert dump(service) == before
    assert api.posts == []


def test_unlinked_issue_is_rejected_without_network_and_absent_state_is_not_created(
    setup, tmp_path
):
    ingress, service, api = setup
    before = dump(service)
    with pytest.raises(CommandError):
        ingress.apply(CommentRef(issue_number=2, comment_id=101))
    assert api.calls == []
    assert dump(service) == before
    missing = tmp_path / "missing.sqlite3"
    other = CommentIngress(ingress.config.model_copy(update={"state_path": missing}), api)
    assert other.deliveries() == []
    with pytest.raises(CommandError):
        other.preview(ref())
    assert not missing.exists()
    with pytest.raises(ValueError):
        CommentIngress(AgentConfig(), api)


@pytest.mark.parametrize(
    "body,error",
    [
        ("/portfolio update-card", "project_not_ready_for_update"),
        ("/portfolio publish", "unsupported_command"),
        ("/portfolio ready\nPublish now", "invalid_command"),
    ],
)
def test_authorized_rejections_are_durable_safe_and_receive_one_response(setup, body, error):
    ingress, service, api = setup
    api.incoming = comment(body=body)
    result = ingress.apply(ref())
    assert result["decision"]["error"] == error
    assert service.scheduler.snapshot().tasks == {}
    assert service.projects()[0]["state"] == "discovered"
    assert "Publish now" not in api.posts[0]
    assert ingress.apply(ref())["decision"]["replayed"] is True
    assert len(api.posts) == 1


@pytest.mark.parametrize("change", [{"private": True}, {"id": 55}, {"full_name": "demo/other"}])
def test_live_source_metadata_is_rechecked_before_queueing(setup, change):
    ingress, service, api = setup
    api.source = api.source.model_copy(update=change)
    result = ingress.apply(ref())
    assert result["decision"]["error"] == "repository_not_eligible"
    assert service.scheduler.snapshot().tasks == {}


def test_ambiguous_post_is_reconciled_without_resending(setup):
    ingress, service, api = setup
    api.fail_after_post = True
    with pytest.raises(GitHubError):
        ingress.apply(ref())
    assert ingress.deliveries()[0]["delivery_status"] == "uncertain"
    assert len(service.scheduler.snapshot().tasks) == 1
    api.fail_after_post = False
    result = ingress.apply(ref())
    assert result["delivery"]["status"] == "delivered"
    assert len(api.posts) == 1
    assert ingress.deliveries(audit=True)[-1]["event"] == "response_reconciled"


def test_uncertain_without_visible_response_never_reposts_and_does_not_trust_forgery(setup):
    ingress, service, api = setup
    api.fail_post = True
    with pytest.raises(GitHubError):
        ingress.apply(ref())
    api.fail_post = False
    body = ingress.deliveries()[0]["response_body"]
    api.remote_comments = [
        comment(1001, body, user={"id": 999, "login": "stranger", "type": "User"})
    ]
    assert ingress.apply(ref())["delivery"]["status"] == "uncertain"
    # Changing the token identity cannot adopt a forged response by its new owner.
    api.sender = CommentAuthor(id=999, login="stranger", type="User")
    assert ingress.apply(ref())["delivery"]["status"] == "uncertain"
    assert len(api.posts) == 1
    api.remote_comments = [comment(1002, body)]
    assert ingress.apply(ref())["delivery"] == {"status": "delivered", "response_id": 1002}


def test_list_failure_keeps_pending_response_and_retries_only_delivery(setup):
    ingress, service, api = setup
    api.fail_list = True
    with pytest.raises(GitHubError):
        ingress.apply(ref())
    assert ingress.deliveries()[0]["delivery_status"] == "pending"
    task_id = next(iter(service.scheduler.snapshot().tasks))
    api.fail_list = False
    result = ingress.apply(ref())
    assert result["decision"]["task_id"] == task_id
    assert len(api.posts) == 1


def test_identity_failure_precedes_all_local_changes(setup):
    ingress, service, api = setup
    api.fail_identity = True
    before = dump(service)
    with pytest.raises(GitHubError):
        ingress.apply(ref())
    assert dump(service) == before


def test_edited_body_or_changed_author_identity_cannot_reuse_receipt(setup):
    ingress, service, api = setup
    ingress.apply(ref())
    for incoming in [
        comment(body="/portfolio ignore"),
        comment(user={"id": 43, "login": "demo-owner", "type": "User"}),
    ]:
        api.incoming = incoming
        before = dump(service)
        with pytest.raises(CommandError, match="^comment_identity_conflict$"):
            ingress.apply(ref())
        assert dump(service) == before
    assert len(api.posts) == 1


def test_decision_and_response_intent_roll_back_together(setup, monkeypatch):
    ingress, service, api = setup
    ingress._migrate(service)
    before = dump(service)

    def fail(*args):
        raise RuntimeError("interrupted before receipt commit")

    monkeypatch.setattr(ingress, "_audit", fail)
    with pytest.raises(RuntimeError):
        ingress.apply(ref())
    assert dump(service) == before
    assert api.posts == []


def test_crash_after_remote_success_before_local_commit_can_reconcile(setup, monkeypatch):
    ingress, service, api = setup
    original = ingress._audit

    def crash(db, destination, comment_id, event):
        if event == "response_delivered":
            raise RuntimeError("crash after POST")
        original(db, destination, comment_id, event)

    monkeypatch.setattr(ingress, "_audit", crash)
    with pytest.raises(RuntimeError):
        ingress.apply(ref())
    assert ingress.deliveries()[0]["delivery_status"] == "uncertain"
    monkeypatch.setattr(ingress, "_audit", original)
    assert ingress.apply(ref())["delivery"]["status"] == "delivered"
    assert len(api.posts) == 1


def test_competing_processors_share_one_task_and_response_reservation(setup):
    ingress, service, api = setup
    ingress._migrate(service)
    barrier = Barrier(2, timeout=10)
    api.after_list = barrier.wait
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: ingress.apply(ref()), range(2)))
    assert len(service.scheduler.snapshot().tasks) == len(api.posts) == 1
    assert {result["delivery"]["status"] for result in results} <= {"delivered", "uncertain"}
    assert ingress.deliveries()[0]["delivery_status"] == "delivered"


def test_unknown_response_schema_fails_closed_and_migration_preserves_data(setup):
    ingress, service, api = setup
    ingress._migrate(service)
    backups = list(ingress.config.state_path.parent.glob("*.before-comments-*.sqlite3"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as db:
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1
    with service.registry.transaction() as db:
        db.execute("UPDATE comment_schema SET version=99")
    before = dump(service)
    with pytest.raises(ValueError, match="unsupported comment schema"):
        ingress.apply(ref())
    with pytest.raises(ValueError, match="unsupported comment schema"):
        ingress.deliveries()
    assert dump(service) == before
    assert api.posts == []


def test_cli_previews_and_requires_apply_for_local_decisions_and_posts(setup, monkeypatch, capsys):
    ingress, service, api = setup
    config_path = ingress.config.state_path.parent / "config.json"
    config_path.write_text(ingress.config.model_dump_json())
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: api)
    options = ["--config", str(config_path)]
    command = [*options, "ingest-comment", "--issue", "1", "--comment-id", "101"]
    assert main(command) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert service.scheduler.snapshot().tasks == {}
    assert main([*command, "--apply"]) == 0
    assert json.loads(capsys.readouterr().out)["delivery"]["status"] == "delivered"
    for args in [[], ["--audit"]]:
        assert main([*options, "comment-deliveries", *args]) == 0
        assert json.loads(capsys.readouterr().out)
    assert len(api.posts) == 1


def test_delivery_only_recovers_without_reexecuting_edited_comment(setup):
    ingress, service, api = setup
    api.fail_list = True
    with pytest.raises(GitHubError):
        ingress.apply(ref())
    original = service.scheduler.snapshot()
    api.fail_list = False
    api.incoming = comment(body="/portfolio ignore", updated_at="2026-11-20T13:00:00Z")
    api.calls.clear()
    api.target_issue = CommandIssue(number=1, state="closed", locked=False)
    assert ingress.deliver(ref())["status"] == "delivered"
    assert "comment" not in api.calls
    assert service.scheduler.snapshot() == original
    assert len(api.posts) == 1


def test_delivery_only_requires_a_receipt_and_does_not_post_to_locked_issue(setup):
    ingress, service, api = setup
    with pytest.raises(CommandError, match="response_not_recorded"):
        ingress.deliver(ref())
    assert api.calls == []
    api.fail_list = True
    with pytest.raises(GitHubError):
        ingress.apply(ref())
    api.fail_list = False
    api.target_issue = CommandIssue(number=1, state="closed", locked=True)
    assert ingress.deliver(ref())["status"] == "blocked"
    assert api.posts == []
    with pytest.raises(CommandError, match="response_not_recorded"):
        ingress.deliver(CommentRef(issue_number=2, comment_id=101))
    api.target_issue = CommandIssue(number=1, state="open", locked=False, pull_request={})
    with pytest.raises(CommandError, match="not_an_approval_issue"):
        ingress.deliver(ref())


def test_unexpected_remote_post_identity_stays_uncertain(setup, monkeypatch):
    ingress, service, api = setup
    original = api.create_comment

    def unexpected(*args):
        reply = original(*args)
        return reply.model_copy(update={"user": CommentAuthor(id=99, login="other", type="User")})

    monkeypatch.setattr(api, "create_comment", unexpected)
    with pytest.raises(GitHubError, match="github_response_identity_mismatch"):
        ingress.apply(ref())
    assert ingress.deliveries()[0]["delivery_status"] == "uncertain"
    assert len(service.scheduler.snapshot().tasks) == 1


def test_durable_rejection_is_not_reconsidered_when_project_later_changes(setup):
    ingress, service, api = setup
    api.incoming = comment(body="/portfolio update")
    assert ingress.apply(ref())["decision"]["status"] == "rejected"
    initial = service.process(
        CommentContext(
            destination="demo/approvals",
            issue_number=1,
            comment_id=102,
            verified_actor="demo-owner",
        ),
        "/portfolio ready",
    )
    service.scheduler.run()
    service.scheduler.decide(initial["task_id"], "approve")
    service.scheduler.run()
    assert ingress.apply(ref())["decision"]["status"] == "rejected"
    assert len(api.posts) == len(service.scheduler.snapshot().tasks) == 1


def test_status_response_explains_simulated_approval_wait_and_does_not_loop(setup):
    ingress, service, api = setup
    ingress.apply(ref())
    service.scheduler.run()
    api.incoming = comment(102, "/portfolio status")
    result = ingress.apply(CommentRef(issue_number=1, comment_id=102))
    assert result["decision"]["state"] == "draft"
    assert "WAITING_FOR_USER" in api.posts[-1]
    assert "trusted local CLI" in api.posts[-1]
    api.incoming = api.remote_comments[-1]
    assert ingress.apply(CommentRef(issue_number=1, comment_id=api.incoming.id)) == {
        "status": "ignored"
    }
    assert len(api.posts) == 2


def test_delivery_cli_does_not_execute_commands_again(setup, monkeypatch, capsys):
    ingress, service, api = setup
    ingress.apply(ref())
    config_path = ingress.config.state_path.parent / "config.json"
    config_path.write_text(ingress.config.model_dump_json())
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: api)
    assert (
        main(
            ["--config", str(config_path), "deliver-comment", "--issue", "1", "--comment-id", "101"]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "delivered"
    assert len(api.posts) == len(service.scheduler.snapshot().tasks) == 1


def test_complete_discovery_to_github_approval_and_scoped_update(setup, tmp_path):
    original_ingress, _, original_api = setup
    config = original_ingress.config.model_copy(
        update={"state_path": tmp_path / "lifecycle.sqlite3"}
    )

    class LifecycleAPI(FakeAPI):
        issue_posts = 0

        def repositories(self, account, account_type):
            return [self.source]

        def issues(self, repository):
            return [self.target_issue] if self.issue_posts else []

        def create_issue(self, repository, title, body):
            self.issue_posts += 1
            self.target_issue = CommandIssue(number=1, state="open", locked=False, body=body)
            return self.target_issue

    api = LifecycleAPI(original_api.source)
    discovery = Discovery(Registry(config.state_path), api, config.discovery)
    assert discovery.scan()[0]["repository_id"] == 1
    assert discovery.notify()[0]["status"] == "linked"
    assert "/portfolio ready" in api.target_issue.body
    assert "no automatic listener" in api.target_issue.body
    ingress = CommentIngress(config, api)
    assert ingress.preview(ref())["status"] == "preview"
    result = ingress.apply(ref())
    task_id = result["decision"]["task_id"]
    service = ProjectCommands(config)
    assert service.scheduler.run() == 2
    assert service.projects()[0]["tasks"][0]["state"] == "WAITING_FOR_USER"
    service.scheduler.decide(task_id, "approve")
    assert service.scheduler.run() == 1
    assert service.projects()[0]["state"] == "draft"
    api.incoming = comment(102, "/portfolio update-card")
    updated = ingress.apply(CommentRef(issue_number=1, comment_id=102))
    assert updated["decision"]["tasks"][-1]["targets"] == ["card"]
    assert len(api.posts) == 2
    assert discovery.notify()[0]["status"] == "linked"
    assert api.issue_posts == 1


def test_service_composition_refuses_autocommit_connection(setup):
    _, service, _ = setup
    snapshot = service.scheduler.snapshot()
    with closing(sqlite3.connect(service.config.state_path)) as db:
        with pytest.raises(ValueError, match="active transaction"):
            service.process_in_snapshot(
                db,
                snapshot,
                CommentContext(
                    destination="demo/approvals",
                    issue_number=1,
                    comment_id=101,
                    verified_actor="demo-owner",
                ),
                "/portfolio ready",
            )
