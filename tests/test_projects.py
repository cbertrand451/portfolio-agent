import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from pydantic import ValidationError

from portfolio_agent.cli import main
from portfolio_agent.commands import CommandError
from portfolio_agent.config import AgentConfig, DiscoveryConfig, IssueCommandsConfig
from portfolio_agent.demo import initialize_demo
from portfolio_agent.discovery import Registry
from portfolio_agent.github import PublicRepository
from portfolio_agent.projects import CommentContext, ProjectCommands, ProjectState
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.store import SQLiteStateStore
from portfolio_agent.worker import SimulatedWorker, StageResult


@pytest.fixture
def config(tmp_path):
    return AgentConfig(
        state_path=tmp_path / "commands.sqlite3",
        discovery=DiscoveryConfig(
            account="demo", source_repository="demo/agent", issue_repository="demo/approvals"
        ),
        issue_commands=IssueCommandsConfig(authorized_users=("demo-owner", "second-owner")),
    )


@pytest.fixture
def service(config):
    initialize_demo(config)
    return ProjectCommands(config)


def context(comment_id=1, **overrides):
    return CommentContext.model_validate(
        {
            "destination": "demo/approvals",
            "issue_number": 1,
            "comment_id": comment_id,
            "verified_actor": "demo-owner",
            **overrides,
        }
    )


def send(service, command, comment_id=1, **overrides):
    return service.process(context(comment_id, **overrides), f"/portfolio {command}")


def dump(service):
    with closing(sqlite3.connect(service.config.state_path)) as db:
        return list(db.iterdump())


def complete(service, task_id):
    service.scheduler.run()
    service.scheduler.decide(task_id, "approve")
    service.scheduler.run()


def test_ready_is_atomic_idempotent_and_survives_restart(service):
    assert service.projects()[0]["state"] == "discovered"
    result = send(service, "ready")
    assert result["state"] == "ready"
    assert result["tasks"][0]["state"] == "READY"
    assert result["tasks"][0]["targets"] == ["case_study", "card"]
    before = dump(service)
    restarted = ProjectCommands(service.config)
    assert send(restarted, "ready") == {**result, "replayed": True}
    assert dump(service) == before
    assert send(restarted, "ready", 2)["task_id"] == result["task_id"]
    assert len(restarted.scheduler.snapshot().tasks) == 1


def test_simulated_completion_is_draft_never_publication(service):
    task_id = send(service, "ready")["task_id"]
    service.scheduler.run()
    assert service.projects()[0]["state"] == "draft"
    assert service.projects()[0]["tasks"][0]["state"] == "WAITING_FOR_USER"
    service.scheduler.decide(task_id, "approve")
    service.scheduler.run()
    assert send(service, "status", 2)["state"] == "draft"
    assert service.projects()[0]["tasks"][0]["state"] == "COMPLETED"
    assert any(row["event"] == "draft_started" for row in service.audit())


def test_updates_preserve_independent_targets(service):
    initial = send(service, "ready")["task_id"]
    complete(service, initial)
    for index, (command, targets) in enumerate(
        [
            ("update", ["case_study"]),
            ("update-card", ["card"]),
            ("update-all", ["case_study", "card"]),
        ],
        start=2,
    ):
        result = send(service, command, index)
        assert result["tasks"][-1]["targets"] == targets
        assert result["task_id"] != initial
        complete(service, result["task_id"])
    assert len(service.scheduler.snapshot().tasks) == 4


@pytest.mark.parametrize("command,target", [("defer", "deferred"), ("ignore", "excluded")])
def test_postpone_cancels_pending_work_and_can_be_explicitly_restored(service, command, target):
    initial = send(service, "ready")["task_id"]
    result = send(service, command, 2)
    assert result["state"] == target
    assert result["tasks"][0]["state"] == "CANCELLED"
    assert service.scheduler.run() == 0
    restored = send(service, "ready", 3)
    assert restored["state"] == "ready"
    assert restored["task_id"] != initial
    assert send(service, "ready", 4)["task_id"] == restored["task_id"]


def test_ignore_completed_draft_preserves_output_and_restores_without_regeneration(service):
    initial = send(service, "ready")["task_id"]
    complete(service, initial)
    before = service.scheduler.snapshot().tasks[initial].outputs
    assert send(service, "ignore", 2)["state"] == "excluded"
    assert send(service, "ready", 3)["state"] == "draft"
    assert service.scheduler.snapshot().tasks[initial].outputs == before
    assert len(service.scheduler.snapshot().tasks) == 1


