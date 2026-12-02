"""Original pixel geometry. No downloaded art, tracing, scripts or external SVG resources."""


def studio_svg(palette):
    shapes = []

    def rect(x, y, width, height, color):
        shapes.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" '
            f'fill="{getattr(palette, color)}"/>'
        )

    def group(name):
        shapes.append(f'<g id="{name}">')

    group("architecture")
    rect(0, 0, 320, 200, "ink")
    rect(8, 8, 304, 147, "wall")
    rect(8, 147, 304, 45, "wood_dark")
    for y in (150, 164, 178):
        rect(8, y, 304, 1, "wood")
        for x in range(17 + (y % 3) * 17, 310, 56):
            rect(x, y, 1, 13, "ink")
    rect(8, 142, 304, 6, "ink")
    # Night window: a quiet skyline, moon and silhouettes in a custom composition.
    rect(25, 21, 91, 84, "ink")
    rect(29, 25, 83, 76, "sky")
    rect(34, 30, 2, 2, "paper")
    rect(88, 34, 2, 2, "paper")
    rect(102, 57, 1, 1, "paper")
    rect(61, 36, 11, 13, "paper")
    rect(66, 33, 8, 18, "paper")
    rect(70, 33, 7, 12, "sky")
    for x, height in ((30, 16), (39, 25), (50, 12), (61, 21), (79, 13), (91, 27), (104, 19)):
        rect(x, 101 - height, 9, height, "forest")
        rect(x + 3, 98 - height, 3, 3, "forest")
    rect(68, 25, 4, 76, "ink")
    rect(29, 60, 83, 4, "ink")
    rect(22, 102, 97, 4, "wood")
    # Wall courses and a framed drawing.
    for y in (14, 44, 74, 104, 134):
        rect(123, y, 180, 1, "wall_edge")
    rect(146, 24, 31, 35, "ink")
    rect(149, 27, 25, 29, "paper")
    rect(154, 42, 14, 8, "sage")
    rect(160, 35, 4, 15, "sage")
    rect(154, 33, 4, 4, "amber")
    shapes.append("</g>")
    group("furniture")
    # Desk and shelf use consistent lower-right two-pixel shadows.
    rect(87, 133, 168, 6, "ink")
    rect(83, 127, 168, 6, "wood")
    rect(83, 125, 168, 2, "wood_light")
    rect(93, 133, 7, 42, "wood_dark")
    rect(233, 133, 7, 42, "wood_dark")
    rect(96, 173, 9, 3, "ink")
    rect(236, 173, 9, 3, "ink")
    rect(248, 43, 47, 83, "ink")
    rect(251, 46, 41, 77, "wood_dark")
    for y in (69, 96, 120):
        rect(249, y, 45, 3, "wood")
        rect(251, y, 41, 1, "wood_light")
    # A low chair and a small woven rug.
    rect(113, 158, 110, 24, "rug")
    for x in range(117, 222, 8):
        rect(x, 160, 3, 1, "wood_light")
        rect(x, 178, 3, 1, "wood_light")
    rect(165, 137, 37, 24, "ink")
    rect(168, 140, 31, 18, "teal")
    rect(171, 161, 4, 19, "ink")
    rect(192, 161, 4, 19, "ink")
    shapes.append("</g>")
    group("objects")
    # Screen: abstract marks, no fabricated project metrics or live system status.
    rect(157, 83, 66, 41, "ink")
    rect(160, 86, 60, 32, "screen")
    rect(164, 90, 16, 2, "teal")
    for x, y, width, color in (
        (164, 96, 31, "paper"),
        (169, 101, 20, "sage"),
        (169, 106, 37, "teal"),
        (164, 111, 13, "amber"),
    ):
        rect(x, y, width, 2, color)
    rect(187, 122, 6, 3, "ink")
    rect(178, 124, 24, 1, "wood_light")
    rect(158, 125, 40, 2, "paper")
    # Warm desk lamp and cup.
    rect(109, 103, 3, 22, "ink")
    rect(99, 99, 22, 4, "ink")
    rect(102, 91, 16, 9, "amber")
    rect(105, 88, 10, 4, "amber")
    rect(101, 123, 19, 2, "ink")
    rect(129, 115, 9, 10, "paper")
    rect(138, 117, 3, 5, "paper")
    rect(130, 114, 7, 2, "wood_dark")
    # Reference books on the shelf.
    for x, height, color in (
        (254, 17, "sage"),
        (260, 20, "amber"),
        (266, 14, "paper"),
        (273, 18, "teal"),
        (280, 21, "rug"),
    ):
        rect(x, 69 - height, 5, height, color)
        rect(x + 1, 65, 3, 1, "wood_light")
    rect(257, 90, 26, 4, "paper")
    rect(260, 86, 24, 4, "rug")
    rect(255, 82, 25, 4, "sage")
    # Floor plant, with stepped leaf silhouettes.
    rect(40, 143, 20, 25, "ink")
    rect(42, 144, 16, 21, "clay")
    rect(45, 165, 11, 3, "wood_dark")
    rect(49, 114, 3, 30, "forest")
    for x, y, width, height in (
        (37, 119, 13, 5),
        (42, 113, 8, 6),
        (52, 109, 12, 5),
        (52, 117, 9, 7),
        (35, 130, 15, 4),
        (52, 128, 13, 5),
    ):
        rect(x, y, width, height, "sage")
    rect(51, 110, 2, 26, "teal")
    shapes.append("</g>")
    group("lighting")
    rect(83, 125, 38, 1, "amber")
    rect(160, 86, 60, 1, "teal")
    shapes.append("</g>")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200" '
        'shape-rendering="crispEdges" role="img" aria-labelledby="title desc">'
        '<title id="title">The quiet workshop</title><desc id="desc">An original pixel-art '
        "room with a night window, a plant, a desk lamp, a computer and a bookshelf.</desc>"
        + "".join(shapes)
        + "</svg>"
    ).encode()
