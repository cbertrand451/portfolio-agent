"""Phase 8a: original, unpublished scene foundations and portable synthetic demos."""

import hashlib
import html
import json
import re
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .benchmarks import CASES
from .evidence import Record, json_object
from .pages import PageError, PreviewFile, _bounded_file, _safe_directory, build_demo, read_package
from .preview_server import snapshot_server
from .scene_art import studio_svg

SCENE_CSP = (
    "default-src 'none'; img-src 'self'; style-src 'self'; "
    "base-uri 'none'; form-action 'none'; object-src 'none'"
)
HexColor = Annotated[str, Field(pattern=r"^#[0-9a-f]{6}$")]


class WorldPalette(Record):
    ink: HexColor = "#141e28"
    wall: HexColor = "#303d46"
    wall_edge: HexColor = "#35444d"
    sky: HexColor = "#293d59"
    forest: HexColor = "#1d303c"
    wood_dark: HexColor = "#503d36"
    wood: HexColor = "#956447"
    wood_light: HexColor = "#bc9162"
    paper: HexColor = "#f1e8d2"
    amber: HexColor = "#edbb6e"
    sage: HexColor = "#9cac7b"
    teal: HexColor = "#79b5ac"
    screen: HexColor = "#21383e"
    clay: HexColor = "#b67758"
    rug: HexColor = "#876371"


class WorldTokens(Record):
    contract: Literal["pixel-world-tokens-v1"] = "pixel-world-tokens-v1"
    palette: WorldPalette = WorldPalette()
    canvas: tuple[Literal[320], Literal[200]] = (320, 200)
    display_scales: tuple[Literal[1], Literal[2], Literal[3]] = (1, 2, 3)
    outline_pixels: Literal[2] = 2
    lighting: Literal["warm_upper_left"] = "warm_upper_left"
    shadows: Literal["hard_lower_right"] = "hard_lower_right"
    motion: Literal["none"] = "none"
    body_font: Literal["system-ui"] = "system-ui"
    body_min_px: Literal[16] = 16


class SceneHotspot(Record):
    key: Literal["monitor", "bookshelf"]
    target: Literal["projects", "notes"]
    x: int = Field(ge=0, le=319, strict=True)
    y: int = Field(ge=0, le=199, strict=True)
    width: int = Field(gt=0, le=320, strict=True)
    height: int = Field(gt=0, le=200, strict=True)

    @model_validator(mode="after")
    def inside_canvas(self):
        if self.x + self.width > 320 or self.y + self.height > 200:
            raise ValueError("hotspot outside scene")
        return self


class SceneSpec(Record):
    contract: Literal["pixel-scene-v1"] = "pixel-scene-v1"
    kind: Literal["workshop"] = "workshop"
    title: str = Field(default="A quiet room.\nAn open mind.", min_length=1, max_length=100)
    description: str = Field(
        default=(
            "A little space for ambitious ideas. Explore the workshop, open a project, "
            "and see how the pieces fit together."
        ),
        min_length=1,
        max_length=240,
    )
    layers: tuple[
        Literal["architecture"], Literal["furniture"], Literal["objects"], Literal["lighting"]
    ] = ("architecture", "furniture", "objects", "lighting")
    hotspots: tuple[SceneHotspot, SceneHotspot] = (
        SceneHotspot(key="monitor", target="projects", x=157, y=83, width=66, height=42),
        SceneHotspot(key="bookshelf", target="notes", x=248, y=43, width=47, height=83),
    )

    @model_validator(mode="after")
    def known_hotspots(self):
        if [(s.key, s.target) for s in self.hotspots] != [
            ("monitor", "projects"),
            ("bookshelf", "notes"),
        ]:
            raise ValueError("hotspot navigation mismatch")
        return self


class ArtDirection(Record):
    contract: Literal["pixel-art-direction-v1"] = "pixel-art-direction-v1"
    status: Literal["proposed"] = "proposed"
    world: Literal["quiet_workshop"] = "quiet_workshop"
    asset_source: Literal["original_code_geometry"] = "original_code_geometry"
    references: tuple[()] = ()
    user_art_priority: Literal[True] = True
    replacement_requires_explicit_authorization: Literal[True] = True
    texture: Literal["sparse_stepped_shapes"] = "sparse_stepped_shapes"
    composition: Literal["night_window_warm_desk_clear_navigation"] = (
        "night_window_warm_desk_clear_navigation"
    )


BASE_FILES = (
    "index.html",
    "assets/styles.css",
    "assets/studio.svg",
    "scene.json",
    "tokens.json",
    "art-direction.json",
    "README.txt",
)
CASE_FILES = (
    "index.html",
    "assets/styles.css",
    "page.json",
    "layout.json",
    "README.txt",
    "manifest.json",
)
SCENE_FILES = (
    *BASE_FILES,
    *(f"examples/{example}/{name}" for example in CASES for name in CASE_FILES),
)
MAX_SCENE_BYTES = 2 * 1024 * 1024


class SceneManifest(Record):
    contract: Literal["pixel-scene-preview-v1"] = "pixel-scene-preview-v1"
    status: Literal["unreviewed_scene_study"] = "unreviewed_scene_study"
    origin: Literal["synthetic_scene_demo"] = "synthetic_scene_demo"
    publication_authorized: Literal[False] = False
    files: tuple[PreviewFile, ...] = Field(min_length=len(SCENE_FILES), max_length=len(SCENE_FILES))


