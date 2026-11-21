import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
from uuid import uuid4

import pytest
from test_ingress import FakeAPI
from test_shared import FakeStateAPI

from portfolio_agent.cli import main
from portfolio_agent.config import (
    AgentConfig,
    DiscoveryConfig,
    IssueCommandsConfig,
    SharedStateConfig,
)
from portfolio_agent.database import SharedDatabase
from portfolio_agent.demo import initialize_demo
from portfolio_agent.discovery import Discovery
from portfolio_agent.github import GitHubClient, GitHubError, Issue, PublicRepository
from portfolio_agent.ingress import CommentIngress, CommentRef
from portfolio_agent.projects import CommentContext, ProjectCommands
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.shared import (
    GitHubSnapshotStore,
    SharedStateError,
    SnapshotCommitUncertain,
    SnapshotConflict,
    StoredSnapshot,
)
from portfolio_agent.store import SQLiteStateStore
from portfolio_agent.worker import SimulatedWorker, StageResult


class MemorySnapshots:
    def __init__(self):
        self.current = StoredSnapshot("memory:shared-runtime", None, None, None)
        self.lock = Lock()
        self.saves = 0
        self.barrier = None
        self.before_save = None
        self.uncertain = False

    def load(self):
        with self.lock:
            return self.current

    def compare_and_swap(self, prior, database):
        if self.barrier:
            self.barrier.wait()
        if self.before_save:
            self.before_save(database)
        with self.lock:
            if prior.revision != self.current.revision:
                raise SnapshotConflict()
            self.saves += 1
            self.current = StoredSnapshot(prior.scope, str(self.saves), database, uuid4().hex)
            if self.uncertain:
                raise SnapshotCommitUncertain(self.current.operation_id)
            return self.current


def context(comment_id=1):
    return CommentContext(
        destination="demo/approvals",
        issue_number=1,
        comment_id=comment_id,
        verified_actor="demo-owner",
    )


def receipt_status(image):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "peek.sqlite3"
        path.write_bytes(image)
        with closing(sqlite3.connect(path)) as db:
            row = db.execute("SELECT delivery_status FROM comment_receipts").fetchone()
            return row[0] if row else None


@pytest.fixture
def runtime(tmp_path):
    config = AgentConfig(
        state_path=tmp_path / "source.sqlite3",
        discovery=DiscoveryConfig(
            account="demo", source_repository="demo/agent", issue_repository="demo/approvals"
        ),
        issue_commands=IssueCommandsConfig(authorized_users=("demo-owner",)),
        shared_state=SharedStateConfig(repository="demo/state"),
        lease_seconds=10,
        retry_base_seconds=2,
    )
    initialize_demo(config)
    ProjectCommands(config)
    backend = MemorySnapshots()
    database = SharedDatabase(backend)
    assert database.initialize(config.state_path, apply=True)["status"] == "initialized"
    # Runtime must not use or create either of these paths as a cache/fallback.
    one = config.model_copy(update={"state_path": tmp_path / "runner-one" / "unused.sqlite3"})
    two = config.model_copy(update={"state_path": tmp_path / "runner-two" / "unused.sqlite3"})
    return backend, one, two, config.state_path


def service(backend, config):
    return ProjectCommands(config, database=SharedDatabase(backend))


def test_all_application_tables_are_visible_across_isolated_instances(runtime):
    backend, one, two, original = runtime
    original_bytes = original.read_bytes()
    first = service(backend, one)
    ready = first.process(context(), "/portfolio ready")
    second = service(backend, two)
    replay = second.process(context(), "/portfolio ready")
    assert replay["task_id"] == ready["task_id"]
    assert replay["replayed"] is True
    assert len(second.scheduler.snapshot().tasks) == 1
    assert second.registry.records() == first.registry.records()
    assert second.audit() == first.audit()
    assert original.read_bytes() == original_bytes
    assert not one.state_path.parent.exists()
    assert not two.state_path.parent.exists()


def test_restarts_and_pure_reads_do_not_publish_needless_snapshots(runtime):
    backend, one, two, _ = runtime
    saves = backend.saves
    first = service(backend, one)
    second = service(backend, two)
    first.registry.records()
    second.scheduler.snapshot()
    second.audit()
    first.projects()
    assert backend.saves == saves
    result = first.process(context(), "/portfolio ready")
    saves = backend.saves
    assert second.process(context(), "/portfolio ready")["task_id"] == result["task_id"]
    assert backend.saves == saves


