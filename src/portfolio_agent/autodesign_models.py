"""Untrusted model design data. These contracts grant no execution or publishing rights."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .config import RepositoryName
from .content_models import Digest, ProviderIdentity
from .evidence import Record
from .feedback import StyleBrief
from .pixel_drawing import Color, PixelDrawing, PixelShape

LAYOUTS = ("chapters", "exhibit", "field_notes", "timeline", "trail")
Text = Annotated[str, Field(min_length=1, max_length=400)]
Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")]


class DesignExcerpt(Record):
    path: str = Field(min_length=1, max_length=240)
    sha256: Digest
    text: str = Field(max_length=6000)


class PaletteSource(Record):
    path: str
    sha256: Digest
    color: Color
    role: str = Field(max_length=60)


class DesignContext(Record):
    repository: RepositoryName
    repository_id: int | None = Field(default=None, gt=0)
    commit_sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    report_sha256: Digest
    excerpts: tuple[DesignExcerpt, ...] = Field(max_length=8)
    colors: tuple[PaletteSource, ...] = Field(max_length=16)
    facts: tuple[Text, ...] = Field(max_length=24)
    local_source: bool = False


class DesignPalette(Record):
    background: Color
    surface: Color
    ink: Color
    accent: Color
    highlight: Color
    shadow: Color

    @model_validator(mode="after")
    def readable(self):
        if any(contrast(self.ink, color) < 4.5 for color in (self.background, self.surface)):
            raise ValueError("design body text contrast is too low")
        return self


def contrast(first, second):
    def luminance(value):
        channels = [int(value[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        channels = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return sum(c * w for c, w in zip(channels, (0.2126, 0.7152, 0.0722), strict=True))

    a, b = sorted((luminance(first), luminance(second)))
    return (b + 0.05) / (a + 0.05)


class DesignChapter(Record):
    key: Key
    title: str = Field(min_length=1, max_length=60)
    text: Text
    evidence_paths: tuple[str, ...] = Field(min_length=1, max_length=3)
    art_direction: str = Field(min_length=1, max_length=300)
    interaction: Literal["reveal", "ambient", "none"]


class DesignPlan(Record):
    contract: Literal["project-design-plan-v1"] = "project-design-plan-v1"
    title: str = Field(min_length=1, max_length=60)
    subject: str = Field(min_length=1, max_length=100)
    metaphor: str = Field(min_length=1, max_length=160)
    layout: Literal["chapters", "exhibit", "field_notes", "timeline", "trail"]
    palette: DesignPalette
    hero_direction: str = Field(min_length=1, max_length=400)
    chapters: tuple[DesignChapter, ...] = Field(min_length=2, max_length=4)

    @model_validator(mode="after")
    def distinct(self):
        if len({chapter.key for chapter in self.chapters}) != len(self.chapters) or any(
            chapter.key == "hero" for chapter in self.chapters
        ):
            raise ValueError("duplicate design chapter")
        return self


DesignX = Annotated[int, Field(ge=0, le=319, strict=True)]
DesignY = Annotated[int, Field(ge=0, le=199, strict=True)]
DesignPoint = tuple[DesignX, DesignY]


class DesignShape(PixelShape):
    """A deliberately smaller decoding grammar than the general artwork recipe."""

    kind: Literal["rectangle", "ellipse", "line"]
    points: tuple[DesignPoint, DesignPoint]
    color: Literal["background", "surface", "ink", "accent", "highlight", "shadow"]


class ArtResponse(Record):
    shapes: tuple[DesignShape, ...] = Field(min_length=4, max_length=32)

    @model_validator(mode="after")
    def nonrepeating(self):
        if len({shape.model_dump_json() for shape in self.shapes}) < 4:
            raise ValueError("drawing must contain distinct purposeful shapes")
        return self


class DesignRequest(Record):
    contract: Literal["project-design-request-v1"] = "project-design-request-v1"
    request_sha256: Digest
    instructions: str
    context: DesignContext
    preferences: StyleBrief
    reference_revision: Digest | None = None

    @model_validator(mode="after")
    def identity(self):
        from .artwork import identity

        core = self.model_dump(mode="json", exclude={"contract", "request_sha256"})
        if identity(core) != self.request_sha256:
            raise ValueError("design request digest mismatch")
        if self.preferences.repository.casefold() != self.context.repository.casefold():
            raise ValueError("design request scope mismatch")
        return self


class DrawingRequest(Record):
    contract: Literal["project-drawing-request-v1"] = "project-drawing-request-v1"
    instructions: str
    subject: str
    art_direction: str
    width: Literal[320] = 320
    height: Literal[200] = 200
    palette: DesignPalette


class DirectorPrompt(Record):
    contract: Literal["project-design-request-v1"] = "project-design-request-v1"
    instructions: str
    request_sha256: Digest
    repository: RepositoryName
    source_excerpts: dict[str, str]
    source_colors: tuple[PaletteSource, ...]
    preferences: tuple[str, ...]


class DesignDraft(Record):
    contract: Literal["project-design-draft-v1"] = "project-design-draft-v1"
    request: DesignRequest
    provider: ProviderIdentity
    plan: DesignPlan
    drawings: dict[Key, PixelDrawing] = Field(min_length=3, max_length=5)
    author: str = Field(min_length=1, max_length=80)
    font: Literal["Pixelify Sans"] = "Pixelify Sans"
    adjustments: tuple[str, ...] = Field(default=(), max_length=16)
    content_review_required: Literal[True] = True
    design_approved: Literal[False] = False
    publication_authorized: Literal[False] = False

    @model_validator(mode="after")
    def scope(self):
        expected = {"hero", *(chapter.key for chapter in self.plan.chapters)}
        if set(self.drawings) != expected:
            raise ValueError("design artwork does not match chapters")
        paths = {excerpt.path for excerpt in self.request.context.excerpts}
        if any(not set(ch.evidence_paths) <= paths for ch in self.plan.chapters):
            raise ValueError("design cites unavailable source")
        palette = self.plan.palette.model_dump()
        if any(
            drawing.width != 320
            or drawing.height != 200
            or len(drawing.frames) != 1
            or drawing.palette != palette
            for drawing in self.drawings.values()
        ):
            raise ValueError("design drawing scope mismatch")
        primary = next((c.color for c in self.request.context.colors if c.role == "primary"), None)
        if primary and self.plan.palette.accent.casefold() != primary.casefold():
            raise ValueError("source primary color was not used")
        if (
            not primary
            and self.request.context.colors
            and self.plan.palette.accent.casefold()
            not in {c.color.casefold() for c in self.request.context.colors}
        ):
            raise ValueError("source palette was not used")
        return self
