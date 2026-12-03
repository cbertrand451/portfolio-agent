"""Project-bound art-direction previews built from completed reviewed content."""

import hashlib
import html
import json
import re
import textwrap
from importlib.resources import files
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import Field, model_validator

from .artwork import inspect_image
from .evidence import Record, json_object
from .pages import (
    CaseStudyPage,
    PageError,
    PreviewFile,
    _bounded_file,
    _claims,
    _safe_directory,
    _source_link,
    build_case_study,
    build_demo,
    read_package,
)
from .pixel_letters import pixel_title_svg
from .pixel_world import PixelWorld, enhance_html, world_csp, world_payloads, world_styles
from .preview_server import snapshot_server
from .project_art import project_svg
from .project_direction import (
    ProjectBindings,
    ProjectDirection,
    project_hotspots,
    propose_direction,
)
from .scenes import (
    MAX_SCENE_BYTES,
    SCENE_CSP,
    ActiveArtwork,
    WorldTokens,
    resolve_artwork,
    scene_styles,
)

READER_FILES = (
    "index.html",
    "assets/styles.css",
    "page.json",
    "layout.json",
    "README.txt",
    "manifest.json",
)
PROJECT_FILES = (
    "index.html",
    "assets/styles.css",
    "assets/scene.svg",
    "assets/title.svg",
    "project.json",
    "direction.json",
    "tokens.json",
    "artwork.json",
    "README.txt",
    *(f"reader/{name}" for name in READER_FILES),
)
COMPOSITIONS = {
    "terminal_station": "The terminal station",
    "notebook_desk": "The notebook desk",
    "container_shelf": "The configuration shelf",
    "source_studio": "The source studio",
}


class ProjectScene(Record):
    contract: Literal["pixel-project-scene-v1", "pixel-project-scene-v2"] = "pixel-project-scene-v1"
    source: CaseStudyPage
    direction: ProjectDirection
    artwork: ActiveArtwork
    bindings: ProjectBindings | None = None
    world: PixelWorld | None = None

    @model_validator(mode="after")
    def coherent(self):
        if (self.contract == "pixel-project-scene-v2") != (self.world is not None):
            raise ValueError("world requires version 2")
        if (
            self.direction != propose_direction(self.source)
            or self.artwork.project != self.source.draft.source.repository
        ):
            raise ValueError("project direction/source mismatch")
        project_hotspots(self.source, self.direction, self.artwork, self.bindings)
        return self


class ProjectSceneManifest(Record):
    contract: Literal["pixel-project-preview-v1", "pixel-project-preview-v2"] = (
        "pixel-project-preview-v1"
    )
    status: Literal["unreviewed_project_scene"] = "unreviewed_project_scene"
    origin: Literal["approved_generation", "synthetic_demo"]
    publication_authorized: Literal[False] = False
    files: tuple[PreviewFile, ...] = Field(
        min_length=len(PROJECT_FILES), max_length=len(PROJECT_FILES) + 24
    )


def load_project_bindings(path):
    _safe_directory(path.absolute().parent)
    try:
        return ProjectBindings.model_validate(
            json.loads(_bounded_file(path, 16384), object_pairs_hook=json_object)
        )
    except (OSError, ValueError, RecursionError):
        raise PageError("project_invalid_bindings") from None


def _hotspot_target(spot):
    if spot.target == "reader":
        return "reader/index.html", "Read the full case study"
    if spot.target == "questions":
        return "#questions", "Review open questions"
    return "#fact-" + spot.fact_ids[0], "Inspect supporting facts"