def render_scene(scene, tokens):
    links = "".join(
        f'<li><div><span class="example-kind">{kind}</span><h3>{title}</h3>'
        f'<p>{description}</p></div><a href="examples/{example}/index.html">'
        "Read case study</a></li>"
        for example, kind, title, description in (
            (
                "python_cli",
                "Python / Command line",
                "A small tool, examined closely",
                "Declared dependencies, entry points, and a source-file walkthrough.",
            ),
            (
                "node_service",
                "JavaScript / Service",
                "Behind the service",
                "Manifest declarations and Dockerfile evidence, kept in context.",
            ),
            (
                "injection_notebook",
                "Notebook / Analysis",
                "Inside the notebook",
                "Cell structure and metadata, with open questions left visible.",
            ),
        )
    )
    template = (
        files("portfolio_agent").joinpath("page_assets/workshop.html").read_text(encoding="utf-8")
    )
    values = {
        "CSP": html.escape(SCENE_CSP, quote=True),
        "TITLE": html.escape(scene.title),
        "DESCRIPTION": html.escape(scene.description),
        "LINKS": links,
    }
    return re.sub(
        r"__(CSP|TITLE|DESCRIPTION|LINKS)__", lambda match: values[match[1]], template
    ).encode()


def scene_styles(tokens, scene=None):
    palette = tokens.palette.model_dump()
    variables = (
        ":root{"
        + ";".join(f"--{key.replace('_', '-')}: {value}" for key, value in palette.items())
        + "}\n"
    )
    geometry = "".join(
        f".{spot.key}{{left:{spot.x / 320 * 100:.4f}%;top:{spot.y / 200 * 100:.4f}%;"
        f"width:{spot.width / 320 * 100:.4f}%;height:{spot.height / 200 * 100:.4f}%;}}"
        for spot in (scene or SceneSpec()).hotspots
    )
    return (
        variables.encode()
        + files("portfolio_agent").joinpath("page_assets/scene.css").read_bytes()
        + geometry.encode()
    )


def build_scene_demo(output):
    scene, tokens, direction = SceneSpec(), WorldTokens(), ArtDirection()
    payloads = {
        "index.html": render_scene(scene, tokens),
        "assets/styles.css": scene_styles(tokens),
        "assets/studio.svg": studio_svg(tokens.palette),
        "scene.json": scene.model_dump_json(indent=2).encode(),
        "tokens.json": tokens.model_dump_json(indent=2).encode(),
        "art-direction.json": direction.model_dump_json(indent=2).encode(),
        "README.txt": (
            b"Unpublished Phase 8a scene study; synthetic examples only. No approvals.\n"
            b"Use preview-scene DIRECTORY for a loopback preview. Never replace manual art.\n"
        ),
    }
    with TemporaryDirectory(prefix="portfolio-scene-examples-") as temporary:
        for example in CASES:
            directory = Path(temporary) / example
            build_demo(directory, example)
            for name, value in read_package(directory)[1].items():
                payloads[f"examples/{example}/{name}"] = value
    manifest = SceneManifest(
        files=tuple(
            PreviewFile(path=path, size=len(value), sha256=hashlib.sha256(value).hexdigest())
            for path, value in payloads.items()
        )
    )
    payloads["manifest.json"] = manifest.model_dump_json(indent=2).encode()
    if sum(map(len, payloads.values())) > MAX_SCENE_BYTES:
        raise PageError("scene_package_too_large")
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
    for name, value in payloads.items():
        target = output / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(value)
    return {
        "output": str(output),
        "status": manifest.status,
        "publication_authorized": False,
        "files": len(payloads),
    }


def read_scene(directory):
    directory = directory.absolute()
    _safe_directory(directory)
    try:
        raw = _bounded_file(directory / "manifest.json", 65536)
        manifest = SceneManifest.model_validate(json.loads(raw, object_pairs_hook=json_object))
        paths = [item.path for item in manifest.files]
        if len(paths) != len(set(paths)) or set(paths) != set(SCENE_FILES):
            raise PageError("scene_invalid_manifest")
        payloads, total = {"manifest.json": raw}, len(raw)
        for item in manifest.files:
            path = directory / item.path
            _safe_directory(path.parent)
            value = _bounded_file(path, MAX_SCENE_BYTES)
            total += len(value)
            if (
                total > MAX_SCENE_BYTES
                or len(value) != item.size
                or hashlib.sha256(value).hexdigest() != item.sha256
            ):
                raise PageError("scene_integrity_mismatch")
            payloads[item.path] = value
        SceneSpec.model_validate_json(payloads["scene.json"])
        WorldTokens.model_validate_json(payloads["tokens.json"])
        ArtDirection.model_validate_json(payloads["art-direction.json"])
        for example in CASES:
            for name, value in read_package(directory / "examples" / example)[1].items():
                if payloads[f"examples/{example}/{name}"] != value:
                    raise PageError("scene_integrity_mismatch")
        return manifest, payloads
    except (OSError, ValueError, RecursionError):
        raise PageError("scene_invalid_package") from None


def scene_server(directory, port=8768):
    return snapshot_server(read_scene(directory)[1], port, csp=SCENE_CSP)


def serve_scene(directory, port=8768):
    with scene_server(directory, port) as server:
        print(
            json.dumps(
                {"url": f"http://127.0.0.1:{server.server_port}/", "publication_authorized": False}
            ),
            flush=True,
        )
        server.serve_forever(poll_interval=0.2)
