import hashlib
import json

import pytest
from pydantic import ValidationError
from test_pages import reviewed_source as reviewed_source

from portfolio_agent.cli import main
from portfolio_agent.database import validate_database
from portfolio_agent.design_models import FrontendReport, ViewportCheck
from portfolio_agent.design_reviews import DesignReviews
from portfolio_agent.frontend import package_digest, validate_structure
from portfolio_agent.pages import PageError, build_case_study, build_demo, read_package
from portfolio_agent.shared import SharedStateError, SnapshotCommitUncertain


def fake_validation(directory, output):
    digest = package_digest(read_package(directory)[1])
    return FrontendReport(
        package_sha256=digest,
        browser_version="1.2.3",
        viewports=tuple(
            ViewportCheck(width=w, height=h, screenshot_sha256="a" * 64, screenshot_bytes=1)
            for w, h in ((390, 844), (1280, 900))
        ),
    )


@pytest.fixture
def design_runtime(reviewed_source, tmp_path, monkeypatch):
    config, scheduler, runner, jobs, parent, backend = reviewed_source
    task = jobs.enqueue(parent.id, "design-source", targets=("case_study",))
    scheduler.decide(task.id, "ready")
    runner.run()
    jobs.approve(task.id, jobs.report(task.id)["draft_sha256"])
    runner.run()
    output = tmp_path / "package"
    build_case_study(task.id, config, jobs.database, jobs.artifacts, output)
    service = DesignReviews(config, jobs.database, jobs.artifacts)
    monkeypatch.setattr("portfolio_agent.design_reviews.validate_frontend", fake_validation)
    return config, scheduler, service, output, backend


def test_design_prepare_is_durable_idempotent_and_separate_from_task_state(
    design_runtime, tmp_path
):
    config, scheduler, service, output, backend = design_runtime
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    assert service.status(output)["state"] == "not_registered"
    if backend:
        assert backend.saves == saves
    else:
        assert not list(config.state_path.parent.glob("*.before-design-reviews-*"))
    review = service.prepare(output, tmp_path / "screenshots")
    assert review.state == "awaiting_design_review" and not review.publication_authorized
    assert service.prepare(output, tmp_path / "duplicate") == review
    if backend:
        assert backend.saves == saves + 1
    assert scheduler.snapshot().model_dump_json() == before
    if not backend:
        assert len(list(config.state_path.parent.glob("*.before-design-reviews-*"))) == 1
    other = DesignReviews(service.config, service.database, service.artifacts)
    assert other.status(output)["package_sha256"] == review.package_sha256
    with service.database.transaction(readonly=True) as db:
        assert "design_reviews" in validate_database(db)
        assert [r[0] for r in db.execute("SELECT event FROM design_audit")] == ["prepared"]


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_design_decision_is_exact_once_and_does_not_publish(design_runtime, tmp_path, decision):
    _, scheduler, service, output, _ = design_runtime
    before = scheduler.snapshot().model_dump_json()
    review = service.prepare(output, tmp_path / "screenshots")
    with pytest.raises(PageError, match="digest_mismatch"):
        service.decide(output, "0" * 64, decision)
    receipt = service.decide(output, review.package_sha256, decision)
    assert receipt.state == decision and receipt.decision_source == "trusted_cli"
    assert receipt.decided_at >= receipt.registered_at and not receipt.publication_authorized
    with pytest.raises(PageError, match="not_pending"):
        service.decide(output, review.package_sha256, "approved")
    assert service.prepare(output, tmp_path / "duplicate") == receipt
    assert service.status(output)["state"] == decision
    assert scheduler.snapshot().model_dump_json() == before
    with service.database.transaction(readonly=True) as db:
        assert "design_audit" in validate_database(db)
        assert [r[0] for r in db.execute("SELECT event FROM design_audit ORDER BY sequence")] == [
            "prepared",
            decision,
        ]


def rehash_file(directory, name, value):
    (directory / name).write_bytes(value)
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    for entry in manifest["files"]:
        if entry["path"] == name:
            entry.update(size=len(value), sha256=hashlib.sha256(value).hexdigest())
    path.write_text(json.dumps(manifest))


def test_tampered_source_and_even_rehashed_html_cannot_receive_review(design_runtime, tmp_path):
    _, _, service, output, _ = design_runtime
    original = (output / "index.html").read_bytes()
    rehash_file(output, "index.html", original.replace(b"<h1>", b"<h1>Invented project "))
    with pytest.raises(PageError, match="renderer_mismatch"):
        service.prepare(output, tmp_path / "bad")
    assert service.status(output)["state"] == "not_registered"
    assert not (tmp_path / "bad").exists()
    rehash_file(output, "index.html", original)
    page = json.loads((output / "page.json").read_bytes())
    page["draft"]["summary"][0]["text"] = "Invented claim"
    rehash_file(output, "page.json", json.dumps(page).encode())
    with pytest.raises(PageError, match="source_mismatch"):
        service.prepare(output, tmp_path / "bad")


