"""Original project-specific compositions sharing the workshop's palette and pixel grid."""

from .scene_art import studio_svg


def project_svg(composition, palette):
    if composition == "source_studio":
        return studio_svg(palette)
    shapes = []

    def rect(x, y, width, height, color):
        shapes.append(
            f'<rect x="{x}" y="{y}" width="{width}" height="{height}" '
            f'fill="{getattr(palette, color)}"/>'
        )

    rect(0, 0, 320, 200, "ink")
    rect(8, 8, 304, 184, "wall")
    rect(8, 157, 304, 35, "wood_dark")
    for y in (159, 172, 185):
        rect(8, y, 304, 1, "wood")
    if composition == "terminal_station":
        # A wide console and separate reference screen; marks are decorative, not commands.
        rect(27, 28, 52, 78, "ink")
        rect(30, 31, 46, 72, "sky")
        rect(46, 44, 9, 11, "paper")
        rect(95, 129, 157, 7, "wood")
        rect(100, 136, 7, 41, "ink")
        rect(238, 136, 7, 41, "ink")
        rect(105, 58, 118, 69, "ink")
        rect(109, 62, 110, 59, "screen")
        for index, width in enumerate((29, 64, 44, 80, 33)):
            rect(117, 72 + index * 8, width, 2, "teal" if index % 2 else "paper")
        rect(236, 78, 48, 48, "ink")
        rect(239, 81, 42, 39, "sky")
        rect(244, 88, 26, 3, "amber")
        rect(244, 97, 19, 2, "sage")
        rect(132, 128, 66, 2, "paper")
        rect(42, 137, 25, 34, "clay")
        rect(51, 111, 4, 27, "sage")
        rect(41, 115, 25, 6, "sage")
    elif composition == "notebook_desk":
        # Open notebook, loose paper and a low window; no invented plots or metrics.
        rect(42, 21, 231, 39, "ink")
        rect(46, 25, 223, 31, "sky")
        rect(76, 25, 3, 31, "ink")
        rect(183, 25, 3, 31, "ink")
        rect(222, 31, 10, 12, "paper")
        rect(48, 130, 231, 19, "wood")
        rect(54, 149, 8, 30, "ink")
        rect(262, 149, 8, 30, "ink")
        rect(99, 81, 116, 69, "ink")
        rect(103, 85, 52, 61, "paper")
        rect(158, 85, 53, 61, "paper")
        for y in (94, 105, 116, 127):
            rect(110, y, 35, 2, "wood_light")
            rect(168, y, 30, 2, "wood_light")
        rect(62, 100, 25, 30, "sage")
        rect(65, 96, 25, 30, "paper")
        rect(239, 94, 19, 32, "rug")
        rect(243, 91, 12, 3, "paper")
    else:
        # A shelf of illustrative modules, with no arrows or claimed runtime relationships.
        rect(181, 40, 98, 104, "ink")
        rect(185, 44, 90, 96, "wood_dark")
        for y in (71, 103, 135):
            rect(183, y, 94, 4, "wood")
        for x, y, color in (
            (191, 49, "sage"),
            (230, 49, "teal"),
            (198, 81, "amber"),
            (238, 81, "paper"),
            (191, 113, "rug"),
        ):
            rect(x, y, 28, 21, color)
            rect(x + 4, y + 5, 15, 2, "ink")
        rect(36, 130, 125, 6, "wood")
        rect(41, 136, 7, 37, "ink")
        rect(148, 136, 7, 37, "ink")
        rect(56, 73, 82, 56, "ink")
        rect(60, 77, 74, 46, "screen")
        for y in (86, 96, 106):
            rect(68, y, 48, 3, "teal")
        rect(57, 27, 43, 26, "paper")
        rect(62, 32, 15, 3, "wood")
        rect(62, 40, 28, 2, "wood")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200" '
        'shape-rendering="crispEdges"><title>Proposed project illustration</title>'
        + "".join(shapes)
        + "</svg>"
    ).encode()
