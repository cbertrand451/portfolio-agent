"""Opt-in real-browser regression checks, required by the frontend CI job."""

import json
import os

import pytest
from test_design_reviews import design_runtime as design_runtime
from test_pages import reviewed_source as reviewed_source

from portfolio_agent.frontend import validate_frontend
from portfolio_agent.pages import PageError, build_demo, read_package

pytestmark = pytest.mark.skipif(
    os.environ.get("PORTFOLIO_BROWSER_TESTS") != "1", reason="opt-in real Chromium checks"
)


@pytest.mark.parametrize("example", ["python_cli", "node_service", "injection_notebook"])
def test_real_frontend_and_saved_screenshots(tmp_path, example):
    directory = tmp_path / "page"
    build_demo(directory, example)
    report = validate_frontend(directory, tmp_path / "checks")
    assert report.status == "passed"
    assert (tmp_path / "checks" / "validation.json").exists()
    assert all((tmp_path / "checks" / f"{check.width}.png").exists() for check in report.viewports)
    with pytest.raises(PageError, match="output_exists"):
        validate_frontend(directory, tmp_path / "checks")
    assert read_package(directory)[0].status == "unreviewed_design_preview"


def test_real_frontend_detects_horizontal_overflow(tmp_path):
    from test_design_reviews import rehash_file

    directory = tmp_path / "page"
    build_demo(directory)
    css = (directory / "assets/styles.css").read_bytes() + b"\nbody { min-width: 2000px; }"
    rehash_file(directory, "assets/styles.css", css)
    with pytest.raises(PageError, match="layout_failure"):
        validate_frontend(directory, tmp_path / "checks")
    assert not (tmp_path / "checks" / "validation.json").exists()


@pytest.mark.parametrize("composition", ["poster", "horizontal"])
def test_gallery_card_mobile_desktop_assets_and_keyboard(tmp_path, composition):
    from threading import Thread

    from playwright.sync_api import sync_playwright

    from portfolio_agent.cards import CardLayout, build_card_demo, card_server
    from portfolio_agent.frontend import browser_environment

    directory = tmp_path / "card"
    build_card_demo(directory, layout=CardLayout(composition=composition))
    with card_server(directory, 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(env=browser_environment())
                for width in (390, 1280):
                    page = browser.new_page(viewport={"width": width, "height": 900})
                    response = page.goto(f"http://127.0.0.1:{server.server_port}/")
                    assert response.status == 200
                    assert page.locator("img").evaluate(
                        "img => img.complete && img.naturalWidth > 0"
                    )
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.keyboard.press("Tab")
                    assert page.locator(".skip").evaluate("a => a === document.activeElement")
                    page.keyboard.press("Enter")
                    page.locator("summary").focus()
                    page.keyboard.press("Enter")
                    assert page.locator("details").get_attribute("open") is not None
                    page.screenshot(
                        path=str(tmp_path / f"{composition}-{width}.png"), full_page=True
                    )
                    page.close()
                browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=2)


@pytest.mark.parametrize("placement", ["bottom", "below"])
def test_collectible_card_validation_and_saved_browser_evidence(tmp_path, placement):
    from PIL import Image

    from portfolio_agent.artwork import ArtworkLibrary
    from portfolio_agent.card_frontend import validate_card
    from portfolio_agent.card_packages import CollectibleLayout
    from portfolio_agent.cards import build_card_demo, read_card
    from portfolio_agent.frontend import package_digest

    directory = tmp_path / "collectible"
    library_path = tmp_path / "library"
    image = tmp_path / "background.png"
    Image.new("RGB", (240, 320), "#394963").save(image)
    library = ArtworkLibrary(library_path)
    library.import_file(
        image,
        key="cover",
        project="benchmark/python_cli",
        role="hero_scene",
        creator="Test fixture",
        alt_text="Portrait card backdrop",
        license="MIT",
    )
    title = tmp_path / "tall-title.png"
    Image.new("RGB", (40, 400), "#edbb6e").save(title)
    library.import_file(
        title,
        key="title",
        project="benchmark/python_cli",
        role="hero_title",
        creator="Test fixture",
        alt_text="python_cli",
        license="MIT",
    )
    build_card_demo(
        directory,
        layout=CollectibleLayout(description_placement=placement),
        library=library_path,
        scene_asset="cover",
        title_asset="title",
    )
    report = validate_card(directory, tmp_path / "checks")
    assert report.package_sha256 == package_digest(read_card(directory)[1])
    assert report.contract == "gallery-card-frontend-validation-v1"
    assert (tmp_path / "checks/390.png").exists()
    assert (tmp_path / "checks/1280.png").exists()
    assert (tmp_path / "checks/validation.json").exists()


def test_real_collectible_review_preparation_keeps_human_decision_pending(
    reviewed_source, tmp_path
):
    from portfolio_agent.card_reviews import CardReviews
    from portfolio_agent.cards import build_card

    config, scheduler, runner, jobs, parent, _ = reviewed_source
    task = jobs.enqueue(parent.id, "browser-card", targets=("card",))
    scheduler.decide(task.id, "ready")
    runner.run()
    jobs.approve(task.id, jobs.report(task.id)["draft_sha256"])
    runner.run()
    directory = tmp_path / "card"
    build_card(task.id, config, jobs.database, jobs.artifacts, directory)
    service = CardReviews(config, jobs.database, jobs.artifacts)
    review = service.prepare(directory, tmp_path / "checks")
    assert review.state == "awaiting_design_review"
    assert not review.publication_authorized
    assert service.status(directory)["state"] == "awaiting_design_review"