def test_running_task_cannot_be_cancelled_but_waiting_task_can(service):
    send(service, "ready")
    claim = service.scheduler.claim()
    before = dump(service)
    with pytest.raises(CommandError, match="^task_is_running$"):
        send(service, "defer", 2)
    assert dump(service) == before
    service.scheduler.finish(claim, SimulatedWorker().execute(claim))
    service.scheduler.run()
    assert send(service, "ignore", 2)["tasks"][0]["state"] == "CANCELLED"


def test_invalid_update_and_overlapping_work_are_rejected(service):
    before = dump(service)
    with pytest.raises(CommandError, match="^project_not_ready_for_update$"):
        send(service, "update")
    assert dump(service) == before
    send(service, "ready")
    service.scheduler.run()
    before = dump(service)
    with pytest.raises(CommandError, match="^project_has_active_work$"):
        send(service, "update-card", 2)
    assert dump(service) == before


@pytest.mark.parametrize(
    "changes,error",
    [
        ({"verified_actor": "stranger"}, "unauthorized_actor"),
        ({"destination": "demo/other"}, "unrelated_destination"),
        ({"issue_number": 2}, "unlinked_or_ambiguous_issue"),
    ],
)
def test_untrusted_or_unrelated_requests_change_nothing(service, changes, error):
    before = dump(service)
    with pytest.raises(CommandError, match=f"^{error}$"):
        send(service, "ready", **changes)
    assert dump(service) == before


def test_ordinary_comments_do_nothing_and_comment_identity_cannot_be_reused(service):
    before = dump(service)
    assert service.process(context(), "Thanks") == {"status": "ignored"}
    assert dump(service) == before
    send(service, "ready")
    for command, actor in [("ignore", "demo-owner"), ("ready", "second-owner")]:
        before = dump(service)
        with pytest.raises(CommandError, match="^comment_identity_conflict$"):
            send(service, command, verified_actor=actor)
        assert dump(service) == before


@pytest.mark.parametrize("reason", ["absent", "private", "excluded", "ambiguous"])
def test_binding_and_current_eligibility_are_rechecked(service, reason):
    with service.registry.transaction() as db:
        if reason == "absent":
            db.execute("UPDATE repositories SET present=0")
        elif reason == "private":
            row = db.execute("SELECT payload FROM repositories").fetchone()
            payload = json.loads(row[0])
            payload["private"] = True
            db.execute("UPDATE repositories SET payload=?", (json.dumps(payload),))
        elif reason == "ambiguous":
            db.execute(
                "INSERT INTO repositories SELECT 2,account,payload,present,observed_at "
                "FROM repositories WHERE id=1"
            )
            db.execute("INSERT INTO notifications VALUES(2,'demo/approvals','linked',1)")
    if reason == "excluded":
        service.config = service.config.model_copy(
            update={
                "discovery": service.config.discovery.model_copy(
                    update={"exclude_repositories": ("demo/project",)}
                )
            }
        )
    before = dump(service)
    with pytest.raises(CommandError):
        send(service, "ready")
    assert dump(service) == before


def test_failure_after_enqueue_rolls_back_everything(service, monkeypatch):
    before = dump(service)

    def fail(*args, **kwargs):
        raise RuntimeError("interruption")

    monkeypatch.setattr(service.scheduler, "decide_in_snapshot", fail)
    with pytest.raises(RuntimeError):
        send(service, "ready")
    assert dump(service) == before
    assert service.scheduler.snapshot().tasks == {}


def test_competing_processors_do_not_duplicate_work(service):
    other = ProjectCommands(service.config)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda item: send(item, "ready"), [service, other]))
    assert results[0]["task_id"] == results[1]["task_id"]
    assert sorted(result["replayed"] for result in results) == [False, True]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(lambda pair: send(pair[0], "ready", pair[1]), [(service, 2), (other, 3)])
        )
    assert all(result["task_id"] == results[0]["task_id"] for result in results)
    assert len(service.scheduler.snapshot().tasks) == 1


def test_repository_rename_keeps_identity_and_uses_current_name_for_updates(service):
    initial = send(service, "ready")["task_id"]
    complete(service, initial)
    service.registry.observe(
        "demo",
        [
            PublicRepository(
                id=1, full_name="demo/renamed", private=False, fork=False, archived=False, size=0
            )
        ],
    )
    assert send(service, "ready", 2)["task_id"] == initial
    result = send(service, "update-card", 3)
    assert result["tasks"][-1]["repository"] == "demo/renamed"
    assert result["repository_id"] == 1