def render_project(model):
    page, direction, artwork = model.source, model.direction, model.artwork
    spots = project_hotspots(page, direction, artwork, model.bindings)
    selected_ids = set(direction.fact_ids) | {key for spot in spots for key in spot.fact_ids}
    selected = [claim for claim in _claims(page.draft) if claim.fact_id in selected_ids]
    facts = []
    for claim in selected:
        refs = "".join(
            _source_link(page, f"{ref.path} · {ref.locator}", ref.path, ref.locator)
            for ref in claim.evidence
        )
        if not refs:
            refs = html.escape(claim.report_locator) + " · bounded inventory"
        facts.append(
            f'<li id="fact-{claim.fact_id}"><p>{html.escape(claim.text)}</p>'
            "<details><summary>Source references</summary>"
            f'<div class="source-links">{refs}</div></details></li>'
        )
    hotspot_html = []
    for spot in spots:
        target, label = _hotspot_target(spot)
        hotspot_html.append(
            f'<a class="scene-hotspot project-hotspot hotspot-{spot.key}" href="{target}" '
            f'aria-label="{label}"><span>{label}</span></a>'
        )
    title = (
        artwork.hero_title.alt_text
        if artwork.hero_title
        else page.draft.source.repository.split("/", 1)[1]
    )
    values = {
        "CSP": html.escape(world_csp() if model.world else SCENE_CSP, quote=True),
        "REPOSITORY": html.escape(page.draft.source.repository),
        "TITLE": html.escape(title),
        "COMPOSITION": direction.composition,
        "SCENE_LABEL": COMPOSITIONS[direction.composition],
        "SOURCE_LABEL": "Reviewed source content"
        if page.origin == "approved_generation"
        else "Synthetic example · No content approval",
        "TITLE_SRC": "assets/" + artwork.hero_title.filename
        if artwork.hero_title
        else "assets/title.svg",
        "SCENE_SRC": "assets/" + artwork.hero_scene.filename
        if artwork.hero_scene
        else "assets/scene.svg",
        "SCENE_ALT": html.escape(
            artwork.hero_scene.alt_text
            if artwork.hero_scene
            else COMPOSITIONS[direction.composition] + "; proposed visual metaphor",
            quote=True,
        ),
        "HOTSPOTS": "".join(hotspot_html),
        "FACTS": "".join(facts) or "<li>No selected factual claims are available.</li>",
        "RATIONALE": html.escape(direction.rationale),
        "QUESTIONS": "".join(
            f"<li>{html.escape(question)}</li>" for question in page.draft.clarification_questions
        ),
    }
    template = (
        files("portfolio_agent").joinpath("page_assets/project.html").read_text(encoding="utf-8")
    )
    document = re.sub(r"__([A-Z_]+)__", lambda match: values[match[1]], template).encode()
    return enhance_html(document, model.world) if model.world else document


def project_styles(model, tokens):
    geometry = "".join(
        f".hotspot-{s.key}{{left:{s.x / 320 * 100:.4f}%;top:{s.y / 200 * 100:.4f}%;"
        f"width:{s.width / 320 * 100:.4f}%;height:{s.height / 200 * 100:.4f}%;}}"
        for s in project_hotspots(model.source, model.direction, model.artwork, model.bindings)
    )
    return (
        scene_styles(tokens)
        + files("portfolio_agent").joinpath("page_assets/project.css").read_bytes()
        + geometry.encode()
        + (world_styles(model.world) if model.world else b"")
    )


def _build_project(
    reader_payloads,
    output,
    *,
    library=None,
    title_asset=None,
    scene_asset=None,
    references=(),
    bindings=None,
    world=None,
):
    page = CaseStudyPage.model_validate_json(reader_payloads["page.json"])
    direction, tokens = propose_direction(page), WorldTokens()
    if world:
        references = tuple(
            dict.fromkeys(
                (*references, *(layer.asset_id for layer in world.layers if layer.asset_id))
            )
        )
    artwork, images = resolve_artwork(
        library,
        project=page.draft.source.repository,
        title_asset=title_asset,
        scene_asset=scene_asset,
        references=references,
    )
    model = ProjectScene(
        contract="pixel-project-scene-v2" if world else "pixel-project-scene-v1",
        source=page,
        direction=direction,
        artwork=artwork,
        bindings=bindings,
        world=world,
    )
    title = (
        artwork.hero_title.alt_text
        if artwork.hero_title
        else page.draft.source.repository.split("/", 1)[1]
    )
    wrapped_title = "\n".join(
        textwrap.wrap(title, width=16, break_long_words=True, break_on_hyphens=True)
    )
    payloads = {
        "index.html": render_project(model),
        "assets/styles.css": project_styles(model, tokens),
        "assets/scene.svg": project_svg(direction.composition, tokens.palette),
        "assets/title.svg": pixel_title_svg(wrapped_title, tokens.palette),
        "project.json": model.model_dump_json(indent=2).encode(),
        "direction.json": direction.model_dump_json(indent=2).encode(),
        "tokens.json": tokens.model_dump_json(indent=2).encode(),
        "artwork.json": artwork.model_dump_json(indent=2).encode(),
        "README.txt": (
            b"Unpublished project scene. Visual metaphors/bindings remain proposed.\n"
            b"Content approval does not approve artwork, design or publication.\n"
        ),
        **images,
        **{f"reader/{name}": value for name, value in reader_payloads.items()},
    }
    if world:
        payloads.update(world_payloads(world, artwork, images))
    manifest = ProjectSceneManifest(
        contract="pixel-project-preview-v2" if world else "pixel-project-preview-v1",
        origin=page.origin,
        files=tuple(
            PreviewFile(path=name, size=len(data), sha256=hashlib.sha256(data).hexdigest())
            for name, data in payloads.items()
        ),
    )
    payloads["manifest.json"] = manifest.model_dump_json(indent=2).encode()
    if any(len(value) > 1024 * 1024 for value in payloads.values()):
        raise PageError("project_scene_file_too_large")
    if sum(map(len, payloads.values())) > MAX_SCENE_BYTES:
        raise PageError("project_scene_too_large")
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
        "origin": page.origin,
        "composition": direction.composition,
        "publication_authorized": False,
    }


