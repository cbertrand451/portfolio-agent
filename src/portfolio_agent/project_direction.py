"""Deterministic visual proposals from selected content facts, never inferred outcomes."""

from typing import Literal

from pydantic import Field, model_validator

from .content_models import Digest
from .evidence import Record
from .page_context import draft_content_digest
from .pages import PageError, _claims

Composition = Literal["terminal_station", "notebook_desk", "container_shelf", "source_studio"]


class ProjectDirection(Record):
    contract: Literal["pixel-project-direction-v1"] = "pixel-project-direction-v1"
    status: Literal["proposed"] = "proposed"
    composition: Composition
    draft_content_sha256: Digest
    fact_ids: tuple[Digest, ...] = Field(max_length=12)
    rationale: str
    major_titles: Literal["pixel_art_lettering"] = "pixel_art_lettering"
    secondary_text: Literal["normal_readable_fonts"] = "normal_readable_fonts"
    interpretation: Literal["visual_metaphor_not_verified_architecture"] = (
        "visual_metaphor_not_verified_architecture"
    )


def propose_direction(page):
    claims = _claims(page.draft)
    notebooks = [
        claim for claim in claims if any(ref.path.endswith(".ipynb") for ref in claim.evidence)
    ]
    containers = [
        claim
        for claim in claims
        if any(ref.path.rsplit("/", 1)[-1] == "Dockerfile" for ref in claim.evidence)
    ]
    entries = [claim for claim in claims if claim.report_locator.startswith("entry_points[")]
    if notebooks:
        composition, selected = "notebook_desk", notebooks
        rationale = (
            "Notebook evidence suggests a study desk with source notes and an open notebook."
        )
    elif containers:
        composition, selected = "container_shelf", containers
        rationale = (
            "Dockerfile declarations suggest a modular shelf illustration "
            "for inspecting configuration."
        )
    elif entries:
        composition, selected = "terminal_station", entries
        rationale = (
            "Declared entry points suggest a terminal-themed station for inspecting interfaces."
        )
    else:
        composition, selected = "source_studio", claims
        rationale = "A general source studio keeps the available repository evidence central."
    return ProjectDirection(
        composition=composition,
        draft_content_sha256=draft_content_digest(page.draft),
        fact_ids=tuple(claim.fact_id for claim in selected[:12]),
        rationale=rationale,
    )


class ProjectHotspot(Record):
    key: Literal["primary", "secondary", "tertiary", "quaternary"]
    target: Literal["facts", "questions", "reader"]
    x: int = Field(ge=0, le=319, strict=True)
    y: int = Field(ge=0, le=199, strict=True)
    width: int = Field(ge=24, le=320, strict=True)
    height: int = Field(ge=24, le=200, strict=True)
    fact_ids: tuple[Digest, ...] = Field(default=(), max_length=10)

    @model_validator(mode="after")
    def coherent(self):
        if self.x + self.width > 320 or self.y + self.height > 200:
            raise ValueError("hotspot outside canvas")
        if (self.target == "facts") != bool(self.fact_ids) or len(self.fact_ids) != len(
            set(self.fact_ids)
        ):
            raise ValueError("fact targets require unique referenced facts")
        return self


class ProjectBindings(Record):
    contract: Literal["pixel-project-bindings-v1"] = "pixel-project-bindings-v1"
    status: Literal["proposed"] = "proposed"
    scene_asset_id: Digest
    draft_content_sha256: Digest
    hotspots: tuple[ProjectHotspot, ...] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def distinct(self):
        if len({spot.key for spot in self.hotspots}) != len(self.hotspots):
            raise ValueError("duplicate hotspot key")
        for index, first in enumerate(self.hotspots):
            for second in self.hotspots[index + 1 :]:
                if (
                    first.x < second.x + second.width
                    and second.x < first.x + first.width
                    and first.y < second.y + second.height
                    and second.y < first.y + first.height
                ):
                    raise ValueError("overlapping hotspots")
        return self


def project_hotspots(page, direction, artwork, bindings=None):
    known = {claim.fact_id for claim in _claims(page.draft)}
    if bindings is not None:
        if (
            artwork.hero_scene is None
            or bindings.scene_asset_id != artwork.hero_scene.id
            or bindings.draft_content_sha256 != draft_content_digest(page.draft)
            or any(not set(spot.fact_ids) <= known for spot in bindings.hotspots)
        ):
            raise PageError("project_bindings_source_or_asset_mismatch")
        return bindings.hotspots
    if artwork.hero_scene:
        return ()
    coordinates = {
        "terminal_station": (105, 58, 118, 70),
        "notebook_desk": (103, 85, 108, 61),
        "container_shelf": (184, 44, 92, 95),
        "source_studio": (157, 83, 66, 42),
    }
    x, y, width, height = coordinates[direction.composition]
    return (
        ProjectHotspot(
            key="primary",
            target="facts" if direction.fact_ids else "questions",
            x=x,
            y=y,
            width=width,
            height=height,
            fact_ids=direction.fact_ids[:10],
        ),
    )
