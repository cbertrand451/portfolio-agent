"""Replaceable artwork boundary: deterministic mock or original declarative pixel recipes."""

import json
from io import BytesIO
from typing import Literal, Protocol

from pydantic import Field, field_validator, model_validator

from .artwork import ArtworkLibrary, AssetRole, identity
from .config import RepositoryName
from .content_models import Digest
from .evidence import Record, json_object
from .feedback import StyleBrief
from .pages import PageError
from .pixel_drawing import PixelDrawing, render_drawing


class ArtworkRequest(Record):
    contract: Literal["pixel-artwork-request-v1"] = "pixel-artwork-request-v1"
    project: RepositoryName
    role: AssetRole
    prompt: str = Field(min_length=1, max_length=1000)
    references: tuple[Digest, ...] = Field(default=(), max_length=8)
    style_contract: Literal["pixel-world-tokens-v2"] = "pixel-world-tokens-v2"
    major_titles: Literal["pixel_art_lettering"] = "pixel_art_lettering"
    secondary_text: Literal["normal_readable_fonts"] = "normal_readable_fonts"
    style_tokens_json: str = Field(min_length=1, max_length=4096)

    @field_validator("style_tokens_json")
    @classmethod
    def shared_style(cls, value):
        from .scenes import WorldTokens

        WorldTokens.model_validate(json.loads(value, object_pairs_hook=json_object))
        return value


class ArtworkProvider(Protocol):
    identity: str

    def generate(self, request: ArtworkRequest, references: tuple[bytes, ...]) -> bytes: ...


class StyledArtworkRequest(ArtworkRequest):
    contract: Literal["pixel-artwork-request-v2"] = "pixel-artwork-request-v2"
    style_brief: StyleBrief

    @model_validator(mode="after")
    def brief_scope(self):
        if self.style_brief.repository.casefold() != self.project.casefold():
            raise ValueError("style brief project mismatch")
        if any(
            item.disposition == "avoid" and set(item.references) & set(self.references)
            for item in self.style_brief.items
        ):
            raise ValueError("rejected artwork reference selected")
        return self


def parse_artwork_request(value):
    if not isinstance(value, dict):
        raise ValueError("artwork request must be an object")
    if value.get("contract") == "pixel-artwork-request-v3":
        return DrawingArtworkRequest.model_validate(value)
    model = (
        StyledArtworkRequest
        if value.get("contract") == "pixel-artwork-request-v2"
        else ArtworkRequest
    )
    return model.model_validate(value)


class DrawingArtworkRequest(ArtworkRequest):
    contract: Literal["pixel-artwork-request-v3"] = "pixel-artwork-request-v3"
    drawing: PixelDrawing
    style_brief: StyleBrief | None = None

    @model_validator(mode="after")
    def scope(self):
        if self.style_brief:
            StyledArtworkRequest.model_validate(
                {
                    **self.model_dump(exclude={"contract", "drawing"}),
                    "contract": "pixel-artwork-request-v2",
                }
            )
        return self


class ProceduralArtworkProvider:
    identity = "procedural-pixel-v1"

    def generate(self, request: DrawingArtworkRequest, references: tuple[bytes, ...]) -> bytes:
        # References inform the authored recipe; this renderer does not infer from images.
        return render_drawing(request.drawing)


class MockArtworkProvider:
    identity = "mock-pixel-v1"

    def generate(self, request, references):
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            raise PageError("artwork_setup_required") from None
        image = Image.new("RGB", (320, 200), "#141e28")
        draw = ImageDraw.Draw(image)
        if request.role == "hero_title":
            from .pixel_letters import GLYPHS

            image = Image.new("RGBA", (224, 40), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            for column, character in enumerate("MOCK ART"):
                for y, row in enumerate(GLYPHS[character].split("/")):
                    for x, bit in enumerate(row):
                        if bit == "1":
                            draw.rectangle(
                                (column * 28 + x * 4, y * 4, column * 28 + x * 4 + 3, y * 4 + 3),
                                fill="#f1e8d2",
                            )
            output = BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
        draw.rectangle((12, 12, 307, 187), fill="#303d46")
        draw.rectangle((35, 32, 115, 112), fill="#293d59")
        draw.rectangle((65, 60, 85, 80), fill="#f1e8d2")
        draw.rectangle((95, 125, 270, 135), fill="#956447")
        draw.rectangle((170, 75, 240, 124), fill="#79b5ac")
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()


def generate_artwork(
    library: ArtworkLibrary,
    *,
    key,
    project,
    role,
    prompt,
    references=(),
    replace_id=None,
    style_brief=None,
    drawing=None,
):
    selected = [library.get(ref) for ref in references]
    if any(record.project != project for record, _ in selected):
        raise PageError("artwork_reference_scope_mismatch")
    from .scenes import WorldTokens

    request_model = (
        DrawingArtworkRequest
        if drawing is not None
        else StyledArtworkRequest
        if style_brief is not None
        else ArtworkRequest
    )
    request = request_model(
        project=project,
        role=role,
        prompt=prompt,
        references=tuple(record.id for record, _ in selected),
        style_tokens_json=WorldTokens().model_dump_json(),
        **({"style_brief": style_brief} if style_brief is not None else {}),
        **({"drawing": drawing} if drawing is not None else {}),
    )
    provider = ProceduralArtworkProvider() if drawing is not None else MockArtworkProvider()
    return library._store(
        provider.generate(request, tuple(data for _, data in selected)),
        key=key,
        project=project,
        role=role,
        creator="Portfolio Agent declarative pixel renderer"
        if drawing
        else "Portfolio Agent deterministic mock",
        alt_text=(
            prompt[:100]
            if drawing
            else "Mock art"
            if role == "hero_title"
            else "Illustrative mock artwork; not model-generated project art."
        ),
        license="MIT",
        origin="generated",
        provider=provider.identity,
        request_sha256=identity(request.model_dump()),
        request_json=request.model_dump_json(),
        references=request.references,
        replace_id=replace_id,
    )
