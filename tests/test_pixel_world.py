"""Declarative artwork, visual memory, package boundaries and real interaction evidence."""

import json
import os
from io import BytesIO

import pytest
from PIL import Image
from pydantic import ValidationError
from test_design_reviews import design_runtime as design_runtime
from test_design_reviews import rehash_file
from test_pages import reviewed_source as reviewed_source

from portfolio_agent.art_generation import generate_artwork
from portfolio_agent.artwork import ArtworkLibrary
from portfolio_agent.frontend import package_digest
from portfolio_agent.pages import PageError
from portfolio_agent.pixel_drawing import PixelDrawing, render_drawing
from portfolio_agent.pixel_examples import study_world
from portfolio_agent.pixel_review import (
    PixelEvaluation,
    PixelEvaluationReceipt,
    evaluate_pixels,
    evaluation_template,
    refine_pixels,
)
from portfolio_agent.project_frontend import validate_project_scene
from portfolio_agent.project_scenes import (
    build_project_demo,
    build_project_scene,
    read_project_scene,
)
from portfolio_agent.scene_reviews import SceneReviews
from portfolio_agent.visual_memory import VisualMemory, VisualReference


def test_transparent_atlas_is_deterministic_and_frames_are_real_pixels():
    drawing = study_world().layers[3].drawing
    data = render_drawing(drawing)
    assert data == render_drawing(drawing)
    with Image.open(BytesIO(data)) as image:
        assert image.size == (640, 200) and image.mode == "RGBA"
        assert image.getpixel((0, 0))[3] == 0
        assert image.getpixel((44, 85)) != image.getpixel((364, 85))


@pytest.mark.parametrize(
    "change",
    [
        {"width": 0},
        {"width": True},
        {"frames": [[]] * 17},
        {"palette": {"ink": "url(https://example.com)"}},
        {"frames": [[{"points": [[0, 0], [511, 511]], "color": "ink"}]]},
        {"frames": [[{"points": [[0, 0], [1, 1]], "color": "missing"}]]},
        {"script": "__import__('os').system('echo unsafe')"},
    ],
)
def test_recipe_rejects_unbounded_or_executable_input(change):
    data = study_world().layers[0].drawing.model_dump(mode="json")
    with pytest.raises(ValidationError):
        PixelDrawing.model_validate({**data, **change})


def test_real_provider_preserves_request_provenance_and_replacement_rules(tmp_path):
    library = ArtworkLibrary(tmp_path / "artwork")
    drawing = study_world().layers[3].drawing
    kwargs = dict(key="lamp", project="demo/study", role="reference", prompt="Original lamp")
    record = generate_artwork(library, drawing=drawing, **kwargs)
    assert record.provider == "procedural-pixel-v1"
    assert json.loads(record.request_json)["drawing"] == drawing.model_dump(mode="json")
    assert library.get(record.id)[1] == render_drawing(drawing)
    changed = drawing.model_copy(update={"frame_ms": 400})
    with pytest.raises(PageError, match="replacement_requires_current_id"):
        generate_artwork(library, drawing=changed, **kwargs)
    new = generate_artwork(library, drawing=changed, replace_id=record.id, **kwargs)
    assert new.id != record.id and library.get(record.id)[0] == record


def test_visual_memory_history_scopes_and_stale_writes(tmp_path):
    memory = VisualMemory(tmp_path / "memory")
    first = memory.initialize()
    palette = VisualReference(
        key="materials", kind="palette", description="Study colors", colors=("#141e28", "#edbb6e")
    )
    second = memory.append(palette, first.revision)
    with pytest.raises(PageError, match="stale_revision"):
        memory.append(palette, first.revision)
    accepted = palette.model_copy(update={"status": "accepted", "decision_note": "User selected."})
    with pytest.raises(PageError, match="explicit_decision"):
        memory.append(accepted, second.revision)
    third = memory.append(accepted, second.revision, decision=True)
    scoped = palette.model_copy(
        update={
            "project": "demo/study",
            "status": "rejected",
            "decision_note": "Different project palette.",
        }
    )
    memory.append(scoped, third.revision, decision=True)
    assert memory.brief("demo/study")["items"][0]["status"] == "rejected"
    assert memory.brief("demo/other")["items"][0]["status"] == "accepted"
    assert len(memory.read().history) == 3
    assert not (memory.root / ".catalog-lock").exists()


def test_visual_memory_resolves_exact_artwork_and_rejects_corrupt_history(tmp_path):
    memory = VisualMemory(tmp_path / "memory")
    first = memory.initialize()
    item = VisualReference(
        key="missing", kind="artwork", description="Missing asset", asset_ids=("0" * 64,)
    )
    with pytest.raises(PageError):
        memory.append(item, first.revision)
    assert memory.read() == first
    row = {"item": item.model_dump(mode="json"), "previous": "0" * 64}
    (memory.root / "catalog.json").write_text(json.dumps({"history": [row]}))
    with pytest.raises(ValidationError):
        memory.read()


def test_new_world_package_preserves_old_contract_and_is_reproducible(tmp_path):
    legacy, world, other = (tmp_path / name for name in ("legacy", "world", "other"))
    build_project_demo(legacy)
    build_project_demo(world, world=study_world())
    build_project_demo(other, world=study_world())
    old_manifest, old = read_project_scene(legacy)
    manifest, payloads = read_project_scene(world)
    assert old_manifest.contract == "pixel-project-preview-v1"
    assert manifest.contract == "pixel-project-preview-v2"
    assert b"script-src" not in old["index.html"] and "assets/pixel-world.js" not in old
    assert b"script-src" in payloads["index.html"] and b"integrity=" in payloads["index.html"]
    assert package_digest(payloads) == package_digest(read_project_scene(other)[1])
    assert payloads["reader/index.html"] == old["reader/index.html"]


