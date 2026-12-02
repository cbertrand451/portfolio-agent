import json

import pytest
from pydantic import ValidationError
from test_database import MemorySnapshots

from portfolio_agent.art_generation import generate_artwork, parse_artwork_request
from portfolio_agent.artwork import ArtworkLibrary, identity
from portfolio_agent.cli import main
from portfolio_agent.config import AgentConfig
from portfolio_agent.database import LocalDatabase, SharedDatabase, validate_database
from portfolio_agent.feedback import FeedbackError, FeedbackMemory, Preference
from portfolio_agent.shared import SharedStateError, SnapshotCommitUncertain
from portfolio_agent.store import SQLiteStateStore


@pytest.fixture(params=[False, True], ids=["local", "shared"])
def memory(tmp_path, request):
    config = AgentConfig(state_path=tmp_path / "state.sqlite3")
    backend = MemorySnapshots() if request.param else None
    database = SharedDatabase(backend) if backend else LocalDatabase(config.state_path)
    if backend:
        database.initialize(None, apply=True)
    SQLiteStateStore(config.state_path, database=database)
    return FeedbackMemory(config, database, clock=lambda: 100), backend


def add(memory, **values):
    pref = Preference(category="visual", key="mood", disposition="prefer", **values)
    return memory.record(pref, memory.history()["revision"], apply=True)


def item(memory, project="owner/project", target="card", key="mood"):
    return next(i for i in memory.brief(project, target).items if i.key == key)


def test_preview_is_read_only_and_baseline_preserves_user_direction(memory):
    service, backend = memory
    initial = service.history()
    saves = backend.saves if backend else 0
    result = service.record(
        Preference(category="visual", key="mood", disposition="avoid", value="Generic rooms"),
        initial["revision"],
    )
    assert result["apply_required"] and not result["changed"]
    assert not result["publication_authorized"] and service.history() == initial
    assert not backend or backend.saves == saves
    brief = service.brief("owner/project", "card")
    assert "Fine, visible crisp pixels" in next(
        i.value for i in brief.items if i.key == "pixel_detail"
    )
    assert "title centered" in next(i.value for i in brief.items if i.key == "collectible_card")
    assert "Cozy is optional" in item(service).value
    assert "main portfolio" in next(i.value for i in brief.items if i.key == "final_reference")


def test_scoping_history_retraction_and_cas(memory):
    service, _ = memory
    empty = service.history()["revision"]
    first = add(service, value="Global")
    add(service, value="Global card", target="card")
    add(service, value="Project", repository="owner/project")
    add(service, value="Project card", repository="OWNER/PROJECT", target="card")
    assert item(service).value == "Project card"
    assert item(service, target="case_study").value == "Project"
    assert item(service, project="owner/other").value == "Global card"
    assert item(service, project="owner/other", target="case_study").value == "Global"
    with pytest.raises(FeedbackError, match="revision_changed"):
        service.record(
            Preference(category="visual", key="x", disposition="prefer", value="x"),
            empty,
            apply=True,
        )
    retract = Preference(
        category="visual",
        key="mood",
        disposition="retract",
        repository="owner/project",
        target="card",
    )
    service.record(retract, service.history()["revision"], apply=True)
    assert item(service).value == "Project"
    assert len(service.history()["entries"]) == 5
    assert service.history()["entries"][0]["entry_sha256"] == first["entry_sha256"]
    previous = service.history()
    assert not service.record(retract, previous["revision"], apply=True)["changed"]
    assert service.history() == previous


def test_rejected_reference_and_style_provenance(memory, tmp_path):
    service, _ = memory
    library = ArtworkLibrary(tmp_path / "art")
    old = generate_artwork(
        library, key="legacy", project="owner/project", role="hero_scene", prompt="Original"
    )
    legacy = json.loads(old.request_json)
    assert legacy["contract"] == "pixel-artwork-request-v1"
    assert identity(parse_artwork_request(legacy).model_dump()) == old.request_sha256
    pref = Preference(
        category="visual",
        key="rejected_room",
        disposition="avoid",
        value="Repeated room",
        references=(old.id,),
    )
    service.record(pref, service.history()["revision"], apply=True)
    brief = service.brief("owner/project", "card")
    with pytest.raises(ValidationError, match="rejected artwork"):
        generate_artwork(
            library,
            key="bad",
            project="owner/project",
            role="hero_scene",
            prompt="Test",
            references=(old.id,),
            style_brief=brief,
        )
    new = generate_artwork(
        library,
        key="new",
        project="owner/project",
        role="hero_scene",
        prompt="Test",
        style_brief=brief,
    )
    request = json.loads(new.request_json)
    assert request["style_brief"]["memory_revision"] == brief.memory_revision
    assert request["contract"] == "pixel-artwork-request-v2"
    assert library.get(new.id)[0] == new and library.get(old.id)[0] == old
    with pytest.raises(ValidationError, match="project mismatch"):
        generate_artwork(
            library,
            key="wrong",
            project="owner/other",
            role="hero_scene",
            prompt="Test",
            style_brief=brief,
        )


def test_invalid_history_is_rejected(memory):
    service, _ = memory
    add(service, value="Dramatic")
    with service.database.transaction() as db:
        assert "feedback_schema" in validate_database(db)
        db.execute("UPDATE feedback_entries SET entry_sha256=?", ("0" * 64,))
        with pytest.raises(SharedStateError, match="invalid_feedback"):
            validate_database(db)
        # Roll back the intentional corrupt edit rather than send it to shared storage.
        db.rollback()


def test_uncertain_shared_commit_is_recoverable(memory):
    service, backend = memory
    if backend is None:
        pytest.skip("shared acknowledgement only")
    backend.uncertain = True
    with pytest.raises(SnapshotCommitUncertain):
        add(service, value="Dramatic")
    backend.uncertain = False
    assert item(service).value == "Dramatic"
    assert not add(service, value="Dramatic")["changed"]


def test_cli_records_only_explicit_feedback_and_exports_brief(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])
    state = tmp_path / "state.sqlite3"
    args = ["--state", str(state)]
    assert main([*args, "status"]) == 0
    capsys.readouterr()
    assert main([*args, "feedback-history"]) == 0
    revision = json.loads(capsys.readouterr().out)["revision"]
    path = tmp_path / "feedback.json"
    path.write_text(
        json.dumps(
            dict(
                category="layout",
                key="card_description",
                disposition="prefer",
                value="Below the card",
                target="card",
            )
        )
    )
    assert (
        main([*args, "record-feedback", "--file", str(path), "--revision", revision, "--apply"])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["changed"]
    assert main([*args, "style-brief", "owner/project", "--target", "card"]) == 0
    brief = json.loads(capsys.readouterr().out)
    assert (
        next(i for i in brief["items"] if i["key"] == "card_description")["value"]
        == "Below the card"
    )
    assert not brief["publication_authorized"]


@pytest.mark.parametrize(
    "values",
    [
        dict(value=""),
        dict(value="\x1b[31m"),
        dict(value="x", disposition="retract"),
        dict(references=("x",)),
    ],
)
def test_feedback_input_validation(values):
    with pytest.raises(ValidationError):
        Preference.model_validate(
            {
                "category": "visual",
                "key": "mood",
                "disposition": "prefer",
                "value": "Fine",
                **values,
            }
        )
