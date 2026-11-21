import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import pytest
from pydantic import ValidationError
from test_database import MemorySnapshots

from portfolio_agent.cli import main
from portfolio_agent.config import (
    AgentConfig,
    DiscoveryConfig,
    DispatchConfig,
    IssueCommandsConfig,
    SharedStateConfig,
)
from portfolio_agent.database import LocalDatabase, SharedDatabase
from portfolio_agent.demo import initialize_demo
from portfolio_agent.dispatch import DispatchAttempt, Dispatcher
from portfolio_agent.github import GitHubClient, GitHubError
from portfolio_agent.outbox import read_queue
from portfolio_agent.projects import CommentContext, ProjectCommands
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.shared import SharedStateError, SnapshotCommitUncertain, SnapshotConflict
from portfolio_agent.store import SQLiteStateStore
from portfolio_agent.worker import StageResult


class FakeDispatch:
    def __init__(self):
        self.calls = []
        self.callback = None
        self.error = None

    def dispatch_workflow(self, repository, workflow, ref, generation):
        self.calls.append((repository, workflow, ref, generation))
        if self.callback:
            self.callback(generation)
        if self.error:
            raise GitHubError(self.error)


@pytest.fixture
def setup(tmp_path, clock):
    config = AgentConfig(
        state_path=tmp_path / "source.sqlite3",
        lease_seconds=10,
        retry_base_seconds=2,
        dispatch=DispatchConfig(
            repository="demo/agent",
            ref="develop",
            retry_base_seconds=2,
            retry_cap_seconds=4,
            lease_seconds=10,
            redispatch_seconds=20,
            max_attempts=3,
        ),
        shared_state=SharedStateConfig(repository="demo/state"),
    )
    SQLiteStateStore(config.state_path)
    backend = MemorySnapshots()
    database = SharedDatabase(backend)
    database.initialize(config.state_path, apply=True)
    store = SQLiteStateStore(tmp_path / "unused.sqlite3", database=database)
    scheduler = Scheduler(store, config, clock)
    api = FakeDispatch()
    dispatcher = Dispatcher(config, database, api, clock)
    return config, backend, database, scheduler, dispatcher, api


def ready(scheduler, key="one", **options):
    task = scheduler.enqueue("demo/project", key, **options)
    scheduler.decide(task.id, "ready")
    return task.id


def context(comment_id):
    return CommentContext(
        destination="demo/approvals",
        issue_number=1,
        comment_id=comment_id,
        verified_actor="demo-owner",
    )


def test_wakeup_is_atomic_with_eligibility_and_preview_is_readonly(setup):
    _, backend, database, scheduler, dispatcher, api = setup
    assert dispatcher.preview()["status"] == "idle"
    task = scheduler.enqueue("demo/project", "one")
    assert dispatcher.preview()["queue"]["generation"] == 0
    scheduler.decide(task.id, "ready")
    before = backend.load()
    assert dispatcher.preview()["queue"]["generation"] == 1
    assert dispatcher.preview()["status"] == "dispatch_ready"
    assert dispatcher.preview(audit=True)[-1]["event"] == "work_became_eligible"
    assert backend.load() == before
    assert api.calls == []
    with pytest.raises(RuntimeError):
        with database.transaction() as db, scheduler.store.snapshot_in(db) as snapshot:
            scheduler.enqueue_in_snapshot(snapshot, "demo/project", "aborted")
            scheduler.decide_in_snapshot(
                snapshot,
                next(
                    task.id for task in snapshot.tasks.values() if task.idempotency_key == "aborted"
                ),
                "ready",
            )
            raise RuntimeError("rollback")
    assert backend.load() == before


