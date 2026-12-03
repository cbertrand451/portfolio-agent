"""Browser validation for evidence-bound project scenes and their native interactions."""

import hashlib
from threading import Thread
from typing import Literal

from .design_models import FrontendReport, ViewportCheck
from .frontend import browser_environment, package_digest
from .pages import PageError, _safe_directory
from .pixel_frontend import WorldViewportEvidence, check_world
from .project_scenes import ProjectScene, project_scene_server, read_project_scene


class ProjectFrontendReport(FrontendReport):
    contract: Literal["pixel-project-frontend-validation-v1"] = (
        "pixel-project-frontend-validation-v1"
    )
    checks: tuple[str, ...] = (
        "source_bound_direction",
        "loaded_hero_art",
        "integer_scene_scaling",
        "hotspot_destinations",
        "source_disclosures",
        "reader_navigation",
        "keyboard_skip_link",
        "no_horizontal_overflow",
        "no_external_requests",
    )


class WorldFrontendReport(ProjectFrontendReport):
    contract: Literal["pixel-project-frontend-validation-v2"] = (
        "pixel-project-frontend-validation-v2"
    )
    world_evidence: tuple[WorldViewportEvidence, WorldViewportEvidence]


def validate_project_scene(directory, output):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise PageError("preview_browser_setup_required") from None
    _, payloads = read_project_scene(directory)
    scene = ProjectScene.model_validate_json(payloads["project.json"])
    digest = package_digest(payloads)
    output = output.absolute()
    if any(
        part.casefold() in {"..", ".git", ".codex", ".agents", ".ssh", ".aws"}
        for part in output.parts
    ):
        raise PageError("preview_unsafe_path")
    _safe_directory(output.parent, create=True)
    try:
        output.mkdir()
    except FileExistsError:
        raise PageError("preview_output_exists") from None
    checks, world_evidence = [], []
    with project_scene_server(directory, 0) as server:
        if package_digest(server.payloads) != digest:
            raise PageError("project_changed_during_validation")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                with playwright.chromium.launch(
                    headless=True, env=browser_environment()
                ) as browser:
                    version = browser.version
                    for width, height, expected in ((390, 844, 320), (1280, 900, 960)):
                        with browser.new_context(
                            viewport={"width": width, "height": height},
                            reduced_motion="reduce",
                            service_workers="block",
                            has_touch=width == 390,
                        ) as context:
                            origin = f"http://127.0.0.1:{server.server_port}"
                            allowed = {origin + "/", *(origin + "/" + path for path in payloads)}
                            blocked, errors = [], []

                            def route(handler, request, *, permitted=allowed, failures=blocked):
                                if request.url.split("#", 1)[0] in permitted:
                                    handler.continue_()
                                else:
                                    failures.append(True)
                                    handler.abort()

                            context.route("**/*", route)
                            page = context.new_page()
                            page.set_default_timeout(5000)
                            page.on(
                                "pageerror", lambda error, failures=errors: failures.append(True)
                            )
                            if scene.world:
                                page.on(
                                    "console",
                                    lambda message, failures=errors: (
                                        failures.append(True) if message.type == "error" else None
                                    ),
                                )
                                page.on(
                                    "requestfailed",
                                    lambda request, failures=errors: failures.append(True),
                                )
                            page.goto(origin + "/", wait_until="networkidle", timeout=15000)
                            metrics = page.evaluate("""() => ({
                              overflow: document.documentElement.scrollWidth > innerWidth,
                              sceneWidth: document.querySelector('.scene-frame')
                                .getBoundingClientRect().width,
                              loaded: [...document.images].every(
                                i => i.complete && i.naturalWidth > 0)
                            })""")
                            if (
                                metrics["overflow"]
                                or (not scene.world and metrics["sceneWidth"] != expected)
                                or (scene.world and not 0 < metrics["sceneWidth"] <= width)
                                or not metrics["loaded"]
                                or not page.get_by_role("heading", level=1).is_visible()
                            ):
                                raise PageError("project_frontend_layout_failed")
                            if scene.world and width >= scene.world.width + 96:
                                scale = metrics["sceneWidth"] / scene.world.width
                                if scale != int(scale):
                                    raise PageError("world_non_integer_scale")
                            if scene.world:
                                world_evidence.append(check_world(page, scene.world, output, width))
                            for link in page.locator(".project-hotspot").all():
                                target = link.get_attribute("href")
                                link.focus()
                                page.keyboard.press("Enter")
                                if target.startswith("#"):
                                    if (
                                        page.evaluate("location.hash") != target
                                        or not page.locator(target).is_visible()
                                    ):
                                        raise PageError("project_frontend_hotspot_failed")
                                else:
                                    page.wait_for_url(
                                        origin + "/reader/index.html", wait_until="domcontentloaded"
                                    )
                                    if page.url != origin + "/reader/index.html":
                                        raise PageError("project_frontend_reader_failed")
                                    page.goto(origin + "/", wait_until="networkidle")
                            for details in page.locator("details").all():
                                details.locator("summary").click()
                                if details.get_attribute("open") is None:
                                    raise PageError("project_frontend_disclosure_failed")
                                details.locator("summary").click()
                            page.get_by_role("link", name="Read the case study", exact=True).click()
                            if (
                                page.url != origin + "/reader/index.html"
                                or not page.get_by_role("heading", level=1).is_visible()
                            ):
                                raise PageError("project_frontend_reader_failed")
                            page.goto(origin + "/", wait_until="networkidle")
                            page.locator(".skip-link").focus()
                            page.keyboard.press("Enter")
                            if page.evaluate("document.activeElement.id") != "main":
                                raise PageError("project_frontend_keyboard_failed")
                            page.locator("main").evaluate("element => element.blur()")
                            page.evaluate("scrollTo(0,0)")
                            image = page.screenshot(
                                full_page=True, animations="disabled", timeout=15000
                            )
                            check = ViewportCheck(
                                width=width,
                                height=height,
                                screenshot_sha256=hashlib.sha256(image).hexdigest(),
                                screenshot_bytes=len(image),
                            )
                            with (output / f"{width}.png").open("xb") as stream:
                                stream.write(image)
                            if blocked or errors:
                                raise PageError("project_frontend_unexpected_requests_or_errors")
                            checks.append(check)
        except (Error, AssertionError):
            raise PageError("project_browser_check_failed") from None
        finally:
            server.shutdown()
            thread.join(timeout=5)
    if package_digest(read_project_scene(directory)[1]) != digest:
        raise PageError("project_changed_during_validation")
    report_type = WorldFrontendReport if scene.world else ProjectFrontendReport
    report = report_type(
        package_sha256=digest,
        browser_version=version,
        viewports=tuple(checks),
        **({"world_evidence": tuple(world_evidence)} if scene.world else {}),
    )
    with (output / "validation.json").open("xb") as stream:
        stream.write(report.model_dump_json(indent=2).encode())
    return report