def test_real_frontend_with_unreviewed_author_context(tmp_path):
    from portfolio_agent.page_context import AuthorContext
    from portfolio_agent.pages import context_template

    directory = tmp_path / "base"
    build_demo(directory)
    context = context_template(directory)
    context["notes"][0]["text"] = "Illustrative purpose requiring content review."
    context["notes"][0]["supporting_fact_ids"] = [
        json.loads(read_package(directory)[1]["page.json"])["draft"]["summary"][0]["fact_id"]
    ]
    target = tmp_path / "author"
    build_demo(target, context=AuthorContext.model_validate(context))
    assert validate_frontend(target, tmp_path / "checks").status == "passed"
    assert read_package(target)[0].author_context_review == "awaiting_review"


def test_pixel_scene_keyboard_lamp_links_and_scaling(tmp_path):
    from portfolio_agent.scene_frontend import validate_scene
    from portfolio_agent.scenes import build_scene_demo

    target = tmp_path / "scene"
    build_scene_demo(target)
    report = validate_scene(target, tmp_path / "checks")
    assert report.contract == "pixel-scene-frontend-validation-v2"
    assert report.status == "passed"
    assert (tmp_path / "checks/390.png").exists()
    assert (tmp_path / "checks/1280.png").exists()


def test_pixel_scene_broken_interaction_fails_validation(tmp_path):
    from test_design_reviews import rehash_file

    from portfolio_agent.scene_frontend import validate_scene
    from portfolio_agent.scenes import build_scene_demo

    target = tmp_path / "scene"
    build_scene_demo(target)
    css = (target / "assets/styles.css").read_bytes() + b"\n.lamp-light { opacity: 0 !important; }"
    rehash_file(target, "assets/styles.css", css)
    with pytest.raises(PageError, match="lamp_check_failed"):
        validate_scene(target, tmp_path / "checks")
    assert not (tmp_path / "checks/validation.json").exists()


def test_pixel_scene_custom_assets_keep_keyboard_navigation_and_titles(tmp_path):
    from PIL import Image

    from portfolio_agent.artwork import ArtworkLibrary
    from portfolio_agent.scene_frontend import validate_scene
    from portfolio_agent.scenes import build_scene_demo, read_scene

    library = ArtworkLibrary(tmp_path / "library")
    for key, role, size in (("title", "hero_title", (320, 64)), ("room", "hero_scene", (320, 200))):
        path = tmp_path / (key + ".png")
        Image.new("RGB", size, "#79b5ac").save(path)
        library.import_file(
            path,
            key=key,
            project="demo/workshop",
            role=role,
            creator="Synthetic browser fixture",
            alt_text="Example pixel title" if key == "title" else "Example scene fixture",
            license="MIT",
        )
    target = tmp_path / "custom"
    build_scene_demo(target, library.root)
    report = validate_scene(target, tmp_path / "checks")
    assert report.status == "passed"
    assert b'id="desk-lamp"' not in read_scene(target)[1]["index.html"]


@pytest.mark.parametrize("example", ["python_cli", "node_service", "injection_notebook"])
def test_project_scene_compositions_and_source_interactions(tmp_path, example):
    from portfolio_agent.project_frontend import validate_project_scene
    from portfolio_agent.project_scenes import build_project_demo

    target = tmp_path / "project"
    build_project_demo(target, example)
    report = validate_project_scene(target, tmp_path / "checks")
    assert report.contract == "pixel-project-frontend-validation-v1"
    assert report.status == "passed"
    assert (tmp_path / "checks/390.png").exists()


def test_project_scene_custom_bound_reader_hotspot(tmp_path):
    from test_project_scenes import custom_art

    from portfolio_agent.project_direction import ProjectBindings
    from portfolio_agent.project_frontend import validate_project_scene
    from portfolio_agent.project_scenes import build_project_demo, project_bindings_template

    library, _ = custom_art(tmp_path / "library", tmp_path / "room.png", "benchmark/python_cli")
    target = tmp_path / "plain"
    build_project_demo(target, library=library.root)
    template = project_bindings_template(target)
    template["hotspots"] = [
        {"key": "primary", "target": "reader", "x": 40, "y": 40, "width": 60, "height": 40}
    ]
    bound = tmp_path / "bound"
    build_project_demo(
        bound, library=library.root, bindings=ProjectBindings.model_validate(template)
    )
    assert validate_project_scene(bound, tmp_path / "checks").status == "passed"


def test_scene_review_preparation_runs_real_browser_and_keeps_human_decision_pending(
    design_runtime, tmp_path
):
    from portfolio_agent.project_scenes import build_project_scene
    from portfolio_agent.scene_reviews import SceneReviews

    config, scheduler, reader_service, reader, _ = design_runtime
    task_id = json.loads((reader / "page.json").read_bytes())["generation_task_id"]
    directory = tmp_path / "real-reviewed-scene"
    build_project_scene(
        task_id, config, reader_service.database, reader_service.artifacts, directory
    )
    before = scheduler.snapshot().model_dump_json()
    service = SceneReviews(config, reader_service.database, reader_service.artifacts)
    review = service.prepare(directory, tmp_path / "real-scene-checks")
    assert review.state == "awaiting_design_review"
    assert review.validation.contract == "pixel-project-frontend-validation-v1"
    assert (tmp_path / "real-scene-checks/validation.json").exists()
    assert (tmp_path / "real-scene-checks/390.png").exists()
    assert review.publication_authorized is False
    assert scheduler.snapshot().model_dump_json() == before
