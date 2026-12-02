import hashlib
import json

import pytest
from pydantic import ValidationError
from test_design_reviews import fake_validation, rehash_file
from test_pages import reviewed_source as reviewed_source

from portfolio_agent.artwork import ArtworkLibrary
from portfolio_agent.card_frontend import CardFrontendReport
from portfolio_agent.card_packages import (
    CollectibleLayout,
    technology_indicators,
    write_collectible,
)
from portfolio_agent.card_reviews import CardDesignReview, CardReviews
from portfolio_agent.cards import CardLayout, GalleryCard, build_card, build_card_demo, read_card
from portfolio_agent.cli import main
from portfolio_agent.database import validate_database
from portfolio_agent.design_models import ViewportCheck
from portfolio_agent.design_reviews import DesignReviews
from portfolio_agent.frontend import package_digest
from portfolio_agent.pages import PageError, build_case_study
from portfolio_agent.shared import SharedStateError, SnapshotCommitUncertain


def fake_card_validation(directory, output):
    return CardFrontendReport(
        package_sha256=package_digest(read_card(directory)[1]),
        browser_version="1.2.3",
        viewports=tuple(
            ViewportCheck(width=w, height=h, screenshot_sha256="a" * 64, screenshot_bytes=1)
            for w, h in ((390, 844), (1280, 900))
        ),
    )


@pytest.fixture(autouse=True)
def isolated_logging(monkeypatch):
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])


@pytest.fixture
def card_runtime(reviewed_source, tmp_path, monkeypatch):
    config, scheduler, runner, jobs, parent, backend = reviewed_source
    task = jobs.enqueue(parent.id, "card-review-source", targets=("card", "case_study"))
    scheduler.decide(task.id, "ready")
    runner.run()
    jobs.approve(task.id, jobs.report(task.id)["draft_sha256"])
    runner.run()
    output = tmp_path / "card"
    build_card(task.id, config, jobs.database, jobs.artifacts, output)
    service = CardReviews(config, jobs.database, jobs.artifacts)
    monkeypatch.setattr("portfolio_agent.card_reviews.validate_card", fake_card_validation)
    return config, scheduler, jobs, task, service, output, backend


def test_card_review_is_durable_idempotent_and_independent(card_runtime, tmp_path, monkeypatch):
    config, scheduler, jobs, task, service, output, backend = card_runtime
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    assert service.status(output)["state"] == "not_registered"
    if backend:
        assert backend.saves == saves
    review = service.prepare(output, tmp_path / "checks")
    assert isinstance(review, CardDesignReview)
    assert review.state == "awaiting_design_review" and not review.publication_authorized
    assert service.prepare(output, tmp_path / "duplicate") == review
    assert (
        CardReviews(config, service.database, service.artifacts).status(output)["state"]
        == review.state
    )
    assert scheduler.snapshot().model_dump_json() == before
    if backend:
        assert backend.saves == saves + 1
    else:
        assert len(list(config.state_path.parent.glob("*.before-card-design-reviews-*"))) == 1
    with service.database.transaction(readonly=True) as db:
        assert "card_design_reviews" in validate_database(db)
        assert [r[0] for r in db.execute("SELECT event FROM card_design_audit")] == ["prepared"]
    reader = tmp_path / "reader"
    build_case_study(task.id, config, jobs.database, jobs.artifacts, reader)
    reader_service = DesignReviews(config, jobs.database, jobs.artifacts)
    assert reader_service.status(reader)["state"] == "not_registered"
    monkeypatch.setattr("portfolio_agent.design_reviews.validate_frontend", fake_validation)
    reader_review = reader_service.prepare(reader, tmp_path / "reader-checks")
    reader_service.decide(reader, reader_review.package_sha256, "approved")
    assert service.status(output)["state"] == "awaiting_design_review"


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_exact_once_card_decision_never_publishes(card_runtime, tmp_path, decision):
    _, scheduler, _, _, service, output, _ = card_runtime
    before = scheduler.snapshot().model_dump_json()
    review = service.prepare(output, tmp_path / "checks")
    with pytest.raises(PageError, match="digest_mismatch"):
        service.decide(output, "0" * 64, decision)
    result = service.decide(output, review.package_sha256, decision)
    assert result.state == decision and not result.publication_authorized
    assert result.decision_source == "trusted_cli"
    with pytest.raises(PageError, match="not_pending"):
        service.decide(output, review.package_sha256, "approved")
    assert scheduler.snapshot().model_dump_json() == before
    with service.database.transaction(readonly=True) as db:
        assert "card_design_audit" in validate_database(db)