def test_competing_shared_claims_have_one_winner(runtime, clock):
    backend, one, two, _ = runtime
    first, second = service(backend, one), service(backend, two)
    first.process(context(), "/portfolio ready")
    for item in (first, second):
        item.scheduler.clock = clock
    backend.barrier = Barrier(2, timeout=10)

    def claim(scheduler):
        try:
            return scheduler.claim()
        except SnapshotConflict as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, [first.scheduler, second.scheduler]))
    backend.barrier = None
    assert sum(isinstance(item, SnapshotConflict) for item in claims) == 1
    winner = next(item for item in claims if not isinstance(item, SnapshotConflict))
    assert winner.state == "RUNNING"
    assert second.scheduler.snapshot().tasks[winner.id].owner_token == winner.owner_token


def test_uncertain_claim_does_not_start_worker_or_emit_success_events(runtime, clock, monkeypatch):
    backend, one, _, _ = runtime
    first = service(backend, one)
    first.process(context(), "/portfolio ready")
    first.scheduler.clock = clock
    events = []
    monkeypatch.setattr("portfolio_agent.scheduler.log_event", events.append)

    class Worker:
        calls = 0

        def execute(self, task):
            self.calls += 1
            return StageResult("success", "output")

    worker = Worker()
    backend.uncertain = True
    with pytest.raises(SnapshotCommitUncertain):
        first.scheduler.tick(worker)
    backend.uncertain = False
    assert worker.calls == 0
    assert events == []
    assert next(iter(first.scheduler.snapshot().tasks.values())).state == "RUNNING"


def test_expired_shared_owner_cannot_commit_after_another_runner_recovers(runtime, clock):
    backend, one, two, _ = runtime
    first, second = service(backend, one), service(backend, two)
    ready = first.process(context(), "/portfolio ready")
    first.scheduler.clock = second.scheduler.clock = clock
    stale = first.scheduler.claim()
    clock.advance(11)
    assert second.scheduler.claim() is None
    clock.advance(2)
    fresh = second.scheduler.claim()
    assert fresh.owner_token != stale.owner_token
    before = backend.load()
    with pytest.raises(ValueError, match="stale or expired"):
        first.scheduler.finish(stale, StageResult("success", "stale output"))
    assert backend.load() == before
    second.scheduler.finish(fresh, SimulatedWorker().execute(fresh))
    assert first.scheduler.snapshot().tasks[ready["task_id"]].checkpoint == 1
    assert "stale output" not in str(first.scheduler.snapshot().tasks[ready["task_id"]].outputs)


def test_rejected_shared_commit_does_not_leak_local_decision_or_audit(runtime, monkeypatch):
    backend, one, two, _ = runtime
    first = service(backend, one)
    before = backend.load()

    def conflict(image):
        raise SnapshotConflict()

    backend.before_save = conflict
    with pytest.raises(SnapshotConflict):
        first.process(context(), "/portfolio ready")
    backend.before_save = None
    assert backend.load() == before
    second = service(backend, two)
    assert second.scheduler.snapshot().tasks == {}
    assert second.audit() == []
    assert second.process(context(), "/portfolio ready")["replayed"] is False


def test_transaction_exception_rolls_back_all_tables_and_does_not_save(runtime):
    backend, one, _, _ = runtime
    first = service(backend, one)
    before = backend.load()
    with pytest.raises(RuntimeError):
        with first.registry.transaction() as db, first.store.snapshot_in(db) as snapshot:
            first.process_in_snapshot(db, snapshot, context(), "/portfolio ready")
            raise RuntimeError("crash before commit")
    assert backend.load() == before


def test_readonly_shared_connection_cannot_mutate_state(runtime):
    backend, _, _, _ = runtime
    before = backend.load()
    with pytest.raises(sqlite3.Error):
        with SharedDatabase(backend).transaction(readonly=True) as db:
            db.execute("DELETE FROM repositories")
    assert backend.load() == before


def test_shared_simulated_work_resumes_across_instances_and_keeps_target_scopes(runtime):
    backend, one, two, _ = runtime
    first, second = service(backend, one), service(backend, two)
    task_id = first.process(context(), "/portfolio ready")["task_id"]
    assert first.scheduler.run() == 2
    assert second.projects()[0]["state"] == "draft"
    assert second.scheduler.run() == 0
    second.scheduler.decide(task_id, "approve")
    assert second.scheduler.run() == 1
    result = first.process(context(2), "/portfolio update-card")
    assert result["tasks"][-1]["targets"] == ["card"]
    assert second.projects()[0]["tasks"][-1]["targets"] == ["card"]