def build_project_demo(output, example="python_cli", **options):
    with TemporaryDirectory(prefix="portfolio-project-demo-") as temporary:
        reader = Path(temporary) / "reader"
        build_demo(reader, example)
        return _build_project(read_package(reader)[1], output, **options)


def build_project_scene(task_id, config, database, artifacts, output, **options):
    with TemporaryDirectory(prefix="portfolio-project-source-") as temporary:
        reader = Path(temporary) / "reader"
        build_case_study(task_id, config, database, artifacts, reader)
        return _build_project(read_package(reader)[1], output, **options)


def read_project_scene(directory):
    directory = directory.absolute()
    _safe_directory(directory)
    try:
        raw = _bounded_file(directory / "manifest.json", 65536)
        manifest = ProjectSceneManifest.model_validate(
            json.loads(raw, object_pairs_hook=json_object)
        )
        project_raw = _bounded_file(directory / "project.json", 1024 * 1024)
        model = ProjectScene.model_validate(json.loads(project_raw, object_pairs_hook=json_object))
        expected = set(PROJECT_FILES) | {
            "assets/" + record.filename for record in model.artwork.records()
        }
        if model.world:
            expected |= {"world.json", "assets/pixel-world.js"} | {
                f"assets/world-{layer.key}.png" for layer in model.world.layers
            }
        if (manifest.contract == "pixel-project-preview-v2") != (model.world is not None):
            raise PageError("project_world_contract_mismatch")
        paths = [item.path for item in manifest.files]
        if len(paths) != len(set(paths)) or set(paths) != expected:
            raise PageError("project_invalid_manifest")
        payloads, total = {"manifest.json": raw}, len(raw)
        for item in manifest.files:
            path = directory / item.path
            _safe_directory(path.parent)
            value = _bounded_file(path, 1024 * 1024)
            total += len(value)
            if (
                len(value) != item.size
                or hashlib.sha256(value).hexdigest() != item.sha256
                or total > MAX_SCENE_BYTES
            ):
                raise PageError("project_integrity_mismatch")
            payloads[item.path] = value
        if manifest.origin != model.source.origin or payloads["project.json"] != project_raw:
            raise PageError("project_source_changed")
        if (
            ProjectDirection.model_validate_json(payloads["direction.json"]) != model.direction
            or ActiveArtwork.model_validate_json(payloads["artwork.json"]) != model.artwork
        ):
            raise PageError("project_direction_or_artwork_mismatch")
        WorldTokens.model_validate_json(payloads["tokens.json"])
        reader_payloads = read_package(directory / "reader")[1]
        if CaseStudyPage.model_validate_json(reader_payloads["page.json"]) != model.source:
            raise PageError("project_reader_source_mismatch")
        if any(payloads["reader/" + name] != value for name, value in reader_payloads.items()):
            raise PageError("project_integrity_mismatch")
        for record in model.artwork.records():
            data = payloads["assets/" + record.filename]
            if (
                hashlib.sha256(data).hexdigest() != record.sha256
                or len(data) != record.size
                or inspect_image(data) != (record.format, record.width, record.height)
            ):
                raise PageError("project_artwork_integrity_mismatch")
        if model.world:
            expected_world = world_payloads(model.world, model.artwork, payloads)
            if any(payloads[name] != value for name, value in expected_world.items()):
                raise PageError("project_world_canonical_mismatch")
        return manifest, payloads
    except (OSError, ValueError, RecursionError):
        raise PageError("project_invalid_package") from None


def project_bindings_template(directory):
    _, payloads = read_project_scene(directory)
    model = ProjectScene.model_validate_json(payloads["project.json"])
    if model.artwork.hero_scene is None:
        raise PageError("project_custom_scene_required_for_bindings")
    return {
        "contract": "pixel-project-bindings-v1",
        "status": "proposed",
        "scene_asset_id": model.artwork.hero_scene.id,
        "draft_content_sha256": model.direction.draft_content_sha256,
        "hotspots": [],
    }


def project_scene_server(directory, port=8769):
    _, payloads = read_project_scene(directory)
    scene = ProjectScene.model_validate_json(payloads["project.json"])
    return snapshot_server(payloads, port, csp=world_csp() if scene.world else SCENE_CSP)


def serve_project_scene(directory, port=8769):
    with project_scene_server(directory, port) as server:
        print(
            json.dumps(
                {"url": f"http://127.0.0.1:{server.server_port}/", "publication_authorized": False}
            ),
            flush=True,
        )
        server.serve_forever(poll_interval=0.2)
