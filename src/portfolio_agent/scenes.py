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

from .artwork import ArtworkLibrary, ArtworkRecord, inspect_image
from .benchmarks import CASES
from .config import RepositoryName
from .content_models import Digest
from .evidence import Record, json_object
from .pages import PageError, PreviewFile, _bounded_file, _safe_directory, build_demo, read_package
from .pixel_letters import pixel_title_svg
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


class LegacyWorldTokens(Record):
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


class WorldTokens(LegacyWorldTokens):
    contract: Literal["pixel-world-tokens-v2"] = "pixel-world-tokens-v2"
    major_titles: Literal["pixel_art_lettering"] = "pixel_art_lettering"
    secondary_text: Literal["normal_readable_fonts"] = "normal_readable_fonts"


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


class LegacyArtDirection(Record):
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


class ArtDirection(LegacyArtDirection):
    contract: Literal["pixel-art-direction-v2"] = "pixel-art-direction-v2"
    asset_source: Literal["original_code_geometry", "library_assets_with_original_fallbacks"] = (
        "original_code_geometry"
    )
    references: tuple[Digest, ...] = Field(default=(), max_length=8)
    major_titles: Literal["pixel_art_lettering"] = "pixel_art_lettering"
    secondary_text: Literal["normal_readable_fonts"] = "normal_readable_fonts"


class ActiveArtwork(Record):
    contract: Literal["pixel-scene-artwork-v1"] = "pixel-scene-artwork-v1"
    project: RepositoryName = "demo/workshop"
    hero_title: ArtworkRecord | None = None
    hero_scene: ArtworkRecord | None = None
    references: tuple[ArtworkRecord, ...] = Field(default=(), max_length=8)

    @model_validator(mode="after")
    def scoped(self):
        for role in ("hero_title", "hero_scene"):
            record = getattr(self, role)
            if record is not None and (record.role != role or record.project != self.project):
                raise ValueError("artwork scope mismatch")
        if len({r.id for r in self.references}) != len(self.references) or any(
            r.project != self.project for r in self.references
        ):
            raise ValueError("reference scope mismatch")
        if self.hero_scene and (self.hero_scene.width, self.hero_scene.height) not in {
            (320, 200),
            (640, 400),
            (960, 600),
        }:
            raise ValueError("scene art must use a supported 8:5 pixel canvas")
        known = {record.id for record in self.records()}
        if any(not set(record.references) <= known for record in self.records()):
            raise ValueError("bundled reference missing")
        return self

    def records(self):
        return tuple(
            r for r in (self.hero_title, self.hero_scene, *self.references) if r is not None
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
LEGACY_SCENE_FILES = (
    *BASE_FILES,
    *(f"examples/{example}/{name}" for example in CASES for name in CASE_FILES),
)
SCENE_FILES = (*LEGACY_SCENE_FILES, "assets/title.svg", "artwork.json")
MAX_SCENE_BYTES = 8 * 1024 * 1024


class LegacySceneManifest(Record):
    contract: Literal["pixel-scene-preview-v1"] = "pixel-scene-preview-v1"
    status: Literal["unreviewed_scene_study"] = "unreviewed_scene_study"
    origin: Literal["synthetic_scene_demo"] = "synthetic_scene_demo"
    publication_authorized: Literal[False] = False
    files: tuple[PreviewFile, ...] = Field(
        min_length=len(LEGACY_SCENE_FILES), max_length=len(LEGACY_SCENE_FILES)
    )


class SceneManifest(LegacySceneManifest):
    contract: Literal["pixel-scene-preview-v2"] = "pixel-scene-preview-v2"
    files: tuple[PreviewFile, ...] = Field(
        min_length=len(SCENE_FILES), max_length=len(SCENE_FILES) + 10
    )


def render_scene(scene, tokens, artwork=None):
    artwork = artwork or ActiveArtwork()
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
        "TITLE_SRC": "assets/" + artwork.hero_title.filename
        if artwork.hero_title
        else "assets/title.svg",
        "SCENE_SRC": "assets/" + artwork.hero_scene.filename
        if artwork.hero_scene
        else "assets/studio.svg",
        "SCENE_ALT": html.escape(
            artwork.hero_scene.alt_text
            if artwork.hero_scene
            else (
                "A pixel-art studio: moonlit window, plant, warm desk lamp, computer and bookshelf."
            ),
            quote=True,
        ),
    }
    if artwork.hero_scene:
        # An arbitrary image has no verified object coordinates or lamp layer.
        template = re.sub(
            r"<!--DEFAULT_SCENE_CONTROLS-->.*?<!--END_DEFAULT_SCENE_CONTROLS-->",
            "",
            template,
            flags=re.S,
        )
        template = re.sub(
            r"<!--DEFAULT_SCENE_HOTSPOTS-->.*?<!--END_DEFAULT_SCENE_HOTSPOTS-->",
            "",
            template,
            flags=re.S,
        )
        template = template.replace(
            "The computer opens the work. The bookshelf holds the notes.",
            "Use the links below to explore the work and field notes.",
        )
    return re.sub(r"__([A-Z_]+)__", lambda match: values[match[1]], template).encode()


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