def test_bootstrap_is_previewed_and_refuses_to_replace_existing_state(tmp_path):
    backend = MemorySnapshots()
    database = SharedDatabase(backend)
    assert database.initialize(None)["status"] == "preview"
    assert backend.saves == 0
    result = database.initialize(None, apply=True)
    assert result["tables"] == ["dispatch_audit", "dispatch_queue", "dispatch_schema", "state"]
    prior = backend.load()
    with pytest.raises(SharedStateError, match="already_initialized"):
        database.initialize(None, apply=True)
    assert backend.load() == prior
    missing = SharedDatabase(MemorySnapshots())
    with pytest.raises(SharedStateError, match="source_missing"):
        missing.initialize(tmp_path / "missing.sqlite3", apply=True)
    with pytest.raises(SharedStateError, match="not_initialized"):
        with missing.transaction():
            pytest.fail("must not yield a connection")


def test_import_captures_committed_wal_without_changing_source(tmp_path):
    path = tmp_path / "wal.sqlite3"
    store = SQLiteStateStore(path)
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        scheduler = Scheduler(store)
        task = scheduler.enqueue("demo/project", "wal-import")
        backend = MemorySnapshots()
        SharedDatabase(backend).initialize(path, apply=True)
        shared_store = SQLiteStateStore(
            tmp_path / "unused.sqlite3", database=SharedDatabase(backend)
        )
        assert Scheduler(shared_store).snapshot().tasks[task.id] == task
        assert scheduler.snapshot().tasks[task.id] == task


@pytest.mark.parametrize(
    "mutation,error",
    [
        ("CREATE TABLE unknown (value TEXT)", "unsupported_schema"),
        (
            "ALTER TABLE repositories ADD COLUMN extra TEXT GENERATED ALWAYS AS ('unexpected')",
            "unsupported_schema",
        ),
        ("CREATE INDEX custom_lookup ON repositories(account)", "unsupported_schema"),
        ("CREATE VIEW misleading AS SELECT * FROM state", "unsupported_schema"),
        (
            "CREATE TRIGGER hidden AFTER UPDATE ON state BEGIN DELETE FROM state; END",
            "unsupported_schema",
        ),
        ("UPDATE project_schema SET version=99", "unsupported_version"),
        ("DROP TABLE project_tasks", "incomplete_schema"),
        ("UPDATE state SET payload='{\"schema_version\":99}'", "invalid"),
        ("UPDATE projects SET state='made-up'", "invalid_project"),
    ],
)
def test_unsupported_or_corrupted_database_never_becomes_live(runtime, tmp_path, mutation, error):
    _, _, _, original = runtime
    image_path = tmp_path / "bad.sqlite3"
    image_path.write_bytes(original.read_bytes())
    if "UPDATE projects" in mutation:
        with sqlite3.connect(image_path) as db:
            db.execute("INSERT INTO projects VALUES(1,'discovered',NULL)")
    with sqlite3.connect(image_path) as db:
        db.execute(mutation)
    backend = MemorySnapshots()
    database = SharedDatabase(backend)
    with pytest.raises(SharedStateError, match=error):
        database.initialize(image_path, apply=True)
    assert backend.saves == 0


def test_invalid_materialized_header_or_bytes_do_not_fall_back_to_local(runtime):
    backend, one, _, _ = runtime
    backend.current = replace(backend.current, database=b"not a database")
    with pytest.raises((SharedStateError, sqlite3.Error)):
        service(backend, one)
    assert not one.state_path.exists()


def test_unknown_version_written_in_transaction_is_rejected_before_publishing(runtime):
    backend, _, _, _ = runtime
    before = backend.load()
    with pytest.raises(SharedStateError, match="unsupported_version"):
        with SharedDatabase(backend).transaction() as db:
            db.execute("UPDATE discovery_schema SET version=2")
    assert backend.load() == before