def test_reservation_commits_before_http_and_ack_does_not_clear_new_generation(setup):
    _, backend, database, scheduler, dispatcher, api = setup
    ready(scheduler)

    def producer(generation):
        with database.transaction(readonly=True) as db:
            queue = read_queue(db)
            assert queue.owner_token is not None
            assert queue.generation == generation == 1
        ready(scheduler, "newer")

    api.callback = producer
    result = dispatcher.apply()
    assert result["status"] == "dispatched"
    assert result["pending_generation"] == 2
    report = dispatcher.preview()
    assert report["queue"]["acknowledged_generation"] == 1
    assert report["queue"]["generation"] == 2
    assert report["status"] == "dispatch_ready"
    api.callback = None
    assert dispatcher.apply()["generation"] == 2
    assert [call[-1] for call in api.calls] == [1, 2]


def test_new_work_during_failed_http_is_not_delayed_by_old_backoff(setup):
    _, _, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    api.callback = lambda generation: ready(scheduler, "newer")
    api.error = "github_request_failed"
    assert dispatcher.apply()["pending_generation"] == 2
    assert dispatcher.preview()["status"] == "dispatch_ready"
    assert dispatcher.preview()["queue"]["attempts"] == 0


def test_producer_racing_idle_ack_cannot_lose_wakeup(setup):
    _, backend, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    dispatcher.apply()
    scheduler.run()
    assert dispatcher.preview()["status"] == "idle"

    def produce(image):
        backend.before_save = None
        ready(scheduler, "arrived-at-idle")

    backend.before_save = produce
    with pytest.raises(SnapshotConflict):
        dispatcher.apply()
    assert dispatcher.preview()["status"] == "dispatch_ready"
    assert (
        dispatcher.preview()["queue"]["generation"]
        > dispatcher.preview()["queue"]["acknowledged_generation"]
    )
    assert dispatcher.apply()["status"] == "dispatched"
    assert len(api.calls) == 2


def test_bounded_backoff_and_explicit_retry_after_exhaustion(setup, clock):
    _, _, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    api.error = "github_request_failed"
    for index, delay in [(1, 2), (2, 4), (3, 4)]:
        result = dispatcher.apply()
        assert result["attempt"] == index
        assert result["next_attempt_at"] == clock.now + delay
        calls = len(api.calls)
        assert dispatcher.apply()["status"] in {"retry_pending", "exhausted"}
        assert len(api.calls) == calls
        clock.advance(delay)
    assert dispatcher.apply()["status"] == "exhausted"
    assert len(api.calls) == 3
    api.error = None
    retried = dispatcher.apply(retry_exhausted=True)
    assert retried["generation"] == 2
    assert retried["attempt"] == 1
    with pytest.raises(ValueError):
        dispatcher.apply(retry_exhausted=True)


def test_accepted_but_missing_worker_is_redispatched_after_grace(setup, clock):
    _, _, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    assert dispatcher.apply()["status"] == "dispatched"
    assert dispatcher.apply()["status"] == "awaiting_worker"
    clock.advance(20)
    result = dispatcher.apply()
    assert result["generation"] == 2
    assert [call[-1] for call in api.calls] == [1, 2]
    assert dispatcher.preview(audit=True)[-3]["event"] == "missed_wakeup_reconciled"


def test_approval_wait_does_not_dispatch_until_new_explicit_decision(setup):
    _, _, _, scheduler, dispatcher, api = setup
    task_id = ready(scheduler)
    dispatcher.apply()
    assert scheduler.run() == 2
    assert dispatcher.apply()["status"] == "idle"
    assert len(api.calls) == 1
    scheduler.decide(task_id, "approve")
    assert dispatcher.preview()["status"] == "dispatch_ready"
    assert dispatcher.apply()["status"] == "dispatched"
    scheduler.run()
    assert dispatcher.apply()["status"] == "idle"
    assert len(api.calls) == 2


def test_future_retry_and_active_worker_do_not_waste_dispatches(setup, clock):
    _, _, _, scheduler, dispatcher, api = setup
    ready(scheduler, fail_once=True)
    claim = scheduler.claim()
    assert dispatcher.apply()["status"] == "worker_active"
    scheduler.finish(claim, StageResult("failure"))
    assert dispatcher.apply()["status"] == "waiting_retry"
    assert api.calls == []
    clock.advance(2)
    assert dispatcher.apply()["status"] == "dispatched"


