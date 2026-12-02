"""Collectible card composition and preserved artwork, independent of case-study packages."""

import hashlib
import html
import json
import re
import textwrap
from importlib.resources import files
from typing import Literal

from pydantic import Field, model_validator

from .artwork import ArtworkLibrary, ArtworkRecord, inspect_image
from .cards import CardLayout, CardManifest, GalleryCard
from .config import RepositoryName
from .evidence import Record, json_object
from .pages import PageError, PreviewFile, _bounded_file, _safe_directory
from .pixel_letters import pixel_title_svg
from .scenes import WorldPalette

MAX_CARD_BYTES = 8 * 1024 * 1024
BASE_FILES = {
    "index.html",
    "assets/styles.css",
    "assets/title.svg",
    "card.json",
    "layout.json",
    "artwork.json",
    "README.txt",
}


class CollectibleLayout(CardLayout):
    contract: Literal["gallery-card-layout-v2"] = "gallery-card-layout-v2"
    composition: Literal["collectible"] = "collectible"
    description_placement: Literal["bottom", "below"] = "bottom"
    technology_limit: int = Field(default=4, ge=0, le=6, strict=True)


class CardArtwork(Record):
    contract: Literal["gallery-card-artwork-v1"] = "gallery-card-artwork-v1"
    project: RepositoryName
    hero_title: ArtworkRecord | None = None
    hero_scene: ArtworkRecord | None = None
    references: tuple[ArtworkRecord, ...] = Field(default=(), max_length=8)

    def records(self):
        return tuple(
            r for r in (self.hero_title, self.hero_scene, *self.references) if r is not None
        )

    @model_validator(mode="after")
    def scoped(self):
        if any(record.project != self.project for record in self.records()):
            raise ValueError("card artwork project mismatch")
        for role in ("hero_title", "hero_scene"):
            if getattr(self, role) is not None and getattr(self, role).role != role:
                raise ValueError("card artwork role mismatch")
        known = {record.id for record in self.records()}
        if len({r.id for r in self.references}) != len(self.references) or any(
            not set(record.references) <= known for record in self.records()
        ):
            raise ValueError("card reference closure required")
        return self


class CollectibleManifest(CardManifest):
    schema_version: Literal[2] = 2
    contract: Literal["gallery-card-preview-v2"] = "gallery-card-preview-v2"
    renderer_contract: Literal["gallery-card-html-v2"] = "gallery-card-html-v2"
    files: tuple[PreviewFile, ...] = Field(
        min_length=len(BASE_FILES), max_length=len(BASE_FILES) + 10
    )


def resolve_card_artwork(project, library=None, title_asset=None, scene_asset=None, references=()):
    if library is None:
        if title_asset or scene_asset or references:
            raise PageError("card_artwork_library_required")
        return CardArtwork(project=project), {}
    library = ArtworkLibrary(library)
    # Explicit selection prevents an unrelated scene-library default becoming a card background.
    title = library.select(project, "hero_title", title_asset) if title_asset else None
    scene = library.select(project, "hero_scene", scene_asset) if scene_asset else None
    refs = [library.get(key) for key in references]
    selected = [item for item in (title, scene) if item]
    known = {r.id for r, _ in [*selected, *refs]}
    pending = [r for r, _ in [*selected, *refs]]
    while pending:
        for reference in pending.pop().references:
            if reference not in known:
                if len(refs) >= 8:
                    raise PageError("card_reference_budget_exceeded")
                item = library.get(reference)
                refs.append(item)
                known.add(reference)
                pending.append(item[0])
    artwork = CardArtwork(
        project=project,
        hero_title=title[0] if title else None,
        hero_scene=scene[0] if scene else None,
        references=tuple(record for record, _ in refs),
    )
    return artwork, {"assets/" + r.filename: data for r, data in [*selected, *refs]}


def technology_indicators(card, limit):
    """Project only claims already selected into the reviewed draft; invent no stack facts."""
    claims = [*card.draft.summary, *(c for s in card.draft.sections for c in s.claims)]
    indicators, seen = [], set()
    for claim in claims:
        label = None
        if re.fullmatch(r"language_hints\.[A-Za-z0-9+#_.-]{1,60}", claim.report_locator):
            label = claim.report_locator.removeprefix("language_hints.") + " · file hints"
        elif re.fullmatch(r"dependencies\[[0-9]+\]", claim.report_locator):
            match = re.fullmatch(
                r"A [A-Za-z0-9_-]+ manifest declares '([^']+)' in scope '[^']+'\.", claim.text
            )
            if match:
                label = match[1] + " · declared"
        if label and label not in seen:
            indicators.append((label, claim))
            seen.add(label)
    return indicators[:limit]


