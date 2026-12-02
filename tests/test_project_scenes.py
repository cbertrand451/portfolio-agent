import hashlib
import json

import pytest
from PIL import Image
from pydantic import ValidationError
from test_pages import reviewed_source as reviewed_source

from portfolio_agent.artwork import ArtworkLibrary
from portfolio_agent.cli import main
from portfolio_agent.page_context import draft_content_digest
from portfolio_agent.pages import PageError, demo_page
from portfolio_agent.project_direction import ProjectBindings, ProjectHotspot, propose_direction
from portfolio_agent.project_scenes import (
    ProjectScene,
    build_project_demo,
    build_project_scene,
    load_project_bindings,
    project_bindings_template,
    read_project_scene,
)


@pytest.mark.parametrize(
    "example,composition",
    [
        ("python_cli", "terminal_station"),
        ("node_service", "container_shelf"),
        ("injection_notebook", "notebook_desk"),
    ],
)
def test_project_direction_uses_selected_evidence_and_preserves_source(
    tmp_path, example, composition
):
    output = tmp_path / example
    result = build_project_demo(output, example)
    manifest, payloads = read_project_scene(output)
    model = ProjectScene.model_validate_json(payloads["project.json"])
    assert result["composition"] == model.direction.composition == composition
    assert manifest.origin == "synthetic_demo" and not manifest.publication_authorized
    assert model.source.draft == demo_page(example).draft
    assert model.direction.status == "proposed"
    assert model.direction.draft_content_sha256 == draft_content_digest(model.source.draft)
    assert json.loads(payloads["reader/page.json"])["draft"] == model.source.draft.model_dump(
        mode="json"
    )
    assert b'class="hero-lettering"' in payloads["index.html"]
    assert b"Synthetic example" in payloads["index.html"]
    assert all(
        question.replace("'", "&#x27;").encode() in payloads["index.html"]
        for question in model.source.draft.clarification_questions
    )


def test_distinct_compositions_and_name_is_not_a_classifier(tmp_path):
    art, markup = set(), set()
    for example in ("python_cli", "node_service", "injection_notebook"):
        build_project_demo(tmp_path / example, example)
        _, payloads = read_project_scene(tmp_path / example)
        art.add(hashlib.sha256(payloads["assets/scene.svg"]).hexdigest())
        markup.add(json.loads(payloads["direction.json"])["composition"])
    assert len(art) == len(markup) == 3
    page = demo_page("python_cli")
    source = page.draft.source.model_copy(update={"repository": "demo/notebook-docker-agent"})
    changed = page.model_copy(update={"draft": page.draft.model_copy(update={"source": source})})
    assert propose_direction(changed).composition == "terminal_station"


def custom_art(library_path, source, project):
    Image.new("RGB", (320, 200), "#79b5ac").save(source)
    library = ArtworkLibrary(library_path)
    record = library.import_file(
        source,
        key="room",
        project=project,
        role="hero_scene",
        creator="Synthetic fixture",
        alt_text="Example custom pixel room",
        license="MIT",
    )
    return library, record


def test_custom_art_has_no_automatic_hotspots_then_accepts_exact_bindings(tmp_path):
    library, record = custom_art(
        tmp_path / "library", tmp_path / "room.png", "benchmark/python_cli"
    )
    output = tmp_path / "plain"
    build_project_demo(output, library=library.root)
    _, payloads = read_project_scene(output)
    assert b'class="scene-hotspot' not in payloads["index.html"]
    template = project_bindings_template(output)
    with pytest.raises(ValidationError):
        ProjectBindings.model_validate(template)
    model = ProjectScene.model_validate_json(payloads["project.json"])
    template["hotspots"] = [
        {
            "key": "primary",
            "target": "facts",
            "x": 30,
            "y": 30,
            "width": 60,
            "height": 40,
            "fact_ids": [model.direction.fact_ids[0]],
        }
    ]
    path = tmp_path / "bindings.json"
    path.write_text(json.dumps(template), encoding="utf-8-sig")
    bindings = load_project_bindings(path)
    build_project_demo(tmp_path / "bound", library=library.root, bindings=bindings)
    _, bound = read_project_scene(tmp_path / "bound")
    assert b'class="scene-hotspot project-hotspot' in bound["index.html"]
    assert bound["assets/" + record.filename] == source_bytes(library, record)
    assert bindings.status == "proposed"
    for update in (
        {"scene_asset_id": "0" * 64},
        {"draft_content_sha256": "0" * 64},
        {"hotspots": (bindings.hotspots[0].model_copy(update={"fact_ids": ("0" * 64,)}),)},
    ):
        with pytest.raises(PageError, match="source_or_asset_mismatch"):
            build_project_demo(
                tmp_path / "bad", library=library.root, bindings=bindings.model_copy(update=update)
            )
        assert not (tmp_path / "bad").exists()


