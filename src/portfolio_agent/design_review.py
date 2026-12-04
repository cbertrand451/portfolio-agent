"""Browser outcomes for generated design drafts; passing is never artistic approval."""

import hashlib
import json
import threading
from urllib.parse import urlsplit

from .design_render import design_server, read_design
from .frontend import browser_environment
from .pages import PageError


def validate_design(directory, output):
    from playwright.sync_api import expect, sync_playwright

    draft, _ = read_design(directory)
    if output.exists():
        raise PageError("design_check_output_exists")
    output.mkdir(parents=True)
    captures = []
    errors = []
    blocked = []
    with design_server(directory) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}/"
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True, env=browser_environment())
                for width, height in ((1280, 900), (390, 844)):
                    context = browser.new_context(
                        viewport={"width": width, "height": height}, has_touch=width == 390
                    )

                    def route_request(route):
                        if urlsplit(route.request.url).netloc == urlsplit(base).netloc:
                            route.continue_()
                        else:
                            blocked.append(route.request.url)
                            route.abort()

                    context.route("**/*", route_request)
                    page = context.new_page()
                    page.on("pageerror", lambda err: errors.append(str(err)))
                    page.on(
                        "console",
                        lambda msg: errors.append(msg.text) if msg.type == "error" else None,
                    )
                    assert page.goto(base, wait_until="networkidle").status == 200
                    page.evaluate("document.fonts.ready")
                    assert page.evaluate('document.fonts.check("20px Pixelify")')
                    assert page.locator("h1").count() == 1
                    assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
                    early_link = page.locator(".entrance .button")
                    early_link.scroll_into_view_if_needed()
                    assert early_link.evaluate(
                        "e=>{const r=e.getBoundingClientRect();return e.contains("
                        "document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))}"
                    )
                    page.evaluate("scrollTo(0,0)")
                    page.keyboard.press("Tab")
                    assert page.locator(".skip").evaluate("e=>e===document.activeElement")
                    page.keyboard.press("Tab")
                    page.locator(".hero .button").click()
                    assert page.url.endswith("#story")
                    for button in page.locator("button.reveal").all():
                        button.focus()
                        page.keyboard.press("Enter")
                        assert button.get_attribute("aria-expanded") == "true"
                        note = page.locator("#" + button.get_attribute("aria-controls"))
                        assert note.is_visible()
                    page.locator(".motion").click()
                    assert page.locator("html").evaluate('e=>e.classList.contains("paused")')
                    for art in page.locator(".ambient figure").all():
                        assert art.evaluate("e=>getComputedStyle(e).animationPlayState") == "paused"
                    page.locator(".motion").click()
                    page.emulate_media(reduced_motion="reduce")
                    expect(page.locator(".motion")).to_be_disabled()
                    assert page.locator(".chapter").count() == len(draft.plan.chapters)
                    page.evaluate("scrollTo(0,0)")
                    for filename, view in (("index.html", "page"), ("card.html", "card")):
                        if view == "card":
                            page.goto(base + filename, wait_until="networkidle")
                        page.locator("img").evaluate_all(
                            "(images)=>Promise.all(images.map(i=>i.decode()))"
                        )
                        assert not page.evaluate("document.documentElement.scrollWidth>innerWidth")
                        name = f"{view}-{width}.png"
                        data = page.screenshot(full_page=True, animations="allow")
                        (output / name).write_bytes(data)
                        captures.append({"path": name, "sha256": hashlib.sha256(data).hexdigest()})
                    page.locator(".collectible").click()
                    assert page.url.endswith("index.html")
                    context.close()
                browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
    if errors or blocked:
        raise PageError("design_browser_errors")
    report = {
        "contract": "project-design-browser-review-v1",
        "status": "passed",
        "receipt_sha256": hashlib.sha256((directory / "receipt.json").read_bytes()).hexdigest(),
        "layout": draft.plan.layout,
        "provider": draft.provider.model_dump(mode="json"),
        "checks": [
            "font",
            "responsive_no_overflow",
            "keyboard_and_touch",
            "reveal_notes",
            "pause",
            "reduced_motion",
            "card_navigation",
            "local_assets_only",
        ],
        "screenshots": captures,
        "artistic_quality": "requires_human_review",
        "content_review_required": True,
        "design_approved": False,
        "publication_authorized": False,
    }
    (output / "validation-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return report