def test_shared_cli_bootstrap_and_scheduler_use_remote_state_only(tmp_path, monkeypatch, capsys):
    from test_checkpoints import ArtifactAPI

    backend = MemorySnapshots()
    monkeypatch.setattr("portfolio_agent.cli.GitHubSnapshotStore", lambda config, client: backend)
    artifact_api = ArtifactAPI()
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: artifact_api)
    config = AgentConfig(
        state_path=tmp_path / "unused" / "local.sqlite3",
        shared_state=SharedStateConfig(repository="demo/state"),
    )
    config_path = tmp_path / "config.json"
    config_path.write_text(config.model_dump_json())
    options = ["--config", str(config_path)]
    assert main([*options, "shared-init", "--empty"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "preview"
    assert main([*options, "shared-init", "--empty", "--apply"]) == 0
    capsys.readouterr()
    assert main([*options, "--shared", "enqueue", "demo/project", "--key", "cli"]) == 0
    task_id = json.loads(capsys.readouterr().out)["id"]
    main([*options, "--shared", "ready", task_id])
    capsys.readouterr()
    main([*options, "--shared", "run"])
    capsys.readouterr()
    main([*options, "--shared", "status"])
    assert json.loads(capsys.readouterr().out)[0]["state"] == "WAITING_FOR_USER"
    assert not config.state_path.parent.exists()


@pytest.mark.parametrize(
    "arguments",
    [
        ["--shared", "demo-init"],
        ["--shared", "--state", "other.sqlite3", "status"],
        ["--shared", "shared-status"],
        ["--shared", "status"],
    ],
)
def test_cli_rejects_ambiguous_shared_options_without_local_writes(tmp_path, arguments):
    config = AgentConfig(
        state_path=tmp_path / "untouched.sqlite3",
        shared_state=None
        if arguments == ["--shared", "status"]
        else SharedStateConfig(repository="demo/state"),
    )
    config_path = tmp_path / "valid-config.json"
    config_path.write_text(config.model_dump_json())
    with pytest.raises(SystemExit) as error:
        main(["--config", str(config_path), *arguments])
    assert error.value.code == 2
    assert not (tmp_path / "other.sqlite3").exists()
    assert not config.state_path.exists()


def test_shared_rest_ingress_records_decision_and_reply_before_remote_post(runtime):
    backend, one, two, _ = runtime
    source = PublicRepository.model_validate(service(backend, one).registry.records()[0])
    api = FakeAPI(source)
    first = CommentIngress(one, api, database=SharedDatabase(backend))
    second = CommentIngress(two, api, database=SharedDatabase(backend))

    def verify_reservation():
        assert second.deliveries()[0]["delivery_status"] == "uncertain"
        assert len(service(backend, two).scheduler.snapshot().tasks) == 1

    api.on_post = verify_reservation
    result = first.apply(CommentRef(issue_number=1, comment_id=101))
    assert result["delivery"]["status"] == "delivered"
    again = second.apply(CommentRef(issue_number=1, comment_id=101))
    assert again["decision"]["replayed"] is True
    assert len(api.posts) == 1
    assert second.deliveries(audit=True)[-1]["event"] == "response_delivered"
    assert not one.state_path.exists() and not two.state_path.exists()


def test_reply_is_not_posted_when_shared_reservation_commit_conflicts(runtime):
    backend, one, two, _ = runtime
    first_service = service(backend, one)
    api = FakeAPI(PublicRepository.model_validate(first_service.registry.records()[0]))
    first = CommentIngress(one, api, database=SharedDatabase(backend))
    first._migrate(first_service)

    def reject_reservation(image):
        if receipt_status(image) == "uncertain":
            raise SnapshotConflict()

    backend.before_save = reject_reservation
    with pytest.raises(SnapshotConflict):
        first.apply(CommentRef(issue_number=1, comment_id=101))
    assert api.posts == []
    backend.before_save = None
    second = CommentIngress(two, api, database=SharedDatabase(backend))
    assert second.deliveries()[0]["delivery_status"] == "pending"
    assert (
        second.apply(CommentRef(issue_number=1, comment_id=101))["delivery"]["status"]
        == "delivered"
    )
    assert len(api.posts) == len(service(backend, two).scheduler.snapshot().tasks) == 1


def test_uncertain_reservation_never_sends_a_post_or_recreates_work(runtime):
    backend, one, two, _ = runtime
    first_service = service(backend, one)
    api = FakeAPI(PublicRepository.model_validate(first_service.registry.records()[0]))
    ingress = CommentIngress(one, api, database=SharedDatabase(backend))
    ingress._migrate(first_service)

    def lose_ack(image):
        backend.uncertain = receipt_status(image) == "uncertain"

    backend.before_save = lose_ack
    with pytest.raises(SnapshotCommitUncertain):
        ingress.apply(CommentRef(issue_number=1, comment_id=101))
    backend.before_save = None
    backend.uncertain = False
    assert api.posts == []
    second = CommentIngress(two, api, database=SharedDatabase(backend))
    assert second.deliver(CommentRef(issue_number=1, comment_id=101))["status"] == "uncertain"
    assert api.posts == []
    assert len(service(backend, two).scheduler.snapshot().tasks) == 1


def test_reply_timeout_recovers_across_instances_without_duplicate_post(runtime):
    backend, one, two, _ = runtime
    source = PublicRepository.model_validate(service(backend, one).registry.records()[0])
    api = FakeAPI(source)
    api.fail_after_post = True
    with pytest.raises(GitHubError):
        CommentIngress(one, api, database=SharedDatabase(backend)).apply(
            CommentRef(issue_number=1, comment_id=101)
        )
    api.fail_after_post = False
    recovered = CommentIngress(two, api, database=SharedDatabase(backend))
    assert recovered.deliver(CommentRef(issue_number=1, comment_id=101))["status"] == "delivered"
    assert len(api.posts) == len(service(backend, two).scheduler.snapshot().tasks) == 1


def test_notification_reservations_commit_to_shared_state_before_creating_issue(runtime):
    backend, one, two, _ = runtime
    first, second = service(backend, one), service(backend, two)
    original = PublicRepository.model_validate(first.registry.records()[0])
    added = original.model_copy(update={"id": 2, "full_name": "demo/new"})

    class DiscoveryAPI:
        posts = 0
        issues_list = []

        def repositories(self, account, account_type):
            return [original, added]

        def check_destination(self, destination):
            pass

        def issues(self, destination):
            return self.issues_list

        def create_issue(self, destination, title, body):
            assert second.registry.records()[1]["notifications"][0]["status"] == "uncertain"
            self.posts += 1
            issue = Issue(number=2, body=body)
            self.issues_list.append(issue)
            return issue

    api = DiscoveryAPI()
    discovery = Discovery(first.registry, api, one.discovery)
    discovery.scan()
    discovery.notify()
    assert second.registry.records()[1]["notifications"][0]["issue_number"] == 2
    Discovery(second.registry, api, two.discovery).notify()
    assert api.posts == 1


def test_runtime_round_trip_through_conditional_github_file_backend(runtime):
    _, one, two, original = runtime
    api = FakeStateAPI()
    first_backend = GitHubSnapshotStore(one.shared_state, api)
    SharedDatabase(first_backend).initialize(original, apply=True)
    first = ProjectCommands(one, database=SharedDatabase(first_backend))
    result = first.process(context(), "/portfolio ready")
    second_backend = GitHubSnapshotStore(two.shared_state, api)
    second = ProjectCommands(two, database=SharedDatabase(second_backend))
    assert second.scheduler.snapshot().tasks[result["task_id"]].state == "READY"
    assert second.process(context(), "/portfolio ready")["replayed"] is True
    assert not one.state_path.exists() and not two.state_path.exists()


def test_readonly_preview_and_delivery_listing_do_not_migrate_shared_database(runtime):
    backend, one, _, _ = runtime
    source = PublicRepository.model_validate(service(backend, one).registry.records()[0])
    ingress = CommentIngress(one, FakeAPI(source), database=SharedDatabase(backend))
    saves = backend.saves
    assert ingress.preview(CommentRef(issue_number=1, comment_id=101))["status"] == "preview"
    assert ingress.deliveries() == []
    assert backend.saves == saves


def test_shared_bootstrap_migrates_old_families_without_discarding_tasks(tmp_path):
    source = tmp_path / "old.sqlite3"
    local = Scheduler(SQLiteStateStore(source))
    task = local.enqueue("demo/project", "existing")
    config = AgentConfig(
        state_path=tmp_path / "unused.sqlite3",
        discovery=DiscoveryConfig(
            account="demo", source_repository="demo/agent", issue_repository="demo/approvals"
        ),
    )
    backend = MemorySnapshots()
    SharedDatabase(backend).initialize(source, apply=True)
    migrated = service(backend, config)
    assert migrated.scheduler.snapshot().tasks[task.id] == task
    assert migrated.registry.records() == []
    assert local.snapshot().tasks[task.id] == task


def test_claim_that_expires_during_remote_commit_does_not_execute_worker(runtime, clock):
    backend, one, _, _ = runtime
    first = service(backend, one)
    first.process(context(), "/portfolio ready")
    first.scheduler.clock = clock
    backend.before_save = lambda image: clock.advance(11)

    class Worker:
        calls = 0

        def execute(self, task):
            self.calls += 1
            return StageResult("success", "output")

    worker = Worker()
    with pytest.raises(ValueError, match="expired before execution"):
        first.scheduler.tick(worker)
    assert worker.calls == 0


def test_finish_conflict_preserves_other_changes_and_can_recommit_known_result(runtime, clock):
    backend, one, two, _ = runtime
    first, second = service(backend, one), service(backend, two)
    first.process(context(), "/portfolio ready")
    first.scheduler.clock = second.scheduler.clock = clock
    claim = first.scheduler.claim()
    result = SimulatedWorker().execute(claim)

    def race(image):
        backend.before_save = None
        with second.registry.transaction() as db:
            second.registry.audit(db, "concurrent_observation")

    backend.before_save = race
    with pytest.raises(SnapshotConflict):
        first.scheduler.finish(claim, result)
    assert first.scheduler.snapshot().tasks[claim.id].checkpoint == 0
    first.scheduler.finish(claim, result)
    assert second.scheduler.snapshot().tasks[claim.id].checkpoint == 1
    assert second.registry.events()[-1]["event"] == "concurrent_observation"


def test_bootstrap_cli_source_is_explicit_and_cannot_replace_remote_state(
    runtime, tmp_path, monkeypatch, capsys
):
    _, one, _, original = runtime
    backend = MemorySnapshots()
    monkeypatch.setattr("portfolio_agent.cli.GitHubSnapshotStore", lambda config, client: backend)
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: object())
    config_path = tmp_path / "config.json"
    config_path.write_text(one.model_dump_json())
    options = ["--config", str(config_path), "shared-init", "--source", str(original)]
    before = original.read_bytes()
    main(options)
    assert json.loads(capsys.readouterr().out)["source"] == "existing_database"
    assert backend.saves == 0
    main([*options, "--apply"])
    capsys.readouterr()
    with pytest.raises(SystemExit):
        main([*options, "--apply"])
    assert backend.saves == 1
    assert original.read_bytes() == before


def test_runtime_cli_project_and_registry_interfaces_share_one_database(
    runtime, tmp_path, monkeypatch, capsys
):
    backend, one, _, _ = runtime
    monkeypatch.setattr("portfolio_agent.cli.GitHubSnapshotStore", lambda config, client: backend)
    source = PublicRepository.model_validate(service(backend, one).registry.records()[0])
    api = FakeAPI(source)
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: api)
    config_path = tmp_path / "config.json"
    config_path.write_text(one.model_dump_json())
    options = ["--config", str(config_path), "--shared"]
    main([*options, "registry"])
    assert json.loads(capsys.readouterr().out)[0]["id"] == 1
    main([*options, "projects"])
    assert json.loads(capsys.readouterr().out)[0]["state"] == "discovered"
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
    assert json.loads(capsys.readouterr().out)["state"] == "ready"
    main([*options, "project-audit"])
    assert json.loads(capsys.readouterr().out)
    main([*options, "ingest-comment", "--issue", "1", "--comment-id", "101", "--apply"])
    assert json.loads(capsys.readouterr().out)["delivery"]["status"] == "delivered"
    main([*options, "comment-deliveries"])
    assert json.loads(capsys.readouterr().out)[0]["delivery_status"] == "delivered"
    assert not one.state_path.exists()


def test_corrupt_and_empty_bootstrap_sources_fail_without_creating_remote_state(tmp_path):
    source = tmp_path / "invalid.sqlite3"
    source.write_bytes(b"private malformed database data")
    backend = MemorySnapshots()
    database = SharedDatabase(backend)
    with pytest.raises(SharedStateError, match="shared_database_invalid") as error:
        database.initialize(source, apply=True)
    assert "private" not in str(error.value)
    assert backend.saves == 0
    empty = tmp_path / "empty.sqlite3"
    with closing(sqlite3.connect(empty)):
        pass
    with pytest.raises(SharedStateError, match="shared_database_empty"):
        database.initialize(empty, apply=True)
    assert backend.saves == 0