def render_collectible(card, layout, artwork):
    esc = html.escape
    repository = card.draft.source.repository
    title_path = (
        "assets/" + artwork.hero_title.filename if artwork.hero_title else "assets/title.svg"
    )
    background = (
        f'<img class="card-background" src="assets/{artwork.hero_scene.filename}" '
        f'alt="{esc(artwork.hero_scene.alt_text)}">'
        if artwork.hero_scene
        else '<div class="card-background original-pattern" aria-hidden="true"></div>'
    )
    summary = "".join(f"<li>{esc(c.text)}</li>" for c in card.draft.summary)
    indicators = technology_indicators(card, layout.technology_limit)
    badges = "".join(
        f'<li data-fact-id="{claim.fact_id}">{esc(label)}</li>' for label, claim in indicators
    )
    description = (
        f'<div class="description"><ul class="summary">{summary}</ul>'
        f'<ul class="technologies" aria-label="Source indicators">{badges}</ul></div>'
    )
    evidence_claims = {
        c.fact_id: c for c in [*card.draft.summary, *(claim for _, claim in indicators)]
    }
    evidence = "".join(
        f"<li>{esc(c.text)} <small>{esc(c.report_locator)}"
        + "".join(f" · {esc(ref.path)} ({esc(ref.locator)})" for ref in c.evidence)
        + "</small></li>"
        for c in evidence_claims.values()
    )
    qualifications = "".join(f"<li>{esc(q)}</li>" for q in card.draft.clarification_questions)
    limits = "".join(f"<li>{esc(q)}</li>" for q in card.draft.limitations)
    assets = "".join(
        f"<li>{esc(r.role)} · {esc(r.creator)} · {esc(r.license)} · "
        f"{esc(r.license_note)} · {r.id}</li>"
        for r in artwork.records()
    )
    route = (
        f"<p>Proposed case-study destination: <code>{esc(layout.case_study_path)}</code></p>"
        if layout.case_study_path
        else ""
    )
    source = (
        ""
        if card.origin == "synthetic_demo"
        else (
            f'<a href="https://github.com/{esc(repository)}/tree/{card.draft.source.commit_sha}">'
            "View inspected source</a>"
        )
    )
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{esc(repository)} · Card preview</title>"
        '<link rel="stylesheet" href="assets/styles.css">'
        '</head><body><a class="skip" href="#main">Skip to card</a><main id="main" tabindex="-1">'
        '<p class="notice">Unpublished · '
        + (
            "Synthetic demo · No approvals"
            if card.origin == "synthetic_demo"
            else "Reviewed content · Design awaiting review"
        )
        + '</p><article class="card-unit" data-composition="collectible" '
        f'data-description="{layout.description_placement}"><div class="card">'
        f'<div class="art">{background}<h1 class="hero-title"><span class="sr-only">'
        f"{esc(repository.split('/', 1)[1])}</span>"
        f'<img src="{title_path}" alt=""></h1></div>'
        + (description if layout.description_placement == "bottom" else "")
        + "</div>"
        + (description if layout.description_placement == "below" else "")
        + f'<p class="repository">{esc(repository)}</p></article>{source}{route}'
        "<details><summary>Evidence and content qualifications</summary>"
        f"<h2>Selected evidence</h2><ul>{evidence}</ul>"
        f"<h2>Open questions</h2><ul>{qualifications}</ul>"
        f"<h2>Limitations</h2><ul>{limits}</ul>"
        f"<h2>Artwork attribution</h2><ul>{assets}</ul></details>"
        '<p class="notice">Provisional design. Content review does not approve '
        "artwork, design or publication.</p>"
        "</main></body></html>"
    ).encode()


