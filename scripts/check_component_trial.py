"""Capture fixed-runtime component trials; never serve or execute model programs."""

import argparse
import hashlib
import json
import threading
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from portfolio_agent.frontend import browser_environment
from portfolio_agent.preview_server import TYPES, snapshot_server


def check(directory):
    pages = [
        name for name in ("base", "first", "revised") if (directory / f"{name}.html").is_file()
    ]
    if not pages:
        print(json.dumps({"status": "skipped", "reason": "no_rendered_candidate"}))
        return
    output = directory / "browser"
    output.mkdir(exist_ok=False)
    files = {
        p.name: p.read_bytes()
        for p in directory.iterdir()
        if p.is_file() and p.suffix in {".html", ".png", ".ttf"}
    }
    files["index.html"] = files[pages[-1] + ".html"]
    TYPES[".ttf"] = "font/ttf"
    csp = (
        "default-src 'none'; img-src 'self'; font-src 'self'; style-src 'unsafe-inline'; "
        "script-src 'none'; connect-src 'none'; base-uri 'none'; frame-src 'none'; "
        "form-action 'none'"
    )
    captures, errors, blocked = [], [], []
    with snapshot_server(files, 0, csp=csp) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}/"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, env=browser_environment())
                for width, height in ((1100, 900), (390, 844)):
                    context = browser.new_context(
                        viewport={"width": width, "height": height},
                        reduced_motion="reduce",
                        has_touch=width == 390,
                    )

                    def route_request(route):
                        if urlsplit(route.request.url).netloc == urlsplit(base).netloc:
                            route.continue_()
                        else:
                            blocked.append(route.request.url)
                            route.abort()

                    context.route("**/*", route_request)
                    page = context.new_page()
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    for name in pages:
                        assert (
                            page.goto(base + name + ".html", wait_until="networkidle").status == 200
                        )
                        page.evaluate("document.fonts.ready")
                        assert page.evaluate('document.fonts.check("20px Pixel")')
                        assert page.locator("h1").count() == 1
                        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
                        assert page.locator(".art img").evaluate(
                            "e=>e.getBoundingClientRect().width >= Math.min("
                            "e.naturalWidth,document.querySelector('main').clientWidth/2)"
                        )
                        assert (
                            page.locator(".motion").evaluate("e=>getComputedStyle(e).animationName")
                            == "none"
                        )
                        path = output / f"{name}-{width}.png"
                        page.screenshot(path=str(path), full_page=True)
                        captures.append(
                            {
                                "path": path.name,
                                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                            }
                        )
                    page.emulate_media(reduced_motion="no-preference")
                    page.locator(".motion").evaluate("e=>getComputedStyle(e).animationName")
                    context.close()
                browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
    if blocked or errors:
        raise ValueError("component_browser_error")
    report = {
        "status": "passed",
        "checks": [
            "desktop_mobile",
            "local_assets",
            "readable_font",
            "no_overflow",
            "reduced_motion",
            "artwork_not_collapsed",
        ],
        "screenshots": captures,
        "artistic_quality": "requires_visual_review",
        "design_approved": False,
        "publication_authorized": False,
    }
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    check(parser.parse_args().directory)
