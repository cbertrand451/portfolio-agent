import hashlib
import json

import pytest
from test_design_reviews import design_runtime as design_runtime
from test_design_reviews import rehash_file
from test_pages import reviewed_source as reviewed_source

from portfolio_agent.cli import main
from portfolio_agent.database import validate_database
from portfolio_agent.design_models import ViewportCheck
from portfolio_agent.frontend import package_digest
from portfolio_agent.pages import PageError
from portfolio_agent.project_frontend import ProjectFrontendReport
from portfolio_agent.project_scenes import (
    build_project_demo,
    build_project_scene,
    read_project_scene,
)
from portfolio_agent.scene_reviews import SceneDesignReview, SceneReviews
from portfolio_agent.shared import SharedStateError, SnapshotCommitUncertain


def fake_scene_validation(directory, output):
    return ProjectFrontendReport(
        package_sha256=package_digest(read_project_scene(directory)[1]),
        browser_version="1.2.3",
        viewports=tuple(
            ViewportCheck(width=w, height=h, screenshot_sha256="a" * 64, screenshot_bytes=1)
            for w, h in ((390, 844), (1280, 900))
        ),
    )


@pytest.fixture
def scene_runtime(design_runtime, tmp_path, monkeypatch):
    config, scheduler, reader_service, reader, backend = design_runtime
    task_id = json.loads((reader / "page.json").read_bytes())["generation_task_id"]
    output = tmp_path / "scene"
    build_project_scene(task_id, config, reader_service.database, reader_service.artifacts, output)
    service = SceneReviews(config, reader_service.database, reader_service.artifacts)
    monkeypatch.setattr(
        "portfolio_agent.scene_reviews.validate_project_scene", fake_scene_validation
    )
    return config, scheduler, service, output, backend, reader_service, reader


def test_scene_review_is_durable_idempotent_and_independent(scene_runtime, tmp_path):
    config, scheduler, service, output, backend, reader_service, reader = scene_runtime
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    assert service.status(output)["state"] == "not_registered"
    if backend:
        assert backend.saves == saves
    review = service.prepare(output, tmp_path / "checks")
    assert isinstance(review, SceneDesignReview)
    assert review.state == "awaiting_design_review" and review.asset_ids == ()
    assert review.validation.package_sha256 == review.package_sha256
    assert service.prepare(output, tmp_path / "duplicate") == review
    if backend:
        assert backend.saves == saves + 1
    else:
        assert len(list(config.state_path.parent.glob("*.before-scene-design-reviews-*"))) == 1
    assert reader_service.status(reader)["state"] == "not_registered"
    reader_receipt = reader_service.prepare(reader, tmp_path / "reader-checks")
    reader_service.decide(reader, reader_receipt.package_sha256, "approved")
    assert service.status(output)["state"] == "awaiting_design_review"
    assert scheduler.snapshot().model_dump_json() == before
    with service.database.transaction(readonly=True) as db:
        assert {"design_reviews", "scene_design_reviews"} <= set(validate_database(db))
        assert [r[0] for r in db.execute("SELECT event FROM scene_design_audit")] == ["prepared"]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_scene_decisions_are_exact_once_and_never_publish(scene_runtime, tmp_path, decision):
    _, scheduler, service, output, _, _, _ = scene_runtime
    before = scheduler.snapshot().model_dump_json()
    review = service.prepare(output, tmp_path / "checks")
    with pytest.raises(PageError, match="digest_mismatch"):
        service.decide(output, "0" * 64, decision)
    receipt = service.decide(output, review.package_sha256, decision)
    assert receipt.state == decision and receipt.publication_authorized is False
    assert receipt.contract == "pixel-project-design-review-v1"
    assert service.prepare(output, tmp_path / "duplicate") == receipt
    assert SceneReviews(service.config, service.database, service.artifacts).status(
        output
    ) == receipt.model_dump(mode="json")
    with pytest.raises(PageError, match="not_pending"):
        service.decide(output, review.package_sha256, decision)
    assert scheduler.snapshot().model_dump_json() == before
    with service.database.transaction(readonly=True) as db:
        assert [
            r[0] for r in db.execute("SELECT event FROM scene_design_audit ORDER BY sequence")
        ] == ["prepared", decision]


