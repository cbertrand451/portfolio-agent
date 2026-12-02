import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from test_card_reviews import card_runtime as card_runtime
from test_design_reviews import fake_validation
from test_pages import author_context
from test_pages import reviewed_source as reviewed_source
from test_scene_reviews import fake_scene_validation

from portfolio_agent.card_packages import CollectibleLayout
from portfolio_agent.cards import build_card, build_card_demo
from portfolio_agent.cli import main
from portfolio_agent.design_reviews import DesignReviews
from portfolio_agent.pages import CaseStudyPage, PageError, build_case_study
from portfolio_agent.project_scenes import build_project_scene
from portfolio_agent.publishing import (
    INDEX_PATH,
    ManagedFile,
    ManagedTarget,
    Publishing,
    SiteIndex,
    digest_bytes,
    identity,
    read_plan,
    safe_path,
    target_prefix,
)
from portfolio_agent.scene_reviews import SceneReviews


def snapshot(path):
    return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}


def simulate_merged_fixture(bundle, destination):
    """Only test fixtures simulate a prior reviewed merge; production has no apply command."""
    plan, payloads = read_plan(bundle)
    assert plan.status == "ready_for_review"
    for change in plan.changes:
        path = destination / change.path
        if change.action == "delete":
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(payloads[change.path])


@pytest.fixture
def publication_runtime(card_runtime, tmp_path, monkeypatch):
    config, scheduler, jobs, task, card_service, card, backend = card_runtime
    review = card_service.prepare(card, tmp_path / "card-checks")
    card_service.decide(card, review.package_sha256, "approved")
    reader = tmp_path / "reader"
    build_case_study(task.id, config, jobs.database, jobs.artifacts, reader)
    monkeypatch.setattr("portfolio_agent.design_reviews.validate_frontend", fake_validation)
    reader_service = DesignReviews(config, jobs.database, jobs.artifacts)
    review = reader_service.prepare(reader, tmp_path / "reader-checks")
    reader_service.decide(reader, review.package_sha256, "approved")
    destination = tmp_path / "website"
    destination.mkdir()
    (destination / "index.html").write_text("Unfinished main website; preserve this.")
    service = Publishing(config, jobs.database, jobs.artifacts)
    return service, destination, card, reader, card_runtime, backend


