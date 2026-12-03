"""Outcome checks and browser evidence for the local basketball story proposal."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from portfolio_agent.frontend import browser_environment


def check(base, study, output):
    output.mkdir(parents=True, exist_ok=False)
    results, screenshots, errors, blocked = [], [], [], []
    approved = json.loads((study / "approved-wording.json").read_text(encoding="utf-8"))["wording"]

    def capture(page, name, full=True):
        path = output / (name + ".png")
        # Observe the site's real animation state; screenshot-side cancellation can
        # restart CSS sprite animations independently of the page's pause control.
        page.screenshot(path=str(path), full_page=full, animations="allow")
        screenshots.append(
            {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        )

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, env=browser_environment())
        for width, height in ((1280, 900), (390, 844), (320, 740), (768, 900)):
            context = browser.new_context(
                viewport={"width": width, "height": height},
                is_mobile=width <= 390,
                has_touch=width <= 390,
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
            violations = []
            page.on(
                "console",
                lambda msg, log=violations: log.append(msg.text) if msg.type == "error" else None,
            )
            response = page.goto(base, wait_until="networkidle")
            assert response.status == 200
            page.evaluate("document.fonts.ready")
            page.locator("img").evaluate_all("(images)=>Promise.all(images.map(i=>i.decode()))")
            assert page.evaluate('document.fonts.check("20px Pixel")')
            assert page.locator("h1").count() == 1
            assert page.locator(".hero-title .ticket").inner_text() == "By Colin Bertrand"
            title_box = page.locator(".hero-title .title-art").bounding_box()
            byline_box = page.locator(".hero-title .ticket").bounding_box()
            assert byline_box["y"] >= title_box["y"] + title_box["height"]
            early_app = page.locator("#journey-start .early-app")
            assert early_app.get_attribute("href") == "https://illini-basketball.streamlit.app"
            early_box = early_app.bounding_box()
            first_chapter = page.locator("#gather").bounding_box()
            assert early_box["y"] + early_box["height"] < first_chapter["y"]
            hero_action = page.locator(".hero-bottom a").bounding_box()
            assert hero_action["y"] + hero_action["height"] <= height - 68
            assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"), width
            page.keyboard.press("Tab")
            assert page.locator(".skip").evaluate("(el)=>el===document.activeElement")
            page.keyboard.press("Tab")
            page.locator("#lights").click()
            assert page.locator(".hero").evaluate('(el)=>el.classList.contains("lights-off")')
            page.locator("#lights").click()
            capture(page, f"hero-{width}", False)
            if width in (1280, 390):
                capture(page, f"page-{width}")
            # Native anchor, content disclosures and keyboard/touch share actual outcomes.
            page.locator(".hero-bottom a").click()
            page.wait_for_function('location.hash === "#journey-start"')
            page.wait_for_timeout(700)
            if width in (1280, 390):
                page.locator("#journey-start").evaluate(
                    "el=>el.scrollIntoView({block:'start',behavior:'instant'})"
                )
                capture(page, f"early-app-{width}", False)
            page.locator('[aria-controls="source-notes"]').click()
            assert page.locator("#source-notes").is_visible()
            page.locator("#profiles").focus()
            page.keyboard.press("Enter")
            assert page.locator("#profile-note").is_visible()
            assert page.locator(".profile-stack").evaluate(
                '(el)=>el.classList.contains("profiles-open")'
            )
            page.wait_for_timeout(350)
            if width in (1280, 390):
                page.locator("#players").scroll_into_view_if_needed()
                capture(page, f"profiles-{width}", False)
            page.locator(".map-hotspot").click()
            assert page.locator("#map-note").is_visible()
            if width in (1280, 390):
                page.locator("#hometowns").scroll_into_view_if_needed()
                capture(page, f"map-{width}", False)
            assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"), (
                f"expanded {width}"
            )
            # Both sprite frames and the route position actually change.
            player = page.locator(".route-player")
            page.evaluate("scrollTo(0,1300)")
            page.wait_for_timeout(800)
            before = player.evaluate("(el)=>getComputedStyle(el).transform")
            frame_before = player.evaluate("(el)=>getComputedStyle(el).backgroundPosition")
            page.wait_for_timeout(220)
            frame_after = player.evaluate("(el)=>getComputedStyle(el).backgroundPosition")
            assert frame_before != frame_after, f"No dribble animation {width}"
            page.evaluate("scrollTo(0,2100)")
            page.wait_for_timeout(800)
            after = player.evaluate("(el)=>getComputedStyle(el).transform")
            assert before != after, f"Player did not follow path {width}"
            page.locator("#motion").click()
            page.wait_for_timeout(100)
            paused = player.evaluate("(el)=>getComputedStyle(el).transform")
            frame = player.evaluate("(el)=>getComputedStyle(el).backgroundPosition")
            page.evaluate("scrollTo(0,2800)")
            page.wait_for_timeout(800)
            assert player.evaluate("(el)=>getComputedStyle(el).transform") == paused
            assert player.evaluate("(el)=>getComputedStyle(el).backgroundPosition") == frame, {
                "before": frame,
                "after": player.evaluate("(el)=>getComputedStyle(el).backgroundPosition"),
                "state": player.evaluate("(el)=>getComputedStyle(el).animationPlayState"),
                "root": page.locator("html").get_attribute("class"),
                "control": page.locator("#motion").inner_text(),
            }
            page.locator("#motion").click()
            page.wait_for_timeout(100)
            assert player.evaluate("(el)=>getComputedStyle(el).transform") != paused
            page.emulate_media(reduced_motion="reduce")
            page.wait_for_timeout(100)
            assert page.locator("#motion").is_disabled()
            assert player.evaluate("(el)=>getComputedStyle(el).animationName") == "none"
            reduced_position = player.evaluate("(el)=>getComputedStyle(el).transform")
            page.evaluate("scrollTo(0,3200)")
            page.wait_for_timeout(600)
            assert player.evaluate("(el)=>getComputedStyle(el).transform") == reduced_position
            page.locator("#records details").evaluate("(el)=>el.open=true")
            assert approved["data"] in page.locator("body").inner_text()
            assert approved["intro"] in page.locator("body").inner_text()
            if width in (1280, 390):
                page.locator("#records").scroll_into_view_if_needed()
                capture(page, f"reduced-{width}", False)
            page.goto(base + "card.html", wait_until="networkidle")
            page.evaluate("document.fonts.ready")
            assert approved["card"] in page.locator("body").inner_text()
            assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")
            if width in (1280, 390):
                capture(page, f"card-{width}")
            page.locator(".collectible").click()
            assert page.url.endswith("/index.html")
            assert not violations, violations
            results.append(
                {
                    "width": width,
                    "height": height,
                    "passed": True,
                    "checks": [
                        "fonts and images",
                        "no overflow",
                        "skip first",
                        "court lights",
                        "source disclosure",
                        "keyboard profile cards",
                        "touch/click map",
                        "animated sprite",
                        "scrolling player",
                        "pause freezes movement",
                        "resume",
                        "system reduced motion",
                        "approved copy",
                        "card navigation",
                        "CSP",
                    ],
                }
            )
            context.close()
        version = browser.version
        browser.close()
    assert not errors, errors
    assert not blocked, blocked
    report = {
        "contract": "editorial-story-browser-check-v1",
        "browser": version,
        "study_receipt_sha256": hashlib.sha256(
            (study / "study-receipt.json").read_bytes()
        ).hexdigest(),
        "results": results,
        "screenshots": screenshots,
        "browser_errors": errors,
        "external_requests": blocked,
        "design_approved": False,
        "publication_authorized": False,
    }
    (output / "validation-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({"passed": True, "viewports": len(results), "screenshots": len(screenshots)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("base")
    parser.add_argument("study", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    check(args.base, args.study, args.output)