def test_world_preserves_exact_user_sprite_sheet_and_provenance(tmp_path):
    from portfolio_agent.pixel_world import PixelWorld, WorldLayer

    source = tmp_path / "manual.png"
    image = Image.new("RGBA", (32, 16), (0, 0, 0, 0))
    image.putpixel((17, 3), (237, 187, 110, 255))
    image.save(source)
    original = source.read_bytes()
    library = ArtworkLibrary(tmp_path / "artwork")
    record = library.import_file(
        source,
        key="manual-lamp",
        project="benchmark/python_cli",
        role="reference",
        creator="User test fixture",
        alt_text="Original lamp atlas",
        license="MIT",
    )
    world = PixelWorld(
        mood="Original user art",
        layers=(
            WorldLayer(
                key="manual-lamp",
                asset_id=record.id,
                width=16,
                height=16,
                frames=2,
                behavior="toggle",
            ),
        ),
    )
    build_project_demo(tmp_path / "world", world=world, library=library.root)
    _, payloads = read_project_scene(tmp_path / "world")
    assert payloads["assets/world-manual-lamp.png"] == original
    assert library.get(record.id)[1] == source.read_bytes() == original
    assert record.origin == "user_created" and record.id.encode() in payloads["artwork.json"]


@pytest.mark.parametrize("name", ["assets/pixel-world.js", "assets/world-lamp.png", "world.json"])
def test_rehashed_world_assets_must_still_match_canonical_source(tmp_path, name):
    build_project_demo(tmp_path / "world", world=study_world())
    value = (tmp_path / "world" / name).read_bytes() + b" "
    rehash_file(tmp_path / "world", name, value)
    with pytest.raises(PageError, match="canonical_mismatch"):
        read_project_scene(tmp_path / "world")


def test_world_enters_existing_review_source_boundary(design_runtime, tmp_path):
    config, _, reader_service, reader, _ = design_runtime
    task = json.loads((reader / "page.json").read_bytes())["generation_task_id"]
    output = tmp_path / "world"
    build_project_scene(
        task, config, reader_service.database, reader_service.artifacts, output, world=study_world()
    )
    service = SceneReviews(config, reader_service.database, reader_service.artifacts)
    assert service._package(output)[2] == package_digest(read_project_scene(output)[1])
    assert service.status(output)["state"] == "not_registered"
    rehash_file(output, "index.html", (output / "index.html").read_bytes() + b"<script></script>")
    with pytest.raises(PageError, match="renderer_mismatch"):
        service._package(output)


@pytest.mark.skipif(os.environ.get("PORTFOLIO_BROWSER_TESTS") != "1", reason="real Chromium opt-in")
def test_real_world_evidence_evaluation_and_refinement(tmp_path):
    directory, checks = tmp_path / "world", tmp_path / "checks"
    build_project_demo(directory, world=study_world())
    report = validate_project_scene(directory, checks)
    assert report.contract == "pixel-project-frontend-validation-v2"
    assert len(report.world_evidence) == 2
    evaluation = evaluation_template(directory, checks)
    evaluation.update(
        inspection_statement="Synthetic test of evidence binding, not an art review.",
        findings=[
            {
                "criterion": "palette",
                "observation": "Test fixture palette.",
                "proposed_change": "Test a different material palette.",
            }
        ],
    )
    receipt = evaluate_pixels(
        directory, checks, PixelEvaluation.model_validate(evaluation), tmp_path / "receipt.json"
    )
    assert receipt.round == 1 and not receipt.publication_authorized
    world_path = tmp_path / "next.json"
    changed = study_world().model_dump(mode="json")
    changed["layers"][0]["drawing"]["palette"]["wall"] = "#36413e"
    world_path.write_text(json.dumps(changed))
    run = refine_pixels(tmp_path / "receipt.json", world_path, tmp_path / "round2")
    assert run["round"] == 2 and run["state"] == "awaiting_visual_evaluation"
    # Pixel evidence cannot be replaced after an evaluation has been prepared.
    image = checks / "390.png"
    image.write_bytes(image.read_bytes() + b"tampered")
    with pytest.raises(PageError, match="screenshot_changed"):
        evaluation_template(directory, checks)


def test_refinement_budget_and_receipt_lineage():
    evaluation = PixelEvaluation(
        package_sha256="a" * 64,
        validation_sha256="b" * 64,
        inspected_images=("390.png", "1280.png"),
        inspection_statement="Test only",
        disposition="revise",
        findings=({"criterion": "lighting", "observation": "Test", "proposed_change": "Test"},),
    )
    first = PixelEvaluationReceipt(
        package_directory="first", checks_directory="checks", evaluation=evaluation, round=1
    )
    second = first.model_copy(update={"round": 2, "previous": first})
    third = first.model_copy(update={"round": 3, "previous": second})
    with pytest.raises(ValidationError):
        PixelEvaluationReceipt.model_validate({**third.model_dump(), "round": 4})
    with pytest.raises(ValidationError):
        PixelEvaluationReceipt.model_validate({**first.model_dump(), "round": 2})


@pytest.mark.skipif(os.environ.get("PORTFOLIO_BROWSER_TESTS") != "1", reason="real Chromium opt-in")
def test_world_browser_failure_cannot_create_successful_evidence(tmp_path):
    output = tmp_path / "world"
    build_project_demo(output, world=study_world())
    document = (
        (output / "index.html")
        .read_bytes()
        .replace(b'class="world-toggle"', b'class="world-toggle" disabled')
    )
    rehash_file(output, "index.html", document)
    with pytest.raises(PageError, match="browser_check_failed"):
        validate_project_scene(output, tmp_path / "failed")
    assert not (tmp_path / "failed/validation.json").exists()
