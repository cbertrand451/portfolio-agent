"""Real-browser evidence for the exact collectible-card package."""

import hashlib
from threading import Thread
from typing import Literal

from .cards import card_server, read_card
from .design_models import FrontendReport, ViewportCheck
from .frontend import browser_environment, package_digest
from .pages import PageError, _safe_directory


class CardFrontendReport(FrontendReport):
    contract: Literal["gallery-card-frontend-validation-v1"] = "gallery-card-frontend-validation-v1"
    checks: tuple[str, ...] = (
        "canonical_card_package",
        "loaded_card_art",
        "centered_title",
        "contained_title_art",
        "description_placement",
        "no_horizontal_overflow",
        "readable_summary",
        "keyboard_skip_link",
        "native_disclosures",
        "no_external_requests",
    )


def validate_card(directory, output):
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise PageError("preview_browser_setup_required") from None
    manifest, payloads = read_card(directory)
    if manifest.schema_version != 2:
        raise PageError("card_validation_requires_current_package")
    digest = package_digest(payloads)
    output = output.absolute()
    if any(
        p.casefold() in {"..", ".git", ".codex", ".agents", ".ssh", ".aws"} for p in output.parts
    ):
        raise PageError("preview_unsafe_path")
    _safe_directory(output.parent, create=True)
    try:
        output.mkdir()
    except FileExistsError:
        raise PageError("preview_output_exists") from None
    checks = []
    with card_server(directory, 0) as server:
        if package_digest(server.payloads) != digest:
            raise PageError("card_changed_during_validation")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                with playwright.chromium.launch(
                    headless=True, env=browser_environment()
                ) as browser:
                    version = browser.version
                    for width, height in ((390, 844), (1280, 900)):
                        with browser.new_context(
                            viewport={"width": width, "height": height},
                            reduced_motion="reduce",
                            service_workers="block",
                        ) as context:
                            origin = f"http://127.0.0.1:{server.server_port}"
                            allowed = {origin + "/", *(origin + "/" + p for p in payloads)}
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
                            response = page.goto(
                                origin + "/", wait_until="networkidle", timeout=15000
                            )
                            metrics = page.evaluate("""() => {
                              const art = document.querySelector('.art').getBoundingClientRect();
                              const title = document.querySelector('.hero-title')
                                .getBoundingClientRect();
                              const image = document.querySelector('.hero-title img')
                                .getBoundingClientRect();
                              const unit = document.querySelector('.card-unit');
                              const description = document.querySelector('.description');
                              return {
                                overflow: document.documentElement.scrollWidth > innerWidth,
                                loaded: [...document.images].every(
                                  i => i.complete && i.naturalWidth > 0),
                                centered: Math.abs(
                                  title.x + title.width/2 - art.x - art.width/2) < 2
                                  && Math.abs(title.y + title.height/2 - art.y - art.height/2) < 2,
                                contained: image.x >= art.x && image.y >= art.y
                                  && image.right <= art.right && image.bottom <= art.bottom
                                  && Math.abs(art.width / art.height - 0.8) < 0.02,
                                placement: unit.dataset.description === 'bottom'
                                  ? description.parentElement.classList.contains('card')
                                  : description.parentElement === unit,
                                readable: parseFloat(getComputedStyle(description).fontSize) >= 16,
                                heading: document.querySelectorAll('h1').length === 1
                              };
                            }""")
                            if (
                                response.status != 200
                                or metrics["overflow"]
                                or not all(
                                    metrics[k]
                                    for k in (
                                        "loaded",
                                        "centered",
                                        "contained",
                                        "placement",
                                        "readable",
                                        "heading",
                                    )
                                )
                            ):
                                raise PageError("card_frontend_layout_failed")
                            page.locator(".skip").focus()
                            page.keyboard.press("Enter")
                            if page.evaluate("document.activeElement.id") != "main":
                                raise PageError("card_frontend_keyboard_failed")
                            summary = page.locator("details > summary")
                            summary.focus()
                            page.keyboard.press("Enter")
                            if page.locator("details").get_attribute("open") is None:
                                raise PageError("card_frontend_disclosure_failed")
                            page.keyboard.press("Enter")
                            page.locator("main").evaluate("element => element.blur()")
                            page.evaluate("scrollTo(0,0)")
                            image = page.screenshot(
                                full_page=True, animations="disabled", timeout=15000
                            )
                            if blocked or errors:
                                raise PageError("card_frontend_unexpected_requests_or_errors")
                            check = ViewportCheck(
                                width=width,
                                height=height,
                                screenshot_sha256=hashlib.sha256(image).hexdigest(),
                                screenshot_bytes=len(image),
                            )
                            with (output / f"{width}.png").open("xb") as stream:
                                stream.write(image)
                            checks.append(check)
        except Error:
            raise PageError("card_browser_check_failed") from None
        finally:
            server.shutdown()
            thread.join(timeout=5)
    if package_digest(read_card(directory)[1]) != digest:
        raise PageError("card_changed_during_validation")
    report = CardFrontendReport(
        package_sha256=digest, browser_version=version, viewports=tuple(checks)
    )
    with (output / "validation.json").open("xb") as stream:
        stream.write(report.model_dump_json(indent=2).encode())
    return report