def test_expired_worker_is_woken_for_recovery(setup, clock):
    _, _, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    scheduler.claim()
    assert dispatcher.apply()["status"] == "worker_active"
    clock.advance(11)
    assert dispatcher.apply()["status"] == "dispatched"
    assert len(api.calls) == 1


def test_crash_after_dispatch_reservation_can_retry_after_lease(setup, clock):
    _, _, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    abandoned = dispatcher._reserve()
    assert isinstance(abandoned, DispatchAttempt)
    assert dispatcher.apply()["status"] == "in_flight"
    clock.advance(11)
    assert dispatcher.apply()["status"] == "dispatched"
    assert len(api.calls) == 1
    assert dispatcher._complete(abandoned, None)["status"] == "superseded"


def test_timeout_can_repeat_dispatch_but_shared_claims_fence_work(setup, clock):
    _, _, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    api.error = "github_request_failed"
    assert dispatcher.apply()["status"] == "retry_pending"
    clock.advance(2)
    api.error = None
    assert dispatcher.apply()["status"] == "dispatched"
    assert len(api.calls) == 2
    first = scheduler.claim()
    assert first is not None
    assert scheduler.claim() is None


def test_failed_shared_reservation_does_not_send_http(setup):
    _, backend, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    prior = backend.load()
    backend.before_save = lambda image: (_ for _ in ()).throw(SnapshotConflict())
    with pytest.raises(SnapshotConflict):
        dispatcher.apply()
    backend.before_save = None
    assert backend.load() == prior
    assert api.calls == []


def test_uncertain_or_expired_shared_reservation_does_not_start_dispatch(setup, clock):
    _, backend, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    backend.uncertain = True
    with pytest.raises(SnapshotCommitUncertain):
        dispatcher.apply()
    backend.uncertain = False
    assert api.calls == []
    clock.advance(11)
    backend.before_save = lambda image: clock.advance(11)
    assert dispatcher.apply()["status"] == "lease_expired"
    assert api.calls == []


def test_competing_dispatchers_have_one_reserved_sender(setup):
    config, backend, _, scheduler, dispatcher, api = setup
    ready(scheduler)
    second = Dispatcher(config, SharedDatabase(backend), api, dispatcher.clock)
    backend.barrier = Barrier(2, timeout=10)

    def reserve(item):
        try:
            return item._reserve()
        except SnapshotConflict as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, [dispatcher, second]))
    backend.barrier = None
    assert sum(isinstance(result, DispatchAttempt) for result in results) == 1
    assert sum(isinstance(result, SnapshotConflict) for result in results) == 1
    assert api.calls == []


def test_shared_ack_failure_preserves_reservation_and_allows_safe_recovery(setup, clock):
    _, backend, _, scheduler, dispatcher, api = setup
    ready(scheduler)

    def fail_ack(generation):
        backend.before_save = lambda image: (_ for _ in ()).throw(SnapshotConflict())

    api.callback = fail_ack
    with pytest.raises(SnapshotConflict):
        dispatcher.apply()
    backend.before_save = None
    api.callback = None
    assert dispatcher.preview()["queue"]["acknowledged_generation"] == 0
    clock.advance(11)
    assert dispatcher.apply()["status"] == "dispatched"
    assert len(api.calls) == 2


def test_queue_generation_rolls_back_with_failed_project_decision(tmp_path):
    config = AgentConfig(
        state_path=tmp_path / "project.sqlite3",
        discovery=DiscoveryConfig(
            account="demo", source_repository="demo/agent", issue_repository="demo/approvals"
        ),
        issue_commands=IssueCommandsConfig(authorized_users=("demo-owner",)),
    )
    initialize_demo(config)
    project = ProjectCommands(config)
    with pytest.raises(RuntimeError):
        with project.registry.transaction() as db, project.store.snapshot_in(db) as snapshot:
            project.process_in_snapshot(db, snapshot, context(1), "/portfolio ready")
            raise RuntimeError("crash")
    with project.registry.transaction() as db:
        assert read_queue(db).generation == 0
    project.process(context(1), "/portfolio ready")
    with project.registry.transaction() as db:
        assert read_queue(db).generation == 1
    project.process(context(1), "/portfolio ready")
    with project.registry.transaction() as db:
        assert read_queue(db).generation == 1


