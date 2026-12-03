"""Bounded, declarative pixel drawing. Recipes are data, never executable code."""

from io import BytesIO
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .evidence import Record
from .pages import PageError

Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
Coordinate = Annotated[int, Field(ge=0, le=511, strict=True)]


class PixelShape(Record):
    kind: Literal["rectangle", "ellipse", "line", "polygon"] = "rectangle"
    points: tuple[tuple[Coordinate, Coordinate], ...] = Field(min_length=2, max_length=32)
    color: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")

    @model_validator(mode="after")
    def geometry(self):
        if self.kind == "polygon":
            if len(self.points) < 3:
                raise ValueError("polygon needs three points")
        elif len(self.points) != 2:
            raise ValueError("primitive needs two points")
        if self.kind in {"rectangle", "ellipse"} and (
            self.points[0][0] > self.points[1][0] or self.points[0][1] > self.points[1][1]
        ):
            raise ValueError("reversed bounds")
        return self


class PixelDrawing(Record):
    contract: Literal["pixel-drawing-v1"] = "pixel-drawing-v1"
    width: int = Field(ge=1, le=512, strict=True)
    height: int = Field(ge=1, le=512, strict=True)
    palette: dict[str, Color] = Field(min_length=1, max_length=64)
    frames: tuple[tuple[PixelShape, ...], ...] = Field(min_length=1, max_length=16)
    frame_ms: int = Field(ge=80, le=5000, default=240, strict=True)

    @model_validator(mode="after")
    def bounded(self):
        if self.width * len(self.frames) > 2048 or sum(map(len, self.frames)) > 8192:
            raise ValueError("drawing budget exceeded")
        for frame in self.frames:
            for shape in frame:
                if shape.color not in self.palette or any(
                    x >= self.width or y >= self.height for x, y in shape.points
                ):
                    raise ValueError("unknown color or out-of-canvas point")
        return self


def render_drawing(recipe: PixelDrawing) -> bytes:
    """Export a transparent RGBA PNG; animation frames form a horizontal atlas."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        raise PageError("artwork_setup_required") from None
    atlas = Image.new("RGBA", (recipe.width * len(recipe.frames), recipe.height))
    for index, shapes in enumerate(recipe.frames):
        frame = Image.new("RGBA", (recipe.width, recipe.height))
        draw = ImageDraw.Draw(frame)
        for shape in shapes:
            points = list(shape.points)
            method = getattr(draw, shape.kind)
            if shape.kind == "line":
                method(points, fill=recipe.palette[shape.color], width=1)
            else:
                method(points, fill=recipe.palette[shape.color])
        atlas.paste(frame, (index * recipe.width, 0))
    output = BytesIO()
    atlas.save(output, format="PNG", optimize=False)
    data = output.getvalue()
    if len(data) > 1024 * 1024:
        raise PageError("artwork_file_too_large_or_empty")
    return data
