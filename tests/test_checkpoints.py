import base64
import json
import sqlite3

import pytest
from test_database import MemorySnapshots
from test_github import client
from test_shared import FakeStateAPI, blob_sha

from portfolio_agent.artifacts import (
    MAX_ARTIFACT_BYTES,
    ArtifactError,
    GitHubArtifactStore,
    LocalArtifactStore,
    StageArtifact,
    reference,
)
from portfolio_agent.checkpoints import Checkpoints
from portfolio_agent.cli import main
from portfolio_agent.config import AgentConfig, SharedStateConfig
from portfolio_agent.database import SharedDatabase
from portfolio_agent.github import GitHubClient, GitHubError
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.shared import GitHubSnapshotStore, SharedStateError, SnapshotCommitUncertain
from portfolio_agent.store import SQLiteStateStore
from portfolio_agent.worker import StageResult


class ArtifactAPI(FakeStateAPI):
    def __init__(self):
        super().__init__()
        self.artifacts = {}
        self.artifact_writes = 0
        self.lost_response = False
        self.reject_write = False

    def artifact_file(self, repository, branch, digest):
        if digest not in self.artifacts:
            raise GitHubError("github_not_found")
        value = self.artifacts[digest]
        return {
            "type": "file",
            "path": f"artifacts/{digest}.json",
            "encoding": "base64",
            "size": len(value),
            "sha": blob_sha(value),
            "content": base64.encodebytes(value).decode(),
        }

    def create_artifact_file(self, repository, branch, digest, content):
        self.artifact_writes += 1
        if self.reject_write:
            raise GitHubError("github_forbidden")
        if digest in self.artifacts:
            raise GitHubError("github_conflict")
        self.artifacts[digest] = base64.b64decode(content)
        if self.lost_response:
            raise GitHubError("github_request_failed")
        return {}


@pytest.fixture(params=[False, True], ids=["local", "shared"])
def checkpoints(request, tmp_path, clock):
    config = AgentConfig(
        state_path=tmp_path / "state.sqlite3", lease_seconds=10, retry_base_seconds=1
    )
    backend = MemorySnapshots() if request.param else None
    database = SharedDatabase(backend) if backend else None
    if backend:
        database.initialize(None, apply=True)
    store = SQLiteStateStore(config.state_path, database=database)
    scheduler = Scheduler(store, config, clock)
    refs = Checkpoints(config, store.database, clock)
    artifacts = LocalArtifactStore(tmp_path / "artifacts")
    task = scheduler.enqueue("owner/project", "initial")
    scheduler.decide(task.id, "ready")
    claim = scheduler.claim()
    return scheduler, refs, artifacts, claim, backend


def test_prepared_result_survives_worker_loss_without_stage_reexecution(checkpoints, clock):
    scheduler, refs, artifacts, claim, _ = checkpoints
    artifact = StageArtifact.create(claim, StageResult("completed", "durable-result"))
    ref = artifacts.put(artifact.encode())
    assert refs.prepared(claim, artifacts) is None  # A blob alone grants no progress.
    refs.register(claim, artifact, ref)
    refs.register(claim, artifact, ref)
    assert len(refs.records()) == len(refs.records(audit=True)) == 1
    assert scheduler.snapshot().tasks[claim.id].checkpoint == 0
    clock.advance(10)
    assert scheduler.claim() is None
    clock.advance(1)
    recovered = scheduler.claim()
    assert recovered.owner_token != claim.owner_token
    with pytest.raises(ValueError, match="ownership"):
        refs.register(claim, artifact, ref)
    saved = refs.prepared(recovered, artifacts)
    scheduler.finish(recovered, saved.result.stage_result())
    assert scheduler.snapshot().tasks[claim.id].outputs == {"0:analyze": "durable-result"}
    assert refs.prepared(scheduler.claim(), artifacts) is None


def test_checkpoint_rejects_changed_inputs_corruption_and_expired_owner(checkpoints, clock):
    scheduler, refs, artifacts, claim, _ = checkpoints
    artifact = StageArtifact.create(claim, StageResult("completed", "result"))
    ref = artifacts.put(artifact.encode())
    with pytest.raises(ArtifactError, match="reference_mismatch"):
        refs.register(claim, artifact, reference(b"different"))
    refs.register(claim, artifact, ref)
    changed = claim.model_copy(deep=True)
    changed.outputs["source-version"] = "changed"
    with pytest.raises(ArtifactError, match="input_mismatch"):
        refs.prepared(changed, artifacts)
    different = StageArtifact.create(claim, StageResult("completed", "other"))
    with pytest.raises(ArtifactError, match="conflict"):
        refs.register(claim, different, artifacts.put(different.encode()))
    (artifacts.path / f"{ref.digest}.json").write_bytes(b"corrupt")
    with pytest.raises(ArtifactError, match="integrity"):
        refs.prepared(claim, artifacts)
    clock.advance(10)
    with pytest.raises(ValueError, match="ownership"):
        refs.register(claim, artifact, ref)


@pytest.mark.parametrize("checkpoints", [True], indirect=True)
def test_uncertain_checkpoint_commit_can_be_inspected_without_repeating_work(checkpoints):
    scheduler, refs, artifacts, claim, backend = checkpoints
    artifact = StageArtifact.create(claim, StageResult("completed", "result"))
    ref = artifacts.put(artifact.encode())
    backend.uncertain = True
    with pytest.raises(SnapshotCommitUncertain):
        refs.register(claim, artifact, ref)
    backend.uncertain = False
    assert refs.prepared(claim, artifacts) == artifact
    assert scheduler.snapshot().tasks[claim.id].checkpoint == 0


