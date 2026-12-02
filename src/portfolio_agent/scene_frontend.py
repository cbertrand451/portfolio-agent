"""Real-browser QA for synthetic scene packages, without granting design approval."""

import hashlib
import json
from threading import Thread
from typing import Literal

from .design_models import FrontendReport, ViewportCheck
from .frontend import browser_environment, package_digest
from .pages import PageError, _safe_directory
from .scenes import read_scene, scene_server


class SceneFrontendReport(FrontendReport):
    contract: Literal["pixel-scene-frontend-validation-v2"] = "pixel-scene-frontend-validation-v2"
    checks: tuple[str, ...] = (
        "pixel_scales",
        "scene_controls_or_plain_art_navigation",
        "hero_title_asset",
        "example_links",
        "keyboard_access",
        "no_horizontal_overflow",
        "no_external_requests",
    )


def validate_scene(directory, output):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise PageError("preview_browser_setup_required") from None
    manifest, payloads = read_scene(directory)
    if manifest.contract != "pixel-scene-preview-v2":
        raise PageError("scene_rebuild_required_for_current_visual_policy")
    artwork = json.loads(payloads.get("artwork.json", b"{}"))
    custom_scene = artwork.get("hero_scene") is not None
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
    checks = []
    with scene_server(directory, 0) as server:
        if package_digest(server.payloads) != digest:
            raise PageError("scene_changed_during_validation")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                with playwright.chromium.launch(
                    headless=True, env=browser_environment()
                ) as browser:
                    version = browser.version
                    for width, height, art_width in ((390, 844, 320), (1280, 900, 960)):
                        with browser.new_context(
                            viewport={"width": width, "height": height},
                            reduced_motion="reduce",
                            service_workers="block",
                        ) as context:
                            origin = f"http://127.0.0.1:{server.server_port}"
                            blocked, errors = [], []
                            allowed = {origin + "/", *(origin + "/" + path for path in payloads)}

                            def route(handler, request, *, allowed_urls=allowed, failures=blocked):
                                if request.url.split("#", 1)[0] in allowed_urls:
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
                            page.goto(origin + "/", wait_until="networkidle", timeout=15000)
                            metrics = page.evaluate("""() => ({
                              width: document.querySelector('.scene-frame')
                                .getBoundingClientRect().width,
                              overflow: document.documentElement.scrollWidth > innerWidth,
                              loaded: [...document.querySelectorAll('img')].every(
                                image => image.complete && image.naturalWidth > 0)
                            })""")
                            if (
                                metrics["width"] != art_width
                                or metrics["overflow"]
                                or not metrics["loaded"]
                            ):
                                raise PageError("scene_layout_check_failed")
                            if (
                                "artwork.json" in payloads
                                and page.locator("h1 .hero-lettering").count() != 1
                            ):
                                raise PageError("scene_pixel_title_missing")
                            if not custom_scene:
                                lamp = page.get_by_role("checkbox", name="Desk lamp")
                                lamp.focus()
                                page.keyboard.press("Space")
                                if (
                                    page.locator(".lamp-light").evaluate(
                                        "element => getComputedStyle(element).opacity"
                                    )
                                    != "0"
                                ):
                                    raise PageError("scene_lamp_check_failed")
                                page.keyboard.press("Space")
                                if (
                                    page.locator(".lamp-light").evaluate(
                                        "element => getComputedStyle(element).opacity"
                                    )
                                    != "1"
                                ):
                                    raise PageError("scene_lamp_check_failed")
                                navigation = (
                                    (
                                        page.get_by_role(
                                            "link", name="Computer: explore case studies"
                                        ),
                                        "#projects",
                                    ),
                                    (
                                        page.get_by_role(
                                            "link", name="Bookshelf: read field notes"
                                        ),
                                        "#notes",
                                    ),
                                )
                            else:
                                if page.locator(".scene-hotspot, #desk-lamp").count():
                                    raise PageError("scene_custom_art_has_unverified_controls")
                                navigation = tuple(
                                    (link, link.get_attribute("href"))
                                    for link in page.locator(".room-alternatives a").all()
                                )
                            for link, target in navigation:
                                link.focus()
                                page.keyboard.press("Enter")
                                if page.evaluate("location.hash") != target:
                                    raise PageError("scene_hotspot_check_failed")
                            for details in page.locator("details").all():
                                details.locator("summary").click()
                                if details.get_attribute("open") is None:
                                    raise PageError("scene_notes_check_failed")
                                details.locator("summary").click()
                            links = page.locator(".project-list a")
                            for index in range(3):
                                expected = links.nth(index).get_attribute("href")
                                links.nth(index).click()
                                if (
                                    page.url != origin + "/" + expected
                                    or not page.get_by_role("heading", level=1).is_visible()
                                ):
                                    raise PageError("scene_example_check_failed")
                                page.goto(origin + "/", wait_until="networkidle")
                            page.locator(".skip-link").focus()
                            page.keyboard.press("Enter")
                            if page.evaluate("document.activeElement.id") != "main":
                                raise PageError("scene_keyboard_check_failed")
                            page.locator("main").evaluate("element => element.blur()")
                            page.evaluate("scrollTo(0, 0)")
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
                                raise PageError("scene_unexpected_requests_or_errors")
                            checks.append(check)
        except Error:
            raise PageError("scene_browser_check_failed") from None
        finally:
            server.shutdown()
            thread.join(timeout=5)
    if package_digest(read_scene(directory)[1]) != digest:
        raise PageError("scene_changed_during_validation")
    report = SceneFrontendReport(
        package_sha256=digest, browser_version=version, viewports=tuple(checks)
    )
    with (output / "validation.json").open("xb") as stream:
        stream.write(report.model_dump_json(indent=2).encode())
    return report