def test_synthetic_demo_and_failed_validation_never_register(design_runtime, tmp_path, monkeypatch):
    _, _, service, output, _ = design_runtime
    demo = tmp_path / "demo"
    build_demo(demo)
    with pytest.raises(PageError, match="requires_current_approved_source"):
        service.prepare(demo, tmp_path / "bad")

    def fail(*args):
        raise PageError("frontend_failed")

    monkeypatch.setattr("portfolio_agent.design_reviews.validate_frontend", fail)
    with pytest.raises(PageError, match="frontend_failed"):
        service.prepare(output, tmp_path / "failed")
    assert service.status(output)["state"] == "not_registered"
    with pytest.raises(PageError, match="not_pending"):
        service.decide(output, package_digest(read_package(output)[1]), "approved")


def test_changed_package_needs_new_review_and_old_receipt_does_not_transfer(
    design_runtime, tmp_path
):
    _, _, service, output, _ = design_runtime
    review = service.prepare(output, tmp_path / "checks")
    service.decide(output, review.package_sha256, "approved")
    original = (output / "README.txt").read_bytes()
    rehash_file(output, "README.txt", original + b"Additional package note\n")
    assert service.status(output)["state"] == "not_registered"
    with pytest.raises(PageError, match="digest_mismatch"):
        service.decide(output, review.package_sha256, "approved")
    assert service.prepare(output, tmp_path / "new-checks").state == "awaiting_design_review"


def test_shared_uncertain_decision_is_recovered_without_duplicate_audit(design_runtime, tmp_path):
    _, _, service, output, backend = design_runtime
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


def test_shared_validation_rejects_corrupt_review_audit(design_runtime, tmp_path):
    _, _, service, output, _ = design_runtime
    service.prepare(output, tmp_path / "checks")
    with pytest.raises(SharedStateError):
        with service.database.transaction() as db:
            db.execute("DELETE FROM design_audit")
            validate_database(db)


def test_frontend_structure_and_report_require_all_checks(tmp_path):
    build_demo(tmp_path / "demo")
    _, payloads = read_package(tmp_path / "demo")
    validate_structure(payloads)
    report = fake_validation(tmp_path / "demo", None)
    with pytest.raises(ValidationError):
        FrontendReport.model_validate({**report.model_dump(), "checks": []})
    with pytest.raises(ValidationError):
        FrontendReport.model_validate(
            {**report.model_dump(), "viewports": tuple(reversed(report.viewports))}
        )
    payloads["index.html"] = payloads["index.html"].replace(
        b"<main ", b"<script>alert(1)</script><main "
    )
    with pytest.raises(PageError, match="invalid_structure"):
        validate_structure(payloads)


def test_design_cli_requires_explicit_digest_and_persists_only_design(
    design_runtime, tmp_path, capsys
):
    config, scheduler, service, output, backend = design_runtime
    if backend:
        return  # Shared behavior is exercised through the same service above.
    before = scheduler.snapshot().model_dump_json()
    args = ["--state", str(config.state_path)]
    capsys.readouterr()
    assert (
        main([*args, "prepare-design-review", str(output), "--output", str(tmp_path / "checks")])
        == 0
    )
    review = json.loads(capsys.readouterr().out)
    assert review["state"] == "awaiting_design_review"
    with pytest.raises(SystemExit) as failure:
        main([*args, "approve-design", str(output), "--package-sha256", "0" * 64])
    assert failure.value.code == 2
    assert service.status(output)["state"] == "awaiting_design_review"
    capsys.readouterr()
    assert (
        main([*args, "approve-design", str(output), "--package-sha256", review["package_sha256"]])
        == 0
    )
    assert json.loads(capsys.readouterr().out)["publication_authorized"] is False
    assert main([*args, "design-review", str(output)]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "approved"
    assert scheduler.snapshot().model_dump_json() == before


def test_design_approval_preserves_pending_author_context(design_runtime, tmp_path):
    from portfolio_agent.page_context import AuthorContext
    from portfolio_agent.pages import context_template

    _, _, service, output, _ = design_runtime
    manifest, _ = read_package(output)
    context = context_template(output)
    context["notes"][0]["text"] = "Author statement still awaiting content review."
    new_package = tmp_path / "author-package"
    build_case_study(
        manifest.generation_task_id,
        service.config,
        service.database,
        service.artifacts,
        new_package,
        context=AuthorContext.model_validate(context),
    )
    review = service.prepare(new_package, tmp_path / "checks")
    decision = service.decide(new_package, review.package_sha256, "approved")
    assert decision.author_context_review == "awaiting_review"
    assert decision.author_context_sha256 == read_package(new_package)[0].author_context_sha256
    assert decision.publication_authorized is False


def test_windows_stylesheet_line_endings_keep_source_validation_portable(design_runtime, tmp_path):
    _, _, service, output, _ = design_runtime
    css = (output / "assets/styles.css").read_bytes().replace(b"\r\n", b"\n")
    rehash_file(output, "assets/styles.css", css.replace(b"\n", b"\r\n"))
    review = service.prepare(output, tmp_path / "checks")
    assert review.state == "awaiting_design_review"