def source_bytes(library, record):
    return library.get(record.id)[1]


def test_binding_geometry_bounds_overlap_and_unknown_targets():
    good = {"key": "primary", "target": "reader", "x": 10, "y": 10, "width": 40, "height": 30}
    for update in (
        {"x": 300},
        {"width": 1},
        {"target": "https://untrusted.example"},
        {"fact_ids": ("a" * 64,)},
    ):
        with pytest.raises(ValidationError):
            ProjectHotspot(**{**good, **update})
    first = ProjectHotspot(**good)
    second = first.model_copy(update={"key": "secondary", "x": 20})
    with pytest.raises(ValidationError):
        ProjectBindings(
            scene_asset_id="a" * 64, draft_content_sha256="b" * 64, hotspots=(first, second)
        )


def test_existing_output_and_tampering_never_transfer_source_identity(tmp_path):
    output = tmp_path / "project"
    build_project_demo(output)
    before = (output / "manifest.json").read_bytes()
    with pytest.raises(PageError, match="output_exists"):
        build_project_demo(output)
    assert (output / "manifest.json").read_bytes() == before
    (output / "reader/index.html").write_bytes(b"changed")
    with pytest.raises(PageError, match="integrity_mismatch"):
        read_project_scene(output)
    manifest = json.loads(before)
    manifest["files"][0]["path"] = "../../outside"
    (output / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(PageError, match="invalid_manifest"):
        read_project_scene(output)


def test_real_project_build_is_readonly_and_requires_completed_content(reviewed_source, tmp_path):
    config, scheduler, runner, jobs, parent, backend = reviewed_source
    task = jobs.enqueue(parent.id, "project-scene", targets=("case_study",))
    output = tmp_path / "project"
    with pytest.raises(PageError, match="completed_content_review"):
        build_project_scene(task.id, config, jobs.database, jobs.artifacts, output)
    scheduler.decide(task.id, "ready")
    runner.run()
    with pytest.raises(PageError, match="completed_content_review"):
        build_project_scene(task.id, config, jobs.database, jobs.artifacts, output)
    review = jobs.report(task.id)
    jobs.approve(task.id, review["draft_sha256"])
    runner.run()
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    build_project_scene(task.id, config, jobs.database, jobs.artifacts, output)
    manifest, payloads = read_project_scene(output)
    model = ProjectScene.model_validate_json(payloads["project.json"])
    assert manifest.origin == "approved_generation"
    assert model.source.generation_task_id == task.id
    assert model.source.approved_draft_sha256 == review["draft_sha256"]
    assert scheduler.snapshot().model_dump_json() == before
    if backend:
        assert backend.saves == saves


def test_card_only_task_cannot_create_project_scene(reviewed_source, tmp_path):
    config, scheduler, runner, jobs, parent, _ = reviewed_source
    task = jobs.enqueue(parent.id, "only-card", targets=("card",))
    scheduler.decide(task.id, "ready")
    runner.run()
    jobs.approve(task.id, jobs.report(task.id)["draft_sha256"])
    runner.run()
    with pytest.raises(PageError, match="out_of_scope"):
        build_project_scene(task.id, config, jobs.database, jobs.artifacts, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def test_project_demo_cli_uses_no_state_or_network(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "portfolio_agent.cli.GitHubClient.from_environment", lambda **kwargs: pytest.fail("network")
    )
    assert main(["project-scene-demo", "--output", "project"]) == 0
    assert json.loads(capsys.readouterr().out)["publication_authorized"] is False
    assert main(["verify-project-scene", "project"]) == 0
    assert json.loads(capsys.readouterr().out)["integrity_valid"] is True
    assert not (tmp_path / ".portfolio-agent").exists()


def test_project_identity_read_must_match_verified_snapshot(tmp_path, monkeypatch):
    from portfolio_agent import project_scenes

    output = tmp_path / "project"
    build_project_demo(output)
    original = project_scenes._bounded_file
    reads = 0

    def changed_once(path, maximum):
        nonlocal reads
        value = original(path, maximum)
        if path.name == "project.json":
            reads += 1
            if reads == 1:
                return json.dumps(json.loads(value)).encode()
        return value

    monkeypatch.setattr(project_scenes, "_bounded_file", changed_once)
    with pytest.raises(PageError, match="source_changed"):
        read_project_scene(output)