def collectible_payloads(card, layout, artwork, images):
    title = "\n".join(textwrap.wrap(card.draft.source.repository.split("/", 1)[1], width=14))
    return {
        "index.html": render_collectible(card, layout, artwork),
        "assets/styles.css": files("portfolio_agent")
        .joinpath("page_assets/card-v2.css")
        .read_bytes(),
        "assets/title.svg": pixel_title_svg(title, WorldPalette()),
        "card.json": card.model_dump_json(indent=2).encode(),
        "layout.json": layout.model_dump_json(indent=2).encode(),
        "artwork.json": artwork.model_dump_json(indent=2).encode(),
        "README.txt": (
            b"Unpublished collectible card preview. No publication authority.\n"
            b"Rebuild revisions into new directories; preserve manual edits and original artwork.\n"
            b"The main website will establish final styling. Card design review is independent.\n"
        ),
        **images,
    }


def write_collectible(card, layout, output, **options):
    artwork, images = resolve_card_artwork(card.draft.source.repository, **options)
    payloads = collectible_payloads(card, layout, artwork, images)
    if len(payloads["artwork.json"]) > 65536:
        raise PageError("card_artwork_metadata_too_large")
    manifest = CollectibleManifest(
        origin=card.origin,
        generation_task_id=card.generation_task_id,
        approved_draft_sha256=card.approved_draft_sha256,
        files=tuple(
            PreviewFile(path=p, size=len(b), sha256=hashlib.sha256(b).hexdigest())
            for p, b in payloads.items()
        ),
    )
    payloads["manifest.json"] = manifest.model_dump_json(indent=2).encode()
    if sum(map(len, payloads.values())) > MAX_CARD_BYTES:
        raise PageError("card_package_too_large")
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
    try:
        for name, data in payloads.items():
            target = output / name
            target.parent.mkdir(exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
    except OSError:
        raise PageError("preview_write_failed") from None
    return {
        "output": str(output),
        "status": manifest.status,
        "origin": card.origin,
        "generation_task_id": card.generation_task_id,
        "approved_draft_sha256": card.approved_draft_sha256,
        "publication_authorized": False,
    }


def read_collectible(directory):
    directory = directory.absolute()
    _safe_directory(directory)
    try:
        raw = _bounded_file(directory / "manifest.json", 65536)
        value = json.loads(raw, object_pairs_hook=json_object)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise PageError("card_invalid_manifest")
        manifest = CollectibleManifest.model_validate(value)
        artwork_raw = _bounded_file(directory / "artwork.json", 65536)
        artwork = CardArtwork.model_validate(json.loads(artwork_raw, object_pairs_hook=json_object))
        expected = BASE_FILES | {"assets/" + r.filename for r in artwork.records()}
        paths = [f.path for f in manifest.files]
        if len(set(paths)) != len(paths) or set(paths) != expected:
            raise PageError("card_invalid_manifest")
        _safe_directory(directory / "assets")
        payloads, total = {"manifest.json": raw}, len(raw)
        for item in manifest.files:
            data = _bounded_file(directory / item.path, 1024 * 1024)
            total += len(data)
            if total > MAX_CARD_BYTES:
                raise PageError("card_package_too_large")
            if len(data) != item.size or hashlib.sha256(data).hexdigest() != item.sha256:
                raise PageError("card_integrity_mismatch")
            payloads[item.path] = data
        if payloads["artwork.json"] != artwork_raw:
            raise PageError("card_integrity_mismatch")
        card = GalleryCard.model_validate(
            json.loads(payloads["card.json"], object_pairs_hook=json_object)
        )
        layout = CollectibleLayout.model_validate(
            json.loads(payloads["layout.json"], object_pairs_hook=json_object)
        )
        if (card.origin, card.generation_task_id, card.approved_draft_sha256) != (
            manifest.origin,
            manifest.generation_task_id,
            manifest.approved_draft_sha256,
        ) or artwork.project != card.draft.source.repository:
            raise PageError("card_provenance_mismatch")
        images = {}
        for record in artwork.records():
            data = payloads["assets/" + record.filename]
            if (
                len(data) != record.size
                or hashlib.sha256(data).hexdigest() != record.sha256
                or inspect_image(data) != (record.format, record.width, record.height)
            ):
                raise PageError("card_artwork_integrity_mismatch")
            images["assets/" + record.filename] = data
        canonical = collectible_payloads(card, layout, artwork, images)
        if any(
            payloads[p].replace(b"\r\n", b"\n") != data.replace(b"\r\n", b"\n")
            for p, data in canonical.items()
        ):
            raise PageError("card_renderer_mismatch")
        return manifest, payloads
    except (OSError, ValueError, RecursionError):
        raise PageError("card_invalid_package") from None
