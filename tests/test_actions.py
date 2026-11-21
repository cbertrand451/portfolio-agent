import json
from pathlib import Path

import pytest

from portfolio_agent import actions


@pytest.fixture
def environment(tmp_path, monkeypatch):
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps({"inputs": {"generation": "4"}}))
    config = {
        "shared_state": {"repository": "owner/state"},
        "dispatch": {"repository": "owner/agent", "ref": "develop"},
        "discovery": {
            "account": "owner",
            "source_repository": "owner/agent",
            "issue_repository": "owner/approvals",
        },
    }
    variables = {
        "PORTFOLIO_CONFIG_JSON": json.dumps(config),
        "PORTFOLIO_TRUSTED_BRANCH": "develop",
        "PORTFOLIO_AGENT_REPOSITORY": "owner/agent",
        "GITHUB_REPOSITORY": "owner/agent",
        "GITHUB_REF": "refs/heads/develop",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_EVENT_PATH": str(event_path),
    }
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    calls = []

    def execute(arguments):
        assert arguments[0] == "--config"
        path = Path(arguments[1])
        assert path.is_file()
        assert "shared_state" in json.loads(path.read_text())
        assert arguments[2] == "--shared"
        calls.append(arguments[3:])
        return 0

    monkeypatch.setattr(actions, "main", execute)
    return config, event_path, calls


def test_worker_always_attempts_continuation_after_drain(environment):
    _, _, calls = environment
    assert actions.run("worker") == 0
    assert calls == [["run", "--max-steps", "100"], ["reconcile", "--apply"]]


def test_reconcile_handles_schedule_without_trusting_event_payload(environment, monkeypatch):
    _, event_path, calls = environment
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    event_path.write_text(
        json.dumps({"ref": "attacker/branch", "actor": "admin", "body": "publish"})
    )
    actions.run("reconcile")
    assert calls == [["reconcile", "--apply"]]


def test_comment_uses_only_lookup_ids_and_refetches_through_ingress(environment, monkeypatch):
    _, event_path, calls = environment
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/approvals")
    event_path.write_text(
        json.dumps(
            {
                "action": "created",
                "issue": {"number": 7},
                "comment": {
                    "id": 123,
                    "body": "/portfolio publish",
                    "user": {"login": "fake-admin"},
                },
            }
        )
    )
    actions.run("comment")
    assert calls == [
        ["ingest-comment", "--issue", "7", "--comment-id", "123", "--apply"],
        ["reconcile", "--apply"],
    ]


@pytest.mark.parametrize(
    "name,value",
    [
        ("GITHUB_REF", "refs/pull/7/head"),
        ("GITHUB_REPOSITORY", "attacker/fork"),
        ("GITHUB_EVENT_NAME", "pull_request_target"),
        ("PORTFOLIO_TRUSTED_BRANCH", "other"),
        ("PORTFOLIO_AGENT_REPOSITORY", "attacker/agent"),
        ("PORTFOLIO_CONFIG_JSON", "secret invalid json"),
    ],
)
def test_untrusted_context_fails_before_any_state_or_network_action(
    environment, monkeypatch, name, value
):
    _, _, calls = environment
    monkeypatch.setenv(name, value)
    with pytest.raises(SystemExit) as error:
        actions.run("worker")
    assert str(error.value) == "error: invalid Actions context or configuration"
    assert calls == []


@pytest.mark.parametrize(
    "generation", ["0", "-1", "x; echo secret", True, None, "１２３", "9" * 30]
)
def test_worker_generation_is_bounded_and_never_a_shell_command(environment, generation):
    _, event_path, calls = environment
    event_path.write_text(json.dumps({"inputs": {"generation": generation}}))
    with pytest.raises(SystemExit):
        actions.run("worker")
    assert calls == []


@pytest.mark.parametrize(
    "changes",
    [
        {"action": "edited"},
        {"issue": {"number": 7, "pull_request": {}}},
        {"comment": {"id": "123"}},
        {"issue": {"number": -1}},
    ],
)
def test_unsupported_comment_events_are_rejected(environment, monkeypatch, changes):
    _, event_path, calls = environment
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/approvals")
    event = {"action": "created", "issue": {"number": 7}, "comment": {"id": 123}}
    event.update(changes)
    event_path.write_text(json.dumps(event))
    with pytest.raises(SystemExit):
        actions.run("comment")
    assert calls == []


def test_worker_failure_does_not_skip_reconciliation(environment, monkeypatch):
    _, _, calls = environment
    original = actions.main

    def fail_worker(arguments):
        original(arguments)
        if "run" in arguments:
            raise SystemExit(2)
        return 0

    monkeypatch.setattr(actions, "main", fail_worker)
    with pytest.raises(SystemExit):
        actions.run("worker")
    assert calls[-1] == ["reconcile", "--apply"]


def test_malformed_large_or_unknown_event_is_rejected_safely(environment):
    _, event_path, calls = environment
    for payload in [b"secret invalid JSON", b"[]", b"x" * 1_000_001]:
        event_path.write_bytes(payload)
        with pytest.raises(SystemExit) as error:
            actions.run("reconcile")
        assert "secret" not in str(error.value)
    event_path.write_text("{}")
    with pytest.raises(SystemExit):
        actions.run("unknown-mode")
    assert calls == []