def test_changed_layout_requires_new_review(card_runtime, tmp_path):
    config, _, jobs, task, service, output, _ = card_runtime
    review = service.prepare(output, tmp_path / "checks")
    service.decide(output, review.package_sha256, "approved")
    revision = tmp_path / "revision"
    build_card(
        task.id,
        config,
        jobs.database,
        jobs.artifacts,
        revision,
        CollectibleLayout(description_placement="below"),
    )
    assert service.status(revision)["state"] == "not_registered"
    with pytest.raises(PageError, match="digest_mismatch"):
        service.decide(revision, review.package_sha256, "approved")
    assert service.prepare(revision, tmp_path / "new-checks").state == "awaiting_design_review"


def test_demo_legacy_failed_validation_and_forged_source_cannot_register(
    card_runtime, tmp_path, monkeypatch
):
    _, _, _, _, service, output, _ = card_runtime
    for name, layout in (("demo", None), ("legacy", CardLayout())):
        path = tmp_path / name
        build_card_demo(path, layout=layout)
        with pytest.raises(PageError, match="requires_current_approved_source"):
            service.prepare(path, tmp_path / "bad")
    _, payloads = read_card(output)
    card = GalleryCard.model_validate_json(payloads["card.json"])
    claim = card.draft.summary[0].model_copy(update={"text": "Invented achievement"})
    forged = card.model_copy(update={"draft": card.draft.model_copy(update={"summary": (claim,)})})
    write_collectible(forged, CollectibleLayout(), tmp_path / "forged")
    with pytest.raises(PageError, match="source_mismatch"):
        service.prepare(tmp_path / "forged", tmp_path / "bad")

    def fail(*args):
        raise PageError("browser_failed")

    monkeypatch.setattr("portfolio_agent.card_reviews.validate_card", fail)
    with pytest.raises(PageError, match="browser_failed"):
        service.prepare(output, tmp_path / "failed")
    assert service.status(output)["state"] == "not_registered"


def test_rehashed_html_and_missing_audit_fail_closed(card_runtime, tmp_path):
    _, _, _, _, service, output, _ = card_runtime
    original = (output / "index.html").read_bytes()
    rehash_file(output, "index.html", original + b"invented")
    with pytest.raises(PageError, match="renderer_mismatch"):
        service.prepare(output, tmp_path / "bad")
    rehash_file(output, "index.html", original)
    service.prepare(output, tmp_path / "checks")
    with pytest.raises(SharedStateError):
        with service.database.transaction() as db:
            db.execute("DELETE FROM card_design_audit")
            validate_database(db)


def test_shared_uncertain_card_decision_is_recoverable(card_runtime, tmp_path):
    _, _, _, _, service, output, backend = card_runtime
    if backend is None:
        return
    review = service.prepare(output, tmp_path / "checks")
    backend.uncertain = True
    with pytest.raises(SnapshotCommitUncertain):
        service.decide(output, review.package_sha256, "approved")
    backend.uncertain = False
    assert service.status(output)["state"] == "approved"
    with pytest.raises(PageError, match="not_pending"):
        service.decide(output, review.package_sha256, "approved")


