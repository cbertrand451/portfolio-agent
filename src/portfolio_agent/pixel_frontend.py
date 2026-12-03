"""Behavioral assertions and state screenshots for the restricted world runtime."""

import hashlib
from typing import Literal

from pydantic import Field

from .content_models import Digest
from .evidence import Record
from .pages import PageError


class WorldScreenshot(Record):
    path: str = Field(pattern=r"^world-(390|1280)-[a-z-]+\.png$")
    sha256: Digest
    size: int = Field(ge=1, le=4 * 1024 * 1024)


class WorldViewportEvidence(Record):
    width: Literal[390, 1280]
    seed: int
    screenshots: tuple[WorldScreenshot, ...] = Field(min_length=3, max_length=5)
    checks: tuple[str, ...] = (
        "reduced_motion",
        "lighting_keyboard_and_touch",
        "sprite_hover",
        "pointer_parallax",
        "procedural_canvas",
        "pause_atmosphere",
    )


def check_world(page, world, output, width):
    from playwright.sync_api import expect

    screenshots = []
    art = page.locator(".pixel-world")
    toggle = page.get_by_role("button", name="Change the lighting")
    pause = page.get_by_role("button", name="Pause atmosphere")
    expect(toggle).to_have_attribute("aria-pressed", "false")

    def capture(state):
        path = f"world-{width}-{state}.png"
        data = page.screenshot(full_page=True, animations="disabled")
        with (output / path).open("xb") as stream:
            stream.write(data)
        screenshots.append(
            WorldScreenshot(path=path, sha256=hashlib.sha256(data).hexdigest(), size=len(data))
        )

    toggle.scroll_into_view_if_needed()
    capture("reduced")
    # Real keyboard activation, not a call to the event handler.
    toggle.focus()
    page.keyboard.press("Space")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    for layer in world.layers:
        if layer.behavior == "toggle" and layer.frames > 1:
            position = page.locator(f".layer-{layer.key}").evaluate(
                "el => getComputedStyle(el).backgroundPositionX"
            )
            if position != "100%":
                raise PageError("world_lighting_failed")
    capture("lit")
    if width == 390:
        toggle.tap()
    else:
        toggle.click()
    expect(toggle).to_have_attribute("aria-pressed", "false")

    for layer in page.locator(".world-layer").all():
        if layer.evaluate("el => getComputedStyle(el).animationName") != "none":
            raise PageError("world_reduced_motion_failed")
    frame = page.locator("canvas.world-dust").get_attribute("data-frame")
    page.wait_for_timeout(120)
    if page.locator("canvas.world-dust").get_attribute("data-frame") != frame:
        raise PageError("world_reduced_canvas_failed")

    page.emulate_media(reduced_motion="no-preference")
    art.scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('canvas.world-dust').dataset.frame !== '0'")
    art.focus()
    for layer in world.layers:
        if (
            layer.behavior == "hover"
            and page.locator(f".layer-{layer.key}").evaluate(
                "el => getComputedStyle(el).animationPlayState"
            )
            != "running"
        ):
            raise PageError("world_focus_animation_failed")
    box = art.bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.95, box["y"] + box["height"] * 0.15)
    for layer in world.layers:
        element = page.locator(f".layer-{layer.key}")
        if layer.behavior == "hover":
            if element.evaluate("el => getComputedStyle(el).animationPlayState") != "running":
                raise PageError("world_hover_failed")
            if layer.frames > 1:
                start = element.evaluate("el => getComputedStyle(el).backgroundPositionX")
                page.wait_for_function(
                    "args => getComputedStyle(document.querySelector('.layer-'+args.key))"
                    ".backgroundPositionX !== args.start",
                    arg={"key": layer.key, "start": start},
                )
        if layer.parallax and width == 1280:
            page.wait_for_function(
                "key => document.querySelector('.layer-'+key).style"
                ".getPropertyValue('--drift-x') !== ''",
                arg=layer.key,
            )
            if element.evaluate("el => el.style.getPropertyValue('--drift-x')") == "0px":
                raise PageError("world_pointer_failed")
    pause.click()
    expect(pause).to_have_attribute("aria-pressed", "true")
    stopped = page.locator("canvas.world-dust").get_attribute("data-frame")
    page.wait_for_timeout(120)
    if stopped != page.locator("canvas.world-dust").get_attribute("data-frame"):
        raise PageError("world_pause_failed")
    capture("paused")
    pause.click()
    page.emulate_media(reduced_motion="reduce")
    return WorldViewportEvidence(width=width, seed=world.seed, screenshots=tuple(screenshots))