def test_prepare_is_readonly_independent_and_repeatable(publication_runtime, tmp_path, capsys):
    service, site, card, reader, runtime, backend = publication_runtime
    config, scheduler, _, _, _, _, _ = runtime
    before_site, before_source = snapshot(site), snapshot(card)
    before_state = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    plan = service.prepare(site, tmp_path / "plan", card=card, reader=reader)
    assert plan.status == "ready_for_review" and not plan.publication_authorized
    assert {p.target for p in plan.packages} == {"card", "case_study"}
    assert all(c.action == "write" for c in plan.changes)
    stored, payloads = read_plan(tmp_path / "plan")
    assert stored == plan and INDEX_PATH in payloads
    index = SiteIndex.model_validate_json(payloads[INDEX_PATH])
    assert {t.target for t in index.targets} == {"card", "case_study"}
    assert snapshot(site) == before_site and snapshot(card) == before_source
    assert scheduler.snapshot().model_dump_json() == before_state
    assert service.check(tmp_path / "plan")["status"] == "ready_for_review"
    assert service.prepare(site, tmp_path / "repeat", card=card, reader=reader) == plan
    if backend:
        assert backend.saves == saves
    else:
        capsys.readouterr()
        assert (
            main(
                [
                    "--state",
                    str(config.state_path),
                    "prepare-publication",
                    "--destination",
                    str(site),
                    "--output",
                    str(tmp_path / "cli-plan"),
                    "--card",
                    str(card),
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["status"] == "ready_for_review"
        assert (
            main(
                [
                    "--state",
                    str(config.state_path),
                    "check-publication-plan",
                    str(tmp_path / "cli-plan"),
                ]
            )
            == 0
        )
        assert not json.loads(capsys.readouterr().out)["publication_authorized"]


def test_no_change_and_card_only_updates_preserve_case_study(publication_runtime, tmp_path):
    service, site, card, reader, runtime, _ = publication_runtime
    first = tmp_path / "initial"
    service.prepare(site, first, card=card, reader=reader)
    simulate_merged_fixture(first, site)
    assert (
        service.prepare(site, tmp_path / "no-change", card=card, reader=reader).status
        == "no_changes"
    )
    initial_index = SiteIndex.model_validate_json((site / INDEX_PATH).read_bytes())
    previous_reader = next(t for t in initial_index.targets if t.target == "case_study")
    reader_snapshot = snapshot(site / target_prefix("owner/project", "case_study"))
    # An unselected reader edit must not block or be overwritten by a card update.
    (site / target_prefix("owner/project", "case_study") / "index.html").write_text("Manual reader")
    config, _, jobs, task, review_service, _, _ = runtime
    revised = tmp_path / "card-v2"
    build_card(
        task.id,
        config,
        jobs.database,
        jobs.artifacts,
        revised,
        CollectibleLayout(description_placement="below"),
    )
    review = review_service.prepare(revised, tmp_path / "new-checks")
    review_service.decide(revised, review.package_sha256, "approved")
    plan = service.prepare(site, tmp_path / "card-update", card=revised)
    assert plan.status == "ready_for_review"
    assert all(c.path == INDEX_PATH or "/card/" in c.path for c in plan.changes)
    _, payloads = read_plan(tmp_path / "card-update")
    updated_index = SiteIndex.model_validate_json(payloads[INDEX_PATH])
    assert previous_reader == next(t for t in updated_index.targets if t.target == "case_study")
    assert (
        site / target_prefix("owner/project", "case_study") / "index.html"
    ).read_text() == "Manual reader"
    assert reader_snapshot


@pytest.mark.parametrize("edit", ["modify", "delete"])
def test_manual_edits_and_deletions_block_without_writes(publication_runtime, tmp_path, edit):
    service, site, card, _, _, _ = publication_runtime
    initial = tmp_path / "initial"
    service.prepare(site, initial, card=card)
    simulate_merged_fixture(initial, site)
    path = site / target_prefix("owner/project", "card") / "index.html"
    if edit == "modify":
        path.write_text("Manual design")
    else:
        path.unlink()
    before = snapshot(site)
    plan = service.prepare(site, tmp_path / "blocked", card=card)
    assert plan.status == "blocked"
    assert [c.reason for c in plan.conflicts] == [
        "manual_edit" if edit == "modify" else "managed_file_missing"
    ]
    assert snapshot(site) == before
    assert service.check(tmp_path / "blocked")["status"] == "blocked"


def test_unowned_file_collision_and_extra_manual_files_are_preserved(publication_runtime, tmp_path):
    service, site, card, _, _, _ = publication_runtime
    path = site / target_prefix("owner/project", "card") / "index.html"
    path.parent.mkdir(parents=True)
    # Even identical bytes are not permission to adopt an unowned file.
    path.write_bytes((card / "index.html").read_bytes())
    extra = path.parent / "manual.css"
    extra.write_text("manual styling")
    before = snapshot(site)
    plan = service.prepare(site, tmp_path / "blocked", card=card)
    assert plan.status == "blocked" and plan.conflicts[0].reason == "unowned_file_collision"
    assert not any(c.path.endswith("manual.css") for c in plan.changes)
    assert snapshot(site) == before


def test_stale_managed_files_can_only_be_deleted_if_unmodified(publication_runtime, tmp_path):
    service, site, card, _, _, _ = publication_runtime
    initial = tmp_path / "initial"
    service.prepare(site, initial, card=card)
    simulate_merged_fixture(initial, site)
    index = SiteIndex.model_validate_json((site / INDEX_PATH).read_bytes())
    path = target_prefix("owner/project", "card") + "/retired.txt"
    body = b"previously generated"
    (site / path).write_bytes(body)
    target = index.targets[0].model_copy(
        update={
            "files": (
                *index.targets[0].files,
                ManagedFile(path=path, size=len(body), sha256=digest_bytes(body)),
            )
        }
    )
    (site / INDEX_PATH).write_text(SiteIndex(targets=(target,)).model_dump_json())
    plan = service.prepare(site, tmp_path / "removal", card=card)
    assert plan.status == "ready_for_review"
    assert any(c.path == path and c.action == "delete" for c in plan.changes)
    assert (site / path).read_bytes() == body
    (site / path).write_text("User revision")
    blocked = service.prepare(site, tmp_path / "blocked", card=card)
    assert blocked.status == "blocked" and blocked.conflicts[0].path == path


def rewrite_plan(path, edit):
    value = json.loads(path.read_bytes())
    edit(value)
    value["plan_sha256"] = identity({k: v for k, v in value.items() if k != "plan_sha256"})
    path.write_text(json.dumps(value))


def test_rehashed_bundle_cannot_substitute_unapproved_payload(publication_runtime, tmp_path):
    service, site, card, _, _, _ = publication_runtime
    output = tmp_path / "plan"
    plan = service.prepare(site, output, card=card)
    path = target_prefix("owner/project", "card") + "/index.html"
    forged = b"Unapproved replacement"
    (output / "files" / path).write_bytes(forged)

    def change(value):
        next(c for c in value["changes"] if c["path"] == path).update(
            sha256=digest_bytes(forged), size=len(forged)
        )

    rewrite_plan(output / "plan.json", change)
    assert read_plan(output)[0].plan_sha256 != plan.plan_sha256
    with pytest.raises(PageError, match="plan_mismatch"):
        service.check(output)


def test_conflicts_cannot_be_removed_by_editing_plan(publication_runtime, tmp_path):
    service, site, card, _, _, _ = publication_runtime
    path = site / target_prefix("owner/project", "card") / "index.html"
    path.parent.mkdir(parents=True)
    path.write_text("Unowned manual page")
    output = tmp_path / "plan"
    service.prepare(site, output, card=card)
    rewrite_plan(output / "plan.json", lambda v: v.update(status="ready_for_review", conflicts=[]))
    with pytest.raises(PageError, match="plan_mismatch"):
        service.check(output)


def test_destination_changes_make_plan_stale(publication_runtime, tmp_path):
    service, site, card, _, _, _ = publication_runtime
    output = tmp_path / "plan"
    service.prepare(site, output, card=card)
    path = site / target_prefix("owner/project", "card") / "index.html"
    path.parent.mkdir(parents=True)
    path.write_text("New work since planning")
    result = service.check(output)
    assert result["status"] == "stale"
    assert result["destination_changes"][0]["path"].endswith("/index.html")


def test_unapproved_demo_and_changed_packages_are_rejected(card_runtime, tmp_path):
    config, _, jobs, _, card_service, card, _ = card_runtime
    service = Publishing(config, jobs.database, jobs.artifacts)
    site = tmp_path / "website"
    site.mkdir()
    with pytest.raises(PageError, match="requires_exact_design_approval"):
        service.prepare(site, tmp_path / "pending", card=card)
    demo = tmp_path / "demo"
    build_card_demo(demo)
    with pytest.raises(PageError, match="requires_current_approved_source"):
        service.prepare(site, tmp_path / "synthetic", card=demo)
    review = card_service.prepare(card, tmp_path / "checks")
    card_service.decide(card, review.package_sha256, "approved")
    service.prepare(site, tmp_path / "plan", card=card)
    (card / "index.html").write_text("Edited after approval")
    with pytest.raises(PageError, match="integrity_mismatch"):
        service.check(tmp_path / "plan")


def test_output_overlap_existing_work_and_destination_race(
    publication_runtime, tmp_path, monkeypatch
):
    service, site, card, reader, _, _ = publication_runtime
    for output in (site / "plan", card / "plan"):
        with pytest.raises(PageError, match="overlaps_input"):
            service.prepare(site, output, card=card)
    with pytest.raises(PageError, match="select_card_and_or_one_case_study"):
        service.prepare(site, tmp_path / "empty")
    with pytest.raises(PageError, match="select_card_and_or_one_case_study"):
        service.prepare(site, tmp_path / "both", reader=reader, scene=reader)
    output = tmp_path / "existing"
    output.mkdir()
    (output / "manual.txt").write_text("preserve")
    with pytest.raises(PageError, match="output_exists"):
        service.prepare(site, output, card=card)
    assert snapshot(output) == {"manual.txt": b"preserve"}
    original = service._check

    def racing(plan):
        path = site / target_prefix("owner/project", "card") / "index.html"
        path.parent.mkdir(parents=True)
        path.write_text("Concurrent work")
        return original(plan)

    monkeypatch.setattr(service, "_check", racing)
    with pytest.raises(PageError, match="destination_changed"):
        service.prepare(site, tmp_path / "racing", card=card)
    assert not (tmp_path / "racing").exists()


def test_partial_bundle_and_aliased_source_paths_are_safe(
    publication_runtime, tmp_path, monkeypatch
):
    service, site, card, _, _, _ = publication_runtime
    alias = card.parent / "reader" / ".." / card.name
    with pytest.raises(PageError, match="overlaps_input"):
        service.prepare(site, card / "nested-plan", card=alias)
    output = tmp_path / "partial"
    original = Path.open

    def fail(path, *args, **kwargs):
        if path.name == "index.html" and output in path.parents and args and args[0] == "xb":
            raise OSError("private filesystem detail")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail)
    before = snapshot(site)
    with pytest.raises(PageError, match="^publication_bundle_write_failed$"):
        service.prepare(site, output, card=card)
    assert not (output / "plan.json").exists()
    assert snapshot(site) == before


def test_destination_links_are_not_followed(tmp_path):
    from portfolio_agent.publishing import _probe

    site, outside = tmp_path / "site", tmp_path / "outside"
    site.mkdir()
    outside.mkdir()
    (outside / "index.json").write_text("Do not read through the link")
    try:
        (site / "portfolio-generated").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit symlink creation")
    with pytest.raises(PageError, match="unsafe_path"):
        _probe(site, INDEX_PATH)


def test_empty_and_out_of_scope_indexes_are_rejected(publication_runtime, tmp_path):
    service, site, card, _, _, _ = publication_runtime
    path = site / INDEX_PATH
    path.parent.mkdir()
    path.write_bytes(b"")
    with pytest.raises(PageError, match="invalid_managed_index"):
        service.prepare(site, tmp_path / "bad", card=card)
    with pytest.raises(ValidationError):
        ManagedTarget(
            repository="owner/project",
            target="card",
            kind="card",
            package_sha256="a" * 64,
            review_sha256="b" * 64,
            files=(ManagedFile(path="index.html", sha256="c" * 64, size=1),),
        )


def test_scene_packages_need_their_own_design_approval(publication_runtime, tmp_path, monkeypatch):
    service, site, _, _, runtime, _ = publication_runtime
    config, _, jobs, task, _, _, _ = runtime
    scene = tmp_path / "scene"
    build_project_scene(task.id, config, jobs.database, jobs.artifacts, scene)
    with pytest.raises(PageError, match="requires_exact_design_approval"):
        service.prepare(site, tmp_path / "pending", scene=scene)
    monkeypatch.setattr(
        "portfolio_agent.scene_reviews.validate_project_scene", fake_scene_validation
    )
    reviews = SceneReviews(config, jobs.database, jobs.artifacts)
    review = reviews.prepare(scene, tmp_path / "scene-checks")
    reviews.decide(scene, review.package_sha256, "approved")
    plan = service.prepare(site, tmp_path / "approved", scene=scene)
    assert plan.packages[0].kind == "project_scene" and plan.packages[0].target == "case_study"


def test_author_context_does_not_inherit_publication_approval(publication_runtime, tmp_path):
    service, site, _, reader, runtime, _ = publication_runtime
    config, _, jobs, task, _, _, _ = runtime
    page = CaseStudyPage.model_validate_json((reader / "page.json").read_bytes())
    context = author_context(page)
    output = tmp_path / "context-reader"
    build_case_study(task.id, config, jobs.database, jobs.artifacts, output, context=context)
    reviews = DesignReviews(config, jobs.database, jobs.artifacts)
    review = reviews.prepare(output, tmp_path / "context-checks")
    reviews.decide(output, review.package_sha256, "approved")
    with pytest.raises(PageError, match="author_context_unreviewed"):
        service.prepare(site, tmp_path / "blocked", reader=output)


@pytest.mark.parametrize(
    "path", ["../escape", "/absolute", "x/.git/config", "x/CON.txt", "x\\y", "x/name."]
)
def test_paths_are_portable_and_confined(path):
    with pytest.raises(ValueError):
        safe_path(path)