def test_outbox_migration_preserves_snapshot_and_catches_legacy_missing_wakeup(tmp_path, clock):
    path = tmp_path / "legacy.sqlite3"
    scheduler = Scheduler(SQLiteStateStore(path), clock=clock)
    ready(scheduler)
    before = scheduler.snapshot()
    with sqlite3.connect(path) as db:
        for table in ("dispatch_queue", "dispatch_audit", "dispatch_schema"):
            db.execute(f"DROP TABLE {table}")
    config = AgentConfig(
        state_path=path, dispatch=DispatchConfig(repository="demo/agent", ref="develop")
    )
    backend = MemorySnapshots()
    database = SharedDatabase(backend)
    database.initialize(path, apply=True)
    dispatcher = Dispatcher(config, database, FakeDispatch(), clock)
    assert dispatcher.preview()["status"] == "reconciliation_needed"
    assert dispatcher.preview(audit=True) == []
    assert dispatcher.apply()["status"] == "dispatched"
    store = SQLiteStateStore(tmp_path / "unused.sqlite3", database=database)
    assert Scheduler(store).snapshot() == before
    # Local migration also keeps a portable backup.
    SQLiteStateStore(path)
    assert list(tmp_path.glob("*.before-dispatch-*.sqlite3"))


def test_local_preview_and_cli_apply_guards(setup, tmp_path, monkeypatch, capsys):
    config, backend, _, scheduler, _, api = setup
    local = Dispatcher(config, LocalDatabase(config.state_path), api)
    assert local.preview()["status"] == "idle"
    with pytest.raises(ValueError, match="requires shared"):
        local.apply()
    ready(scheduler)
    config_path = tmp_path / "config.json"
    config_path.write_text(config.model_dump_json())
    monkeypatch.setattr("portfolio_agent.cli.GitHubSnapshotStore", lambda config, client: backend)
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: api)
    options = ["--config", str(config_path), "--shared"]
    main([*options, "dispatch"])
    assert json.loads(capsys.readouterr().out)["status"] == "dispatch_ready"
    assert api.calls == []
    main([*options, "reconcile", "--apply"])
    assert json.loads(capsys.readouterr().out)["status"] == "dispatched"
    main([*options, "dispatch-status", "--audit"])
    assert json.loads(capsys.readouterr().out)
    for args in [["dispatch", "--apply"], ["dispatch", "--retry-exhausted"]]:
        with pytest.raises(SystemExit):
            main(["--config", str(config_path), *args])
        capsys.readouterr()
    assert len(api.calls) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"workflow": "../../other.yml"},
        {"ref": "pull/7/head"},
        {"ref": "x; echo token"},
        {"max_attempts": 0},
        {"unexpected": True},
    ],
)
def test_dispatch_configuration_rejects_untrusted_paths_and_targets(changes):
    with pytest.raises(ValidationError):
        DispatchConfig.model_validate({"repository": "demo/agent", "ref": "develop", **changes})


def test_dispatch_requires_configuration(setup):
    config, _, database, _, _, api = setup
    with pytest.raises(ValueError):
        Dispatcher(config.model_copy(update={"dispatch": None}), database, api)


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE dispatch_schema SET version=99",
        "DELETE FROM dispatch_queue",
        "UPDATE dispatch_queue SET acknowledged_generation=999",
        "UPDATE dispatch_queue SET owner_token='orphan'",
    ],
)
def test_invalid_outbox_never_resets_or_dispatches(setup, sql):
    _, backend, _, _, dispatcher, api = setup
    with TemporaryDirectory() as directory:
        path = Path(directory) / "bad.sqlite3"
        path.write_bytes(backend.current.database)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(sql)
        backend.current = replace(backend.current, database=path.read_bytes())
    before = backend.load()
    with pytest.raises(SharedStateError):
        dispatcher.apply()
    assert backend.load() == before
    assert api.calls == []