def resolve_artwork(
    library=None,
    *,
    project="demo/workshop",
    title_asset=None,
    scene_asset=None,
    references=(),
):
    selected = {}
    if library is not None:
        library = ArtworkLibrary(library)
        selected = {
            role: library.select(project, role, key)
            for role, key in (("hero_title", title_asset), ("hero_scene", scene_asset))
        }
        refs = list(library.get(key) for key in references)
        known = {record.id for record, _ in (*[item for item in selected.values() if item], *refs)}
        pending = [record for record, _ in (*[item for item in selected.values() if item], *refs)]
        while pending:
            for ref in pending.pop().references:
                if ref not in known:
                    if len(refs) >= 8:
                        raise PageError("scene_reference_budget_exceeded")
                    item = library.get(ref)
                    refs.append(item)
                    known.add(ref)
                    pending.append(item[0])
        refs = tuple(refs)
    else:
        if title_asset or scene_asset or references:
            raise PageError("scene_artwork_library_required")
        refs = ()
    artwork = ActiveArtwork(
        project=project,
        hero_title=selected.get("hero_title", (None,))[0] if selected.get("hero_title") else None,
        hero_scene=selected.get("hero_scene", (None,))[0] if selected.get("hero_scene") else None,
        references=tuple(record for record, _ in refs),
    )
    payloads = {}
    for item in (*selected.values(), *refs):
        if item is not None:
            record, data = item
            payloads["assets/" + record.filename] = data
    return artwork, payloads


def build_scene_demo(
    output,
    library=None,
    *,
    project="demo/workshop",
    title_asset=None,
    scene_asset=None,
    references=(),
):
    scene, tokens, direction = SceneSpec(), WorldTokens(), ArtDirection()
    artwork, asset_payloads = resolve_artwork(
        library,
        project=project,
        title_asset=title_asset,
        scene_asset=scene_asset,
        references=references,
    )
    if artwork.hero_title:
        scene = SceneSpec(**{**scene.model_dump(), "title": artwork.hero_title.alt_text})
    if artwork.records():
        direction = ArtDirection(
            asset_source="library_assets_with_original_fallbacks",
            references=tuple(r.id for r in artwork.references),
        )
    payloads = {
        "index.html": render_scene(scene, tokens, artwork),
        "assets/styles.css": scene_styles(tokens),
        "assets/studio.svg": studio_svg(tokens.palette),
        "assets/title.svg": pixel_title_svg(scene.title, tokens.palette),
        "artwork.json": artwork.model_dump_json(indent=2).encode(),
        "scene.json": scene.model_dump_json(indent=2).encode(),
        "tokens.json": tokens.model_dump_json(indent=2).encode(),
        "art-direction.json": direction.model_dump_json(indent=2).encode(),
        "README.txt": (
            b"Unpublished Phase 8a scene study; synthetic examples only. No approvals.\n"
            b"Use preview-scene DIRECTORY for a loopback preview. Never replace manual art.\n"
        ),
    }
    payloads.update(asset_payloads)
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
        value = json.loads(raw, object_pairs_hook=json_object)
        model = (
            LegacySceneManifest
            if isinstance(value, dict) and value.get("contract") == "pixel-scene-preview-v1"
            else SceneManifest
        )
        manifest = model.model_validate(value)
        artwork = ActiveArtwork()
        if manifest.contract == "pixel-scene-preview-v2":
            artwork = ActiveArtwork.model_validate_json(
                _bounded_file(directory / "artwork.json", 131072)
            )
        paths = [item.path for item in manifest.files]
        expected = set(
            LEGACY_SCENE_FILES if manifest.contract == "pixel-scene-preview-v1" else SCENE_FILES
        )
        expected.update("assets/" + record.filename for record in artwork.records())
        if len(paths) != len(set(paths)) or set(paths) != expected:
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
        if manifest.contract == "pixel-scene-preview-v1":
            LegacyWorldTokens.model_validate_json(payloads["tokens.json"])
            LegacyArtDirection.model_validate_json(payloads["art-direction.json"])
        else:
            WorldTokens.model_validate_json(payloads["tokens.json"])
            ArtDirection.model_validate_json(payloads["art-direction.json"])
            for record in artwork.records():
                data = payloads["assets/" + record.filename]
                if (
                    hashlib.sha256(data).hexdigest() != record.sha256
                    or len(data) != record.size
                    or inspect_image(data) != (record.format, record.width, record.height)
                ):
                    raise PageError("scene_artwork_integrity_mismatch")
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
