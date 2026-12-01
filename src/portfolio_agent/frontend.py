"""Opt-in real Chromium checks against an immutable loopback package snapshot."""

import hashlib
import json
import os
from html.parser import HTMLParser
from threading import Thread

from .design_models import FrontendReport, ViewportCheck
from .pages import CSP, PageError, _safe_directory, read_package
from .preview_server import preview_server


def package_digest(payloads):
    entries = {path: hashlib.sha256(data).hexdigest() for path, data in sorted(payloads.items())}
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


class Structure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.fragments, self.styles = [], [], []
        self.counts, self.csp = {}, None
        self.unsafe = False

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        self.counts[tag] = self.counts.get(tag, 0) + 1
        if tag in {"script", "iframe", "object", "embed", "base", "form", "style", "img"}:
            self.unsafe = True
        if any(key.startswith("on") or key == "style" for key in data):
            self.unsafe = True
        if "id" in data:
            self.ids.append(data["id"])
        if tag == "a":
            href = data.get("href", "")
            if href.startswith("#"):
                self.fragments.append(href[1:])
            elif not href.startswith("https://github.com/"):
                self.unsafe = True
        if tag == "link":
            self.styles.append((data.get("rel"), data.get("href")))
        if tag == "meta":
            directive = data.get("http-equiv", "").casefold()
            if directive == "content-security-policy":
                self.csp = data.get("content")
            elif directive:
                self.unsafe = True


def validate_structure(payloads):
    document = Structure()
    document.feed(payloads["index.html"].decode("utf-8"))
    if (
        document.unsafe
        or document.counts.get("h1") != 1
        or document.counts.get("main") != 1
        or document.counts.get("nav") != 1
        or document.styles != [("stylesheet", "assets/styles.css")]
        or document.csp != CSP
        or len(document.ids) != len(set(document.ids))
        or not set(document.fragments) <= set(document.ids)
        or not {"main", "evidence", "questions", "limitations"} <= set(document.ids)
    ):
        raise PageError("preview_frontend_invalid_structure")


def validate_frontend(directory, output):
    # A browser is optional for ordinary agent operations, mandatory for this command.
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        raise PageError("preview_browser_setup_required") from None
    _, payloads = read_package(directory)
    validate_structure(payloads)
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
    stage = "startup"
    with preview_server(directory, 0) as server:
        # Detect changes between validation and server materialization.
        if package_digest(server.payloads) != digest:
            raise PageError("preview_package_changed")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                environment = {
                    key: value
                    for key, value in os.environ.items()
                    if not any(
                        part in key.upper() for part in ("TOKEN", "SECRET", "PASSWORD", "API_KEY")
                    )
                }
                with playwright.chromium.launch(headless=True, env=environment) as browser:
                    version = browser.version
                    for width, height in ((390, 844), (1280, 900)):
                        with browser.new_context(
                            viewport={"width": width, "height": height},
                            reduced_motion="reduce",
                            service_workers="block",
                            accept_downloads=False,
                        ) as context:
                            origin = f"http://127.0.0.1:{server.server_port}"
                            blocked, errors = [], []

                            def route(
                                request_route, request, *, allowed_origin=origin, requests=blocked
                            ):
                                url = request.url
                                if url.split("#", 1)[0] not in {
                                    allowed_origin + "/",
                                    allowed_origin + "/assets/styles.css",
                                }:
                                    requests.append(True)
                                    request_route.abort()
                                else:
                                    request_route.continue_()

                            context.route("**/*", route)
                            page = context.new_page()
                            page.set_default_timeout(5000)
                            page.on("pageerror", lambda error, target=errors: target.append(True))
                            stage = "load"
                            response = page.goto(
                                origin + "/", wait_until="networkidle", timeout=15000
                            )
                            if response is None or response.status != 200:
                                raise PageError("preview_frontend_http_failure")
                            metrics = page.evaluate("""() => ({
                                overflow: document.documentElement.scrollWidth > innerWidth,
                                font: parseFloat(getComputedStyle(document.body).fontSize),
                                background: getComputedStyle(document.body).backgroundColor,
                                sections: [...document.querySelectorAll('main section')].every(
                                  e => e.getBoundingClientRect().width > 0)
                            })""")
                            if (
                                metrics["overflow"]
                                or metrics["font"] < 16
                                or not metrics["sections"]
                                or metrics["background"] == "rgba(0, 0, 0, 0)"
                            ):
                                raise PageError("preview_frontend_layout_failure")
                            stage = "navigation"
                            for link in page.locator("nav a").all():
                                target = link.get_attribute("href")
                                link.click()
                                if (
                                    page.evaluate("location.hash") != target
                                    or not page.locator(target).is_visible()
                                ):
                                    raise PageError("preview_frontend_navigation_failure")
                            stage = "disclosure"
                            for details in page.locator("details").all():
                                details.locator("summary").click()
                                if details.get_attribute("open") is None:
                                    raise PageError("preview_frontend_disclosure_failure")
                                details.locator("summary").click()
                            stage = "keyboard"
                            page.locator(".skip-link").focus()
                            page.keyboard.press("Enter")
                            if page.evaluate("document.activeElement.id") != "main":
                                raise PageError("preview_frontend_keyboard_failure")
                            page.locator("main").evaluate("element => element.blur()")
                            page.evaluate("scrollTo(0, 0)")
                            stage = "screenshot"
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
                                raise PageError("preview_frontend_unexpected_requests_or_errors")
                            checks.append(check)
        except Error:
            raise PageError(f"preview_browser_{stage}_failed") from None
        finally:
            server.shutdown()
            thread.join(timeout=5)
    if package_digest(read_package(directory)[1]) != digest:
        raise PageError("preview_package_changed")
    report = FrontendReport(package_sha256=digest, browser_version=version, viewports=tuple(checks))
    with (output / "validation.json").open("xb") as stream:
        stream.write(report.model_dump_json(indent=2).encode())
    return report