def test_first_migration_backs_up_and_preserves_existing_state(config):
    initialize_demo(config)
    scheduler = Scheduler(SQLiteStateStore(config.state_path), config)
    task = scheduler.enqueue("demo/old", "existing")
    original = scheduler.snapshot()
    service = ProjectCommands(config)
    assert service.backup_path.exists()
    assert SQLiteStateStore(service.backup_path).path != config.state_path
    assert Scheduler(SQLiteStateStore(service.backup_path)).snapshot() == original
    assert service.scheduler.snapshot().tasks[task.id] == task
    assert Registry(service.backup_path).records() == service.registry.records()
    assert ProjectCommands(config).backup_path is None
    assert service.scheduler.snapshot().schema_version == 1


def test_unsupported_project_schema_is_not_reset(service):
    with service.registry.transaction() as db:
        db.execute("UPDATE project_schema SET version=99")
    before = dump(service)
    with pytest.raises(ValueError, match="unsupported project schema"):
        ProjectCommands(service.config)
    assert dump(service) == before


def test_snapshot_composition_requires_a_transaction(service):
    with closing(sqlite3.connect(service.config.state_path)) as db:
        with pytest.raises(ValueError, match="active transaction"), service.store.snapshot_in(db):
            pass


def test_cli_demo_and_local_commands(tmp_path, capsys):
    config = Path(__file__).resolve().parents[1] / "examples/commands-demo.json"
    options = ["--config", str(config), "--state", str(tmp_path / "demo.sqlite3")]
    main([*options, "demo-init"])
    assert json.loads(capsys.readouterr().out)["issue_number"] == 1
    main(
        [
            *options,
            "command",
            "--issue",
            "1",
            "--comment-id",
            "1",
            "--actor",
            "demo-owner",
            "--body",
            "/portfolio ready",
        ]
    )
    task_id = json.loads(capsys.readouterr().out)["task_id"]
    main([*options, "run"])
    capsys.readouterr()
    main([*options, "projects"])
    assert json.loads(capsys.readouterr().out)[0]["state"] == "draft"
    main([*options, "approve", task_id])
    capsys.readouterr()
    main([*options, "run"])
    capsys.readouterr()
    main([*options, "project-audit"])
    assert json.loads(capsys.readouterr().out)
    with pytest.raises(SystemExit):
        main([*options, "demo-init"])
    capsys.readouterr()
    with pytest.raises(SystemExit):
        main(
            [
                *options,
                "command",
                "--issue",
                "1",
                "--comment-id",
                "2",
                "--actor",
                "stranger",
                "--body",
                "secret",
            ]
        )
    assert "secret" not in capsys.readouterr().err


def test_demo_refuses_non_demo_configuration_and_service_requires_discovery(config):
    invalid = config.model_copy(
        update={"discovery": config.discovery.model_copy(update={"account": "real-account"})}
    )
    with pytest.raises(ValueError):
        initialize_demo(invalid)
    assert not config.state_path.exists()
    with pytest.raises(ValueError):
        ProjectCommands(AgentConfig(state_path=config.state_path))


def test_initial_failure_can_be_retried_by_a_new_explicit_ready(service):
    initial = send(service, "ready")["task_id"]
    service.scheduler.config = service.config.model_copy(update={"max_retries": 0})
    claim = service.scheduler.claim()
    service.scheduler.finish(claim, StageResult("failure"))
    retried = send(service, "ready", 2)
    assert retried["task_id"] != initial
    assert retried["tasks"][0]["state"] == "FAILED"
    assert retried["tasks"][-1]["state"] == "READY"


def test_case_normalization_and_unprocessed_project_decisions(service):
    assert send(service, "defer")["state"] == "deferred"
    assert send(service, "ignore", 2)["state"] == "excluded"
    assert send(service, "ignore", 3)["state"] == "excluded"
    result = send(service, "ready", 4)
    replay = send(service, "ready", 4, verified_actor="DEMO-OWNER", destination="DEMO/APPROVALS")
    assert replay["replayed"] is True
    assert replay["task_id"] == result["task_id"]


def test_no_transition_in_this_phase_can_publish(service):
    send(service, "defer")
    before = dump(service)
    with pytest.raises(CommandError, match="^invalid_project_transition$"):
        with service.registry.transaction() as db:
            service._change(db, 1, ProjectState.DEFERRED, ProjectState.PUBLISHED, "test", "test")
    assert dump(service) == before


@pytest.mark.parametrize("invalid", [0, -1, True, "1", 2**63])
def test_comment_ids_are_strict_and_fit_sqlite(invalid):
    with pytest.raises(ValidationError):
        context(comment_id=invalid)
