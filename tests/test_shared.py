import base64
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock

import pytest
from pydantic import ValidationError

from portfolio_agent.cli import main
from portfolio_agent.config import AgentConfig, SharedStateConfig
from portfolio_agent.github import GitHubClient, GitHubError, PublicRepository
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.shared import (
    MAX_DATABASE_BYTES,
    GitHubSnapshotStore,
    SharedStateError,
    SnapshotCommitUncertain,
    SnapshotConflict,
    StoredSnapshot,
)
from portfolio_agent.store import SQLiteStateStore


def blob_sha(content):
    return hashlib.sha1(
        b"blob " + str(len(content)).encode() + b"\0" + content, usedforsecurity=False
    ).hexdigest()


class FakeStateAPI:
    """Atomic file preconditions shared by independent store instances."""

    def __init__(self):
        self.metadata = PublicRepository(
            id=9, full_name="demo/state", private=True, fork=False, archived=False, size=0
        )
        self.document = None
        self.branch_exists = True
        self.calls = []
        self.writes = []
        self.commits = 0
        self.lock = Lock()
        self.before_error = None
        self.after_error = None
        self.read_error = None
        self.after_write = None
        self.barrier = None
        self.malformed_reply = False

    def repository(self, repository):
        assert repository == "demo/state"
        self.calls.append("repository")
        return self.metadata

    def branch(self, repository, branch):
        self.calls.append("branch")
        if not self.branch_exists:
            raise GitHubError("github_not_found")
        return {"name": branch}

    def state_file(self, repository, branch):
        self.calls.append("get")
        if self.read_error:
            raise GitHubError(self.read_error)
        with self.lock:
            if self.document is None:
                raise GitHubError("github_not_found")
            return {
                "type": "file",
                "path": "state/snapshot.json",
                "encoding": "base64",
                "sha": blob_sha(self.document),
                "size": len(self.document),
                # GitHub may wrap base64 content across lines.
                "content": base64.encodebytes(self.document).decode(),
            }

    def update_state_file(self, repository, branch, content, message, previous_sha):
        assert repository == "demo/state"
        self.writes.append({"sha": previous_sha, "branch": branch, "message": message})
        if self.barrier:
            self.barrier.wait()
        if self.before_error:
            raise GitHubError(self.before_error)
        with self.lock:
            current_sha = blob_sha(self.document) if self.document is not None else None
            if current_sha != previous_sha:
                raise GitHubError(
                    "github_validation_failed" if previous_sha is None else "github_conflict"
                )
            self.document = base64.b64decode(content, validate=True)
            self.commits += 1
            reply = {
                "content": {
                    "type": "file",
                    "path": "state/snapshot.json",
                    "sha": blob_sha(self.document),
                    "size": len(self.document),
                }
            }
        after_error = self.after_error
        if self.after_write:
            self.after_write()
        if after_error:
            raise GitHubError(after_error)
        return {"content": None} if self.malformed_reply else reply


@pytest.fixture
def setup(tmp_path):
    first = SQLiteStateStore(tmp_path / "one.sqlite3")
    second = SQLiteStateStore(tmp_path / "two.sqlite3")
    Scheduler(second).enqueue("demo/project", "initial")
    api = FakeStateAPI()
    config = SharedStateConfig(repository="demo/state")
    return GitHubSnapshotStore(config, api), api, first.path.read_bytes(), second.path.read_bytes()


def test_initialization_round_trip_and_complete_database_bytes(setup):
    store, api, initial, updated = setup
    empty = store.load()
    assert empty == StoredSnapshot(store.scope, None, None, None)
    assert api.commits == 0
    first = store.compare_and_swap(empty, initial)
    assert store.load() == first
    assert first.database == initial
    second = store.compare_and_swap(first, updated)
    assert store.load() == second
    assert second.database == updated
    assert second.revision != first.revision
    assert api.writes[0]["sha"] is None
    assert api.writes[1]["sha"] == first.revision
    assert all(write["branch"] == "portfolio-agent-state" for write in api.writes)


@pytest.mark.parametrize("initialize_first", [False, True])
def test_competing_runners_cannot_lose_another_writers_state(setup, initialize_first):
    store, api, initial, updated = setup
    prior = store.load()
    if initialize_first:
        prior = store.compare_and_swap(prior, initial)
    competitor = GitHubSnapshotStore(store.config, api)
    assert competitor.load() == prior
    api.barrier = Barrier(2, timeout=10)

    def write(pair):
        backend, payload = pair
        try:
            return backend.compare_and_swap(prior, payload)
        except SnapshotConflict as error:
            return error

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, [(store, initial), (competitor, updated)]))
    winner = next(result for result in results if isinstance(result, StoredSnapshot))
    assert sum(isinstance(result, SnapshotConflict) for result in results) == 1
    assert store.load() == winner
    assert api.commits == (2 if initialize_first else 1)
    assert len(api.writes) == (3 if initialize_first else 2)