def test_review_binds_exact_artwork_and_preserves_originals(card_runtime, tmp_path):
    from PIL import Image

    config, _, jobs, task, service, _, _ = card_runtime
    library_path = tmp_path / "library"
    library = ArtworkLibrary(library_path)
    image = tmp_path / "background.png"
    Image.new("RGB", (240, 320), "#394963").save(image)
    record = library.import_file(
        image,
        key="cover",
        project="owner/project",
        role="hero_scene",
        creator="User",
        alt_text="Portrait artwork",
        license="MIT",
    )
    output = tmp_path / "illustrated"
    build_card(
        task.id,
        config,
        jobs.database,
        jobs.artifacts,
        output,
        library=library_path,
        scene_asset="cover",
    )
    review = service.prepare(output, tmp_path / "art-checks")
    assert review.asset_ids == (record.id,)
    assert review.artwork_sha256
    service.decide(output, review.package_sha256, "approved")
    Image.new("RGB", (240, 320), "#796354").save(image)
    revision = library.import_file(
        image,
        key="cover",
        project="owner/project",
        role="hero_scene",
        creator="User",
        alt_text="Revised artwork",
        license="MIT",
        replace_id=record.id,
    )
    newer = tmp_path / "illustrated-v2"
    build_card(
        task.id,
        config,
        jobs.database,
        jobs.artifacts,
        newer,
        library=library_path,
        scene_asset="cover",
    )
    assert service.status(newer)["state"] == "not_registered"
    assert service.status(output)["state"] == "approved"
    assert library.get(record.id)[0] == record
    assert library.get("cover")[0] == revision


def test_card_cli_review_round_trip(card_runtime, tmp_path, capsys):
    config, _, _, _, _, output, backend = card_runtime
    if backend:
        return
    base = ["--state", str(config.state_path)]
    capsys.readouterr()
    assert (
        main([*base, "prepare-card-review", str(output), "--output", str(tmp_path / "checks")]) == 0
    )
    review = json.loads(capsys.readouterr().out)
    assert (
        main(
            [
                *base,
                "approve-card-design",
                str(output),
                "--package-sha256",
                review["package_sha256"],
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["state"] == "approved"
    assert main([*base, "card-review", str(output)]) == 0
    assert not json.loads(capsys.readouterr().out)["publication_authorized"]


def test_card_report_requires_complete_browser_checks(tmp_path):
    build_card_demo(tmp_path / "card")
    report = fake_card_validation(tmp_path / "card", None)
    with pytest.raises(ValidationError):
        CardFrontendReport.model_validate({**report.model_dump(), "checks": []})


def test_artwork_and_technology_are_exact_and_scoped(tmp_path):
    from PIL import Image

    library_path = tmp_path / "artwork"
    library = ArtworkLibrary(library_path)
    image = tmp_path / "original.png"
    Image.new("RGB", (240, 320), "#394963").save(image)
    record = library.import_file(
        image,
        key="cover",
        project="benchmark/python_cli",
        role="hero_scene",
        creator="User",
        alt_text="Original card background",
        license="custom",
        license_note="Original portfolio art",
    )
    output = tmp_path / "card"
    build_card_demo(output, library=library_path, scene_asset="cover")
    manifest, payloads = read_card(output)
    assert manifest.schema_version == 2
    assert payloads["assets/" + record.filename] == image.read_bytes()
    assert b"Original card background" in payloads["index.html"]
    card = GalleryCard.model_validate_json(payloads["card.json"])
    approved = {c.fact_id for c in card.draft.summary}
    assert all(claim.fact_id in approved for _, claim in technology_indicators(card, 6))
    assert b"Python" in payloads["index.html"]
    with pytest.raises((PageError, ValueError)):
        build_card_demo(
            tmp_path / "wrong", "node_service", library=library_path, scene_asset="cover"
        )
    rehash_file(output, "assets/" + record.filename, b"not the original")
    with pytest.raises(PageError, match="artwork_integrity_mismatch"):
        read_card(output)


def test_legacy_cards_still_verify_and_placement_is_versioned(tmp_path):
    legacy = tmp_path / "legacy"
    build_card_demo(legacy, layout=CardLayout(composition="horizontal"))
    assert read_card(legacy)[0].schema_version == 1
    for placement in ("bottom", "below"):
        output = tmp_path / placement
        build_card_demo(output, layout=CollectibleLayout(description_placement=placement))
        manifest, data = read_card(output)
        assert manifest.schema_version == 2
        assert f'data-description="{placement}"'.encode() in data["index.html"]
        assert (
            hashlib.sha256(data["assets/styles.css"]).hexdigest()
            in (output / "manifest.json").read_text()
        )