@pytest.mark.parametrize(
    "name", ["index.html", "assets/styles.css", "assets/scene.svg", "assets/title.svg"]
)
def test_rehashed_scene_render_changes_cannot_be_approved(scene_runtime, tmp_path, name):
    _, _, service, output, _, _, _ = scene_runtime
    value = (output / name).read_bytes() + b"\n<!-- Untrusted addition -->"
    rehash_file(output, name, value)
    with pytest.raises(PageError, match="renderer_mismatch"):
        service.prepare(output, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()
    assert service.status(output)["state"] == "not_registered"


def test_rehashed_nested_reader_cannot_bypass_review(scene_runtime, tmp_path):
    _, _, service, output, _, _, _ = scene_runtime
    value = (output / "reader/index.html").read_bytes() + b"\nInvented reader content"
    rehash_file(output / "reader", "index.html", value)
    rehash_file(output, "reader/index.html", value)
    rehash_file(output, "reader/manifest.json", (output / "reader/manifest.json").read_bytes())
    with pytest.raises(PageError, match="renderer_mismatch"):
        service.prepare(output, tmp_path / "bad")


def test_synthetic_failed_and_changed_validation_never_register(
    scene_runtime, tmp_path, monkeypatch
):
    _, _, service, output, _, _, _ = scene_runtime
    demo = tmp_path / "demo"
    build_project_demo(demo)
    with pytest.raises(PageError, match="requires_current_approved_source"):
        service.prepare(demo, tmp_path / "demo-checks")

    def fail(*args):
        raise PageError("browser_failed")

    monkeypatch.setattr("portfolio_agent.scene_reviews.validate_project_scene", fail)
    with pytest.raises(PageError, match="browser_failed"):
        service.prepare(output, tmp_path / "failed")

    def changed(directory, checks):
        report = fake_scene_validation(directory, checks)
        rehash_file(directory, "README.txt", b"Changed during browser validation")
        return report

    monkeypatch.setattr("portfolio_agent.scene_reviews.validate_project_scene", changed)
    with pytest.raises(PageError, match="package_changed"):
        service.prepare(output, tmp_path / "changed")
    assert service.status(output)["state"] == "not_registered"


def test_updated_package_has_no_inherited_scene_approval(scene_runtime, tmp_path):
    _, _, service, output, _, _, _ = scene_runtime
    review = service.prepare(output, tmp_path / "checks")
    service.decide(output, review.package_sha256, "approved")
    rehash_file(output, "README.txt", b"New package annotation")
    assert service.status(output)["state"] == "not_registered"
    with pytest.raises(PageError, match="digest_mismatch"):
        service.decide(output, review.package_sha256, "approved")
    assert service.prepare(output, tmp_path / "new-checks").state == "awaiting_design_review"


def test_scene_audit_corruption_rejected_and_uncertain_commit_recovered(scene_runtime, tmp_path):
    _, _, service, output, backend, _, _ = scene_runtime
    review = service.prepare(output, tmp_path / "checks")
    if backend:
        backend.uncertain = True
        with pytest.raises(SnapshotCommitUncertain):
            service.decide(output, review.package_sha256, "approved")
        backend.uncertain = False
        assert service.status(output)["state"] == "approved"
        with pytest.raises(PageError, match="not_pending"):
            service.decide(output, review.package_sha256, "approved")
    with pytest.raises(SharedStateError):
        with service.database.transaction() as db:
            db.execute("DELETE FROM scene_design_audit")
            validate_database(db)


def test_scene_cli_requires_exact_digest(scene_runtime, tmp_path, capsys):
    config, _, service, output, backend, _, _ = scene_runtime
    if backend:
        return
    args = ["--state", str(config.state_path)]
    capsys.readouterr()
    assert (
        main([*args, "prepare-scene-review", str(output), "--output", str(tmp_path / "checks")])
        == 0
    )
    receipt = json.loads(capsys.readouterr().out)
    with pytest.raises(SystemExit):
        main([*args, "approve-scene-design", str(output), "--package-sha256", "0" * 64])
    capsys.readouterr()
    assert (
        main(
            [
                *args,
                "approve-scene-design",
                str(output),
                "--package-sha256",
                receipt["package_sha256"],
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["state"] == "approved"
    assert main([*args, "scene-review", str(output)]) == 0
    assert json.loads(capsys.readouterr().out) == service.status(output)


def test_custom_art_and_bindings_are_frozen_by_review(scene_runtime, tmp_path):
    from test_project_scenes import custom_art

    from portfolio_agent.project_direction import ProjectBindings
    from portfolio_agent.project_scenes import project_bindings_template

    config, _, service, original, _, _, _ = scene_runtime
    task_id = json.loads((original / "project.json").read_bytes())["source"]["generation_task_id"]
    library, asset = custom_art(tmp_path / "library", tmp_path / "room.png", "owner/project")
    plain = tmp_path / "custom"
    build_project_scene(
        task_id, config, service.database, service.artifacts, plain, library=library.root
    )
    template = project_bindings_template(plain)
    template["hotspots"] = [
        {"key": "primary", "target": "reader", "x": 40, "y": 40, "width": 60, "height": 40}
    ]
    bindings = ProjectBindings.model_validate(template)
    bound = tmp_path / "bound"
    build_project_scene(
        task_id,
        config,
        service.database,
        service.artifacts,
        bound,
        library=library.root,
        bindings=bindings,
    )
    before = {
        p.relative_to(library.root): p.read_bytes() for p in library.root.rglob("*") if p.is_file()
    }
    review = service.prepare(bound, tmp_path / "checks")
    assert review.asset_ids == (asset.id,)
    assert review.bindings_sha256 == hashlib.sha256(bindings.model_dump_json().encode()).hexdigest()
    service.decide(bound, review.package_sha256, "approved")
    assert {
        p.relative_to(library.root): p.read_bytes() for p in library.root.rglob("*") if p.is_file()
    } == before
    assert service.status(plain)["state"] == "not_registered"


def test_source_changed_during_browser_validation_cannot_register(
    scene_runtime, tmp_path, monkeypatch
):
    _, scheduler, service, output, _, _, _ = scene_runtime

    def changed(directory, checks):
        report = fake_scene_validation(directory, checks)
        task_id = json.loads((directory / "project.json").read_bytes())["source"][
            "generation_task_id"
        ]
        with scheduler.store.transaction() as snapshot:
            snapshot.tasks[task_id].priority += 1
        return report

    monkeypatch.setattr("portfolio_agent.scene_reviews.validate_project_scene", changed)
    with pytest.raises(PageError, match="source_changed"):
        service.prepare(output, tmp_path / "checks")
    assert service.status(output)["state"] == "not_registered"


def test_review_metadata_digests_bind_exact_direction_and_artwork(scene_runtime, tmp_path):
    _, _, service, output, _, _, _ = scene_runtime
    review = service.prepare(output, tmp_path / "checks")
    model = json.loads((output / "project.json").read_bytes())
    from portfolio_agent.project_scenes import ProjectScene

    scene = ProjectScene.model_validate(model)
    assert (
        review.direction_sha256
        == hashlib.sha256(scene.direction.model_dump_json().encode()).hexdigest()
    )
    assert (
        review.artwork_sha256
        == hashlib.sha256(scene.artwork.model_dump_json().encode()).hexdigest()
    )