def test_identical_database_bytes_still_get_fresh_revision_so_old_writers_conflict(setup):
    store, api, initial, _ = setup
    first = store.compare_and_swap(store.load(), initial)
    second = store.compare_and_swap(first, initial)
    assert first.database == second.database
    assert first.revision != second.revision
    assert first.operation_id != second.operation_id
    with pytest.raises(SnapshotConflict):
        store.compare_and_swap(first, initial)
    assert store.load() == second


@pytest.mark.parametrize("malformed_reply", [False, True])
def test_lost_or_malformed_success_reply_reconciles_by_exact_operation_and_bytes(
    setup, malformed_reply
):
    store, api, initial, _ = setup
    api.malformed_reply = malformed_reply
    api.after_error = None if malformed_reply else "github_request_failed"
    result = store.compare_and_swap(store.load(), initial)
    assert store.load() == result
    assert len(api.writes) == api.commits == 1


def test_timeout_before_commit_is_uncertain_and_never_blindly_retried(setup):
    store, api, initial, _ = setup
    prior = store.load()
    api.before_error = "github_request_failed"
    with pytest.raises(SnapshotCommitUncertain) as error:
        store.compare_and_swap(prior, initial)
    assert str(error.value) == "shared_state_commit_uncertain"
    assert len(error.value.operation_id) == 32
    assert store.load() == prior
    assert len(api.writes) == 1


def test_committed_then_superseded_is_uncertain_instead_of_replaying_a_transaction(setup):
    store, api, initial, updated = setup
    prior = store.load()
    superseding = []

    def supersede():
        api.after_write = None
        api.after_error = None
        superseding.append(store.compare_and_swap(store.load(), updated))

    api.after_error = "github_request_failed"
    api.after_write = supersede
    with pytest.raises(SnapshotCommitUncertain):
        store.compare_and_swap(prior, initial)
    assert store.load() == superseding[0]
    assert api.commits == len(api.writes) == 2


def test_failed_reconciliation_does_not_guess_whether_a_write_committed(setup):
    store, api, initial, _ = setup
    prior = store.load()
    api.after_error = "github_request_failed"
    api.after_write = lambda: setattr(api, "read_error", "github_request_failed")
    with pytest.raises(SnapshotCommitUncertain):
        store.compare_and_swap(prior, initial)
    assert api.commits == len(api.writes) == 1
    api.read_error = None
    assert store.load().database == initial


@pytest.mark.parametrize(
    "code",
    [
        "github_forbidden",
        "github_authentication_failed",
        "github_token_required",
        "github_not_found",
        "github_rate_limited",
        "github_validation_failed",
        "github_conflict",
    ],
)
def test_definitive_rejections_do_not_change_existing_state_or_retry(setup, code):
    store, api, initial, updated = setup
    prior = store.compare_and_swap(store.load(), initial)
    api.before_error = code
    with pytest.raises(SharedStateError, match="^shared_state_write_rejected$"):
        store.compare_and_swap(prior, updated)
    assert store.load() == prior
    assert len(api.writes) == 2


@pytest.mark.parametrize(
    "changes",
    [
        {"private": False},
        {"archived": True},
        {"fork": True},
        {"full_name": "demo/unrelated"},
    ],
)
def test_storage_never_reads_or_writes_to_ineligible_repositories(setup, changes):
    store, api, initial, _ = setup
    prior = store.load()
    api.metadata = api.metadata.model_copy(update=changes)
    with pytest.raises(SharedStateError, match="repository_unavailable"):
        store.load()
    with pytest.raises(SharedStateError, match="repository_unavailable"):
        store.compare_and_swap(prior, initial)
    assert api.writes == []


def test_missing_branch_and_read_errors_are_not_treated_as_empty_state(setup):
    store, api, _, _ = setup
    api.branch_exists = False
    with pytest.raises(SharedStateError, match="shared_state_unavailable"):
        store.load()
    assert "get" not in api.calls
    api.branch_exists = True
    api.read_error = "github_forbidden"
    with pytest.raises(SharedStateError, match="shared_state_unavailable"):
        store.load()
    assert api.writes == []


def test_wrong_branch_response_and_wrong_snapshot_scope_fail_before_writing(setup, monkeypatch):
    store, api, initial, _ = setup
    prior = store.load()
    other = GitHubSnapshotStore(store.config.model_copy(update={"branch": "other"}), api)
    with pytest.raises(SharedStateError, match="scope_mismatch"):
        other.compare_and_swap(prior, initial)
    monkeypatch.setattr(api, "branch", lambda *args: {"name": "main"})
    with pytest.raises(SharedStateError, match="branch_unavailable"):
        store.load()
    assert api.writes == []


@pytest.mark.parametrize("revision", ["bad", "g" * 40, "a" * 41])
def test_invalid_revisions_cannot_be_used_for_unconditional_writes(setup, revision):
    store, api, initial, _ = setup
    with pytest.raises(SharedStateError, match="invalid_revision"):
        store.compare_and_swap(StoredSnapshot(store.scope, revision, None, None), initial)
    assert api.writes == []