@pytest.mark.parametrize("shared", [False, True])
def test_immutable_artifact_roundtrip_and_corruption(tmp_path, shared):
    api = ArtifactAPI()
    store = (
        GitHubArtifactStore(SharedStateConfig(repository="demo/state"), api)
        if shared
        else LocalArtifactStore(tmp_path)
    )
    value = b'{"schema":1}'
    ref = store.put(value)
    assert store.put(value) == ref
    assert store.get(ref) == value
    if shared:
        assert api.artifact_writes == 1
        api.artifacts[ref.digest] = b"corrupt"
    else:
        (tmp_path / f"{ref.digest}.json").write_bytes(b"corrupt")
    with pytest.raises(ArtifactError, match="integrity"):
        store.put(value)
    with pytest.raises(ArtifactError, match="too_large"):
        store.put(b"x" * (MAX_ARTIFACT_BYTES + 1))


def test_artifact_lost_reply_is_verified_but_failed_write_is_not_retried():
    api = ArtifactAPI()
    store = GitHubArtifactStore(SharedStateConfig(repository="demo/state"), api)
    api.lost_response = True
    assert store.get(store.put(b"durable")) == b"durable"
    api.reject_write = True
    with pytest.raises(ArtifactError, match="commit_uncertain"):
        store.put(b"different")
    assert api.artifact_writes == 2
    api.metadata = api.metadata.model_copy(update={"private": False})
    with pytest.raises(SharedStateError):
        store.put(b"public forbidden")
    assert api.artifact_writes == 2


def test_artifact_api_fixed_path_and_create_only():
    api = client({}, {})
    digest = "a" * 64
    api.artifact_file("demo/state", "state-branch", digest)
    api.create_artifact_file("demo/state", "state-branch", digest, "eA==")
    read, write = [row[0] for row in api._opener.requests]
    assert read.full_url.endswith(f"/artifacts/{digest}.json?ref=state-branch")
    assert write.method == "PUT"
    assert json.loads(write.data) == {
        "branch": "state-branch",
        "content": "eA==",
        "message": f"Store immutable stage artifact {digest}",
    }


def test_readonly_checkpoint_inspection_and_schema_backup(tmp_path, capsys):
    path = tmp_path / "state.sqlite3"
    assert main(["--state", str(path), "checkpoints"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert not path.exists()
    config = AgentConfig(state_path=path)
    store = SQLiteStateStore(path)
    refs = Checkpoints(config, store.database)
    assert len(list(tmp_path.glob("*.before-checkpoints-*.sqlite3"))) == 1
    assert refs.records(audit=True) == []
    Checkpoints(config, store.database)
    assert len(list(tmp_path.glob("*.before-checkpoints-*.sqlite3"))) == 1
    with sqlite3.connect(path) as db:
        db.execute("UPDATE checkpoint_schema SET version=2")
    with pytest.raises(ValueError, match="unsupported"):
        Checkpoints(config, store.database)


def test_shared_cli_lifecycle_persists_remote_artifacts_only(tmp_path, capsys, monkeypatch):
    api = ArtifactAPI()
    config = AgentConfig(
        state_path=tmp_path / "must-not-exist.sqlite3",
        shared_state=SharedStateConfig(repository="demo/state"),
    )
    database = SharedDatabase(GitHubSnapshotStore(config.shared_state, api))
    database.initialize(None, apply=True)
    config_path = tmp_path / "config.json"
    config_path.write_text(config.model_dump_json())
    monkeypatch.setattr(GitHubClient, "from_environment", lambda **kwargs: api)
    options = ["--config", str(config_path), "--shared"]
    main([*options, "enqueue", "owner/project", "--key", "initial"])
    task_id = json.loads(capsys.readouterr().out)["id"]
    for decision in ("ready", "approve"):
        main([*options, decision, task_id])
        capsys.readouterr()
        main([*options, "run"])
        capsys.readouterr()
    main([*options, "status"])
    assert json.loads(capsys.readouterr().out)[0]["state"] == "COMPLETED"
    main([*options, "checkpoints"])
    assert len(json.loads(capsys.readouterr().out)) == 3
    assert len(api.artifacts) == api.artifact_writes == 3
    assert not config.state_path.exists()
    assert not (tmp_path / "artifacts").exists()


@pytest.mark.parametrize("checkpoints", [True], indirect=True)
@pytest.mark.parametrize("mutation", ["version", "missing_table", "invalid_reference"])
def test_shared_checkpoint_schema_and_reference_corruption_fail_closed(checkpoints, mutation):
    _, refs, artifacts, claim, backend = checkpoints
    artifact = StageArtifact.create(claim, StageResult("completed"))
    refs.register(claim, artifact, artifacts.put(artifact.encode()))
    prior = backend.current
    with pytest.raises(SharedStateError), refs.database.transaction() as db:
        if mutation == "version":
            db.execute("UPDATE checkpoint_schema SET version=2")
        elif mutation == "missing_table":
            db.execute("DROP TABLE checkpoint_audit")
        else:
            db.execute("UPDATE stage_checkpoints SET artifact_hash='invalid'")
    assert backend.current == prior
