"""Versioned world composition, canonical assets, CSS and restricted browser runtime."""

import base64
import hashlib
import html
import json
import re
from importlib.resources import files
from typing import Literal

from pydantic import Field, model_validator

from .artwork import identity
from .content_models import Digest
from .evidence import Record, json_object
from .pages import PageError, _bounded_file, _safe_directory
from .pixel_drawing import PixelDrawing, render_drawing


def runtime_bytes():
    return files("portfolio_agent").joinpath("page_assets/pixel-world.js").read_bytes()


def world_csp():
    digest = base64.b64encode(hashlib.sha256(runtime_bytes()).digest()).decode()
    return (
        "default-src 'none'; img-src 'self'; style-src 'self'; "
        f"script-src 'sha256-{digest}'; connect-src 'none'; "
        "base-uri 'none'; form-action 'none'; object-src 'none'"
    )


class WorldLayer(Record):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    drawing: PixelDrawing | None = None
    asset_id: Digest | None = None
    x: int = Field(ge=0, le=511, strict=True, default=0)
    y: int = Field(ge=0, le=511, strict=True, default=0)
    width: int = Field(ge=1, le=512, strict=True)
    height: int = Field(ge=1, le=512, strict=True)
    frames: int = Field(ge=1, le=16, strict=True, default=1)
    frame_ms: int = Field(ge=80, le=5000, strict=True, default=240)
    behavior: Literal["still", "hover", "ambient", "toggle"] = "still"
    parallax: int = Field(ge=0, le=4, strict=True, default=0)

    @model_validator(mode="after")
    def source(self):
        if (self.drawing is None) == (self.asset_id is None):
            raise ValueError("choose drawing or exact artwork revision")
        if self.drawing and (self.width, self.height, self.frames, self.frame_ms) != (
            self.drawing.width,
            self.drawing.height,
            len(self.drawing.frames),
            self.drawing.frame_ms,
        ):
            raise ValueError("atlas metadata mismatch")
        return self


class PixelWorld(Record):
    contract: Literal["pixel-world-v1"] = "pixel-world-v1"
    mood: str = Field(min_length=1, max_length=600)
    width: int = Field(ge=160, le=512, strict=True, default=320)
    height: int = Field(ge=100, le=512, strict=True, default=200)
    layers: tuple[WorldLayer, ...] = Field(min_length=1, max_length=12)
    seed: int = Field(ge=0, le=2147483647, strict=True, default=451)
    particles: int = Field(ge=0, le=32, strict=True, default=12)
    reference_revision: Digest | None = None

    @model_validator(mode="after")
    def geometry(self):
        if len({layer.key for layer in self.layers}) != len(self.layers):
            raise ValueError("duplicate layer")
        if any(
            layer.x + layer.width > self.width or layer.y + layer.height > self.height
            for layer in self.layers
        ):
            raise ValueError("layer outside world")
        if (
            sum(sum(map(len, layer.drawing.frames)) for layer in self.layers if layer.drawing)
            > 16384
        ):
            raise ValueError("world drawing budget exceeded")
        return self


def load_world(path):
    _safe_directory(path.absolute().parent)
    return PixelWorld.model_validate(
        json.loads(_bounded_file(path, 1024 * 1024), object_pairs_hook=json_object)
    )


def world_payloads(world, artwork, images):
    result = {
        "world.json": world.model_dump_json(indent=2).encode(),
        "assets/pixel-world.js": runtime_bytes(),
    }
    records = {record.id: record for record in artwork.records()}
    for layer in world.layers:
        if layer.drawing:
            data = render_drawing(layer.drawing)
        else:
            record = records.get(layer.asset_id)
            if (
                record is None
                or record.format != "PNG"
                or (record.width, record.height) != (layer.width * layer.frames, layer.height)
            ):
                raise PageError("world_artwork_binding_mismatch")
            data = images["assets/" + record.filename]
        result[f"assets/world-{layer.key}.png"] = data
    return result


def world_markup(world):
    layers = "".join(
        f'<span class="world-layer layer-{layer.key}" data-behavior="{layer.behavior}" '
        f'data-parallax="{layer.parallax}" aria-hidden="true"></span>'
        for layer in world.layers
    )
    return (
        f'<div class="pixel-world" data-seed="{world.seed}" '
        f'data-particles="{world.particles}" role="img" tabindex="0" '
        f'aria-label="{html.escape(world.mood, quote=True)}">{layers}'
        '<canvas class="world-dust" width="320" height="200" aria-hidden="true"></canvas>'
        "</div>"
    )


def world_styles(world):
    css = files("portfolio_agent").joinpath("page_assets/pixel-world.css").read_bytes()
    rules = [
        f".pixel-world{{aspect-ratio:{world.width}/{world.height}}}",
        f".world-enabled .scene-frame{{width:min(100%,{world.width}px);height:auto;}}",
        f"@media(min-width:{world.width * 2 + 96}px){{.world-enabled .scene-frame"
        f"{{width:min(100%,{world.width * 2}px);}}}}",
        f"@media(min-width:{world.width * 3 + 96}px){{.world-enabled .scene-frame"
        f"{{width:min(100%,{world.width * 3}px);}}}}",
        ".world-enabled .scene-frame>img{display:none}",
    ]
    for layer in world.layers:
        rules.append(
            f".layer-{layer.key}{{left:{layer.x / world.width * 100:.6f}%;"
            f"top:{layer.y / world.height * 100:.6f}%;width:{layer.width / world.width * 100:.6f}%;"
            f"height:{layer.height / world.height * 100:.6f}%;"
            f"background-image:url('world-{layer.key}.png');"
            f"background-size:{layer.frames * 100}% 100%;"
            f"--last:{100 if layer.frames > 1 else 0}%;"
            f"animation-duration:{layer.frame_ms * max(1, layer.frames - 1)}ms;"
            f"animation-timing-function:steps({max(1, layer.frames - 1)},end);}}"
        )
    return css + "\n".join(rules).encode()


def enhance_html(document, world):
    sri = base64.b64encode(hashlib.sha256(runtime_bytes()).digest()).decode()
    text = document.decode().replace('<body class="', '<body class="world-enabled ')
    text = text.replace(
        '<div class="scene-frame">', '<div class="scene-frame">' + world_markup(world)
    )
    text = text.replace(
        '<p class="scene-caption">',
        '<div class="world-controls"><button type="button" class="world-toggle" '
        'aria-pressed="false">Change the lighting</button>'
        '<button type="button" class="world-motion" aria-pressed="false">Pause atmosphere</button>'
        '</div><p class="scene-caption">',
    )
    # Hotspot coordinates describe the original 320x200 frame; proportions are retained.
    text = re.sub(
        r"</body>",
        f'<script src="assets/pixel-world.js" integrity="sha256-{sri}" '
        'crossorigin="anonymous" defer></script></body>',
        text,
    )
    return text.encode()


def world_identity(world):
    return identity(world.model_dump(mode="json"))