@pytest.mark.parametrize(
    "payload,error",
    [
        (b"secret database contents", "invalid_database"),
        (b"SQLite format 3\0" + b"x" * MAX_DATABASE_BYTES, "too_large"),
    ],
    ids=["invalid-header", "oversize"],
)
def test_invalid_or_oversized_database_is_rejected_without_network(setup, payload, error):
    store, api, _, _ = setup
    prior = store.load()
    api.calls.clear()
    with pytest.raises(SharedStateError, match=error):
        store.compare_and_swap(prior, payload)
    assert api.calls == []


@pytest.mark.parametrize(
    "changes,error",
    [
        ({"schema_version": 2}, "invalid_document"),
        ({"unknown": "secret"}, "invalid_document"),
        ({"database_sha256": "0" * 64}, "checksum_mismatch"),
        ({"database_base64": "@@secret@@"}, "invalid_encoding"),
        ({"database_base64": base64.b64encode(b"secret").decode()}, "invalid_database"),
    ],
)
def test_corrupt_or_unknown_documents_fail_closed_without_echoing_contents(setup, changes, error):
    store, api, initial, _ = setup
    store.compare_and_swap(store.load(), initial)
    document = json.loads(api.document)
    document.update(changes)
    api.document = json.dumps(document).encode()
    with pytest.raises(SharedStateError, match=error) as failure:
        store.load()
    assert "secret" not in str(failure.value)
    assert len(api.writes) == 1


@pytest.mark.parametrize(
    "changes,error",
    [
        ({"sha": "0" * 40}, "revision_mismatch"),
        ({"size": 1}, "size_mismatch"),
        ({"type": "symlink"}, "invalid_document"),
        ({"content": "@@secret@@"}, "invalid_encoding"),
        ({"path": "different.json"}, "invalid_document"),
    ],
)
def test_github_file_metadata_and_encoding_are_validated(setup, monkeypatch, changes, error):
    store, api, initial, _ = setup
    store.compare_and_swap(store.load(), initial)
    record = api.state_file("demo/state", "portfolio-agent-state")
    monkeypatch.setattr(api, "state_file", lambda *args: {**record, **changes})
    with pytest.raises(SharedStateError, match=error):
        store.load()


def test_read_only_cli_does_not_create_local_database_or_remote_file(
    setup, tmp_path, monkeypatch, capsys
):
    store, api, _, _ = setup
    local_path = tmp_path / "not-created.sqlite3"
    config = AgentConfig(state_path=local_path, shared_state=store.config)
    config_path = tmp_path / "shared.json"
    config_path.write_text(config.model_dump_json())
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: api)
    assert main(["--config", str(config_path), "shared-status"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["exists"] is False
    assert result["runtime_backend"] == "local_sqlite"
    assert not local_path.exists()
    assert api.writes == []
    with pytest.raises(SystemExit):
        main(["shared-status"])
    capsys.readouterr()


def test_status_exposes_metadata_only_and_cli_errors_are_safe(setup, tmp_path, monkeypatch, capsys):
    store, api, initial, _ = setup
    store.compare_and_swap(store.load(), initial)
    status = store.status()
    assert status["database_bytes"] == len(initial)
    assert "database" not in status
    assert "database_base64" not in status
    config_path = tmp_path / "shared.json"
    config_path.write_text(AgentConfig(shared_state=store.config).model_dump_json())
    api.metadata = api.metadata.model_copy(update={"private": False})
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: api)
    with pytest.raises(SystemExit) as error:
        main(["--config", str(config_path), "shared-status"])
    assert error.value.code == 2
    assert "shared_state_repository_unavailable" in capsys.readouterr().err


@pytest.mark.parametrize("branch", ["", "../state", "refs/heads/main", "bad?ref=main", "bad\nname"])
def test_shared_configuration_rejects_path_and_ref_injection(branch):
    with pytest.raises(ValidationError):
        SharedStateConfig(repository="demo/state", branch=branch)


def test_existing_configs_remain_local_and_shared_settings_round_trip():
    assert AgentConfig().shared_state is None
    config = AgentConfig(shared_state=SharedStateConfig(repository="demo/state"))
    assert AgentConfig.model_validate_json(config.model_dump_json()) == config
    with pytest.raises(ValidationError):
        SharedStateConfig.model_validate({"repository": "demo/state", "token": "secret"})


def test_missing_format_version_and_invalid_json_cannot_be_loaded_as_default_state(setup):
    store, api, initial, _ = setup
    store.compare_and_swap(store.load(), initial)
    document = json.loads(api.document)
    del document["schema_version"]
    for malformed in (json.dumps(document).encode(), b"secret invalid JSON"):
        api.document = malformed
        with pytest.raises(SharedStateError, match="invalid_document"):
            store.load()
    assert len(api.writes) == 1
