"""Original editable study: layered materials, quiet atmosphere, no game mechanics."""

import random

from .pixel_drawing import PixelDrawing, PixelShape
from .pixel_world import PixelWorld, WorldLayer

PALETTE = {
    "ink": "#141e28",
    "wall": "#303d46",
    "seam": "#35444d",
    "sky": "#293d59",
    "glass": "#536580",
    "paper": "#f1e8d2",
    "wood_dark": "#503d36",
    "wood": "#956447",
    "wood_light": "#bc9162",
    "sage": "#9cac7b",
    "leaf": "#546b58",
    "teal": "#79b5ac",
    "clay": "#b67758",
    "amber": "#edbb6e",
    "light": "#f7dca0",
}


def study_world(seed=451):
    rng = random.Random(seed)

    def rectangle(x, y, right, bottom, color):
        return PixelShape(points=((x, y), (right, bottom)), color=color)

    def layer(key, shapes, **options):
        frames = options.pop("frames", (tuple(shapes),))
        drawing = PixelDrawing(width=320, height=200, palette=PALETTE, frames=frames)
        return WorldLayer(
            key=key, width=320, height=200, frames=len(frames), drawing=drawing, **options
        )

    architecture = [rectangle(0, 0, 319, 199, "wall")]
    architecture += [rectangle(0, y, 319, y, "seam") for y in (25, 51, 77, 103, 129)]
    architecture += [
        rectangle(19, 17, 120, 118, "ink"),
        rectangle(23, 21, 116, 114, "wood"),
        rectangle(26, 24, 113, 111, "sky"),
    ]
    for _ in range(32):
        x, y = rng.randrange(29, 110), rng.randrange(27, 94)
        architecture.append(rectangle(x, y, x, y, "glass"))
    architecture += [
        rectangle(91, 32, 100, 40, "paper"),
        rectangle(88, 35, 102, 38, "paper"),
        rectangle(26, 97, 113, 111, "ink"),
        rectangle(66, 24, 70, 111, "wood_dark"),
        rectangle(26, 65, 113, 68, "wood_dark"),
        rectangle(16, 115, 124, 120, "wood_light"),
    ]
    architecture += [rectangle(0, 151, 319, 199, "wood_dark")]
    for y in (155, 170, 185):
        architecture.append(rectangle(0, y, 319, y, "wood"))
    for x in (18, 116, 245):
        architecture.append(rectangle(x, 155, x, 169, "ink"))

    furniture = [
        rectangle(173, 25, 300, 29, "wood_light"),
        rectangle(177, 30, 296, 36, "wood_dark"),
    ]
    for x in range(181, 290, 10):
        top = rng.randrange(5, 13)
        color = rng.choice(("sage", "teal", "clay", "wood"))
        furniture += [
            rectangle(x, top, x + 7, 24, "ink"),
            rectangle(x + 1, top + 1, x + 5, 23, color),
            rectangle(x + 2, top + 4, x + 4, top + 4, "paper"),
        ]
    furniture += [
        rectangle(38, 129, 292, 137, "wood_dark"),
        rectangle(35, 125, 295, 130, "wood_light"),
        rectangle(41, 138, 48, 183, "wood"),
        rectangle(281, 138, 288, 183, "wood"),
        rectangle(233, 138, 278, 165, "wood"),
        rectangle(237, 141, 275, 151, "wood_dark"),
        rectangle(253, 145, 260, 146, "wood_light"),
    ]
    for _ in range(80):
        x, y = rng.randrange(38, 290), rng.randrange(126, 130)
        furniture.append(rectangle(x, y, min(293, x + rng.randrange(1, 5)), y, "wood"))

    objects = [
        rectangle(127, 74, 205, 118, "ink"),
        rectangle(130, 77, 202, 113, "seam"),
        rectangle(133, 80, 199, 109, "sky"),
        rectangle(160, 119, 174, 121, "wood_dark"),
        rectangle(151, 122, 184, 124, "ink"),
        rectangle(135, 127, 201, 128, "paper"),
        rectangle(75, 117, 110, 123, "paper"),
        rectangle(77, 118, 108, 118, "wood"),
        rectangle(88, 114, 118, 116, "teal"),
        rectangle(217, 114, 229, 124, "clay"),
        rectangle(219, 113, 227, 114, "paper"),
        rectangle(230, 116, 232, 121, "clay"),
    ]
    for y, end in ((85, 170), (90, 188), (95, 178), (100, 158)):
        objects.append(rectangle(140, y, end, y + 1, "teal"))
    objects += [
        rectangle(265, 107, 281, 123, "clay"),
        rectangle(267, 107, 269, 120, "wood_light"),
        rectangle(272, 84, 274, 107, "leaf"),
    ]
    for x, y in ((260, 93), (273, 87), (265, 80), (276, 97)):
        objects += [
            rectangle(x, y, x + 7, y + 4, "leaf"),
            rectangle(x + 1, y, x + 5, y + 1, "sage"),
        ]

    lamp = [
        rectangle(52, 82, 54, 122, "ink"),
        rectangle(45, 122, 65, 124, "wood_dark"),
        rectangle(42, 77, 65, 86, "clay"),
        rectangle(46, 73, 61, 76, "wood_light"),
    ]
    lit = [*lamp, rectangle(44, 85, 64, 87, "light"), rectangle(42, 124, 70, 125, "amber")]
    steam = []
    for offset in (0, 1, 2):
        steam.append(
            tuple(
                rectangle(
                    221 + ((y + offset) % 3), 101 + y, 221 + ((y + offset) % 3), 102 + y, "glass"
                )
                for y in (0, 3, 6)
            )
        )
    return PixelWorld(
        mood="A quiet evening study: rain-blue window, worn timber, books, a warm lamp and tea.",
        seed=seed,
        layers=(
            layer("architecture", architecture),
            layer("furniture", furniture),
            layer("objects", objects, parallax=1),
            layer("lamp", (), frames=(tuple(lamp), tuple(lit)), behavior="toggle"),
            layer("steam", (), frames=tuple(steam), behavior="hover"),
        ),
    )
