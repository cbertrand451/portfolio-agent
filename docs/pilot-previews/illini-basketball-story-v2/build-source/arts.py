"""Original pixel recipes for the Illini story study. No reference pixels copied."""

from portfolio_agent.pixel_drawing import PixelDrawing
from portfolio_agent.pixel_letters import GLYPHS

PALETTE = {
    "ink": "#081322",
    "deep": "#0f1e33",
    "navy": "#13294B",
    "blue": "#1d58a7",
    "slate": "#365579",
    "steel": "#748aa1",
    "orange": "#FF5F05",
    "burnt": "#b53c06",
    "amber": "#FCB316",
    "peach": "#ffab72",
    "white": "#fff5df",
    "paper": "#dedacb",
    "gray": "#707372",
    "wood": "#bd7a41",
    "wood_lit": "#e6a566",
    "wood_dark": "#90572f",
    "skin": "#ac6b47",
    "skin_lit": "#dc9768",
    "hair": "#231e24",
    "leaf": "#435645",
    "brick": "#85503e",
}


class Drawing:
    def __init__(self, width, height):
        self.width, self.height, self.ops = width, height, []

    def shape(self, kind, color, points):
        points = [
            [max(0, min(x, self.width - 1)), max(0, min(y, self.height - 1))] for x, y in points
        ]
        self.ops.append({"kind": kind, "color": color, "points": points})

    def rect(self, x, y, right, bottom, color):
        self.shape("rectangle", color, [[x, y], [right, bottom]])

    def line(self, x, y, right, bottom, color):
        self.shape("line", color, [[x, y], [right, bottom]])

    def ellipse(self, x, y, right, bottom, color):
        self.shape("ellipse", color, [[x, y], [right, bottom]])

    def poly(self, points, color):
        self.shape("polygon", color, points)

    def text(self, text, x, y, color, scale=1):
        for i, char in enumerate(text):
            if char == " ":
                continue
            for yy, row in enumerate(GLYPHS[char].split("/")):
                for xx, bit in enumerate(row):
                    if bit == "1":
                        a, b = x + (i * 6 + xx) * scale, y + yy * scale
                        self.rect(a, b, a + scale - 1, b + scale - 1, color)

    def ball(self, x, y, r=9):
        # Every seam and highlight is clipped to the same circular silhouette.
        # Horizontal runs preserve a clean transparent surround, with no backing tile.
        for dy in range(-r, r + 1):
            row = []
            for dx in range(-r, r + 1):
                distance = dx * dx + dy * dy
                if distance > r * r:
                    continue
                color = "orange"
                if dx + dy > r * 0.65:
                    color = "burnt"
                elif dx + dy < -r * 0.8:
                    color = "peach"
                curve = round(r * 0.58 - (dy * dy) / (r * 2.8))
                if dx == 0 or dy == 0 or (r >= 9 and abs(dx) == curve):
                    color = "ink"
                if distance > (r - 1) ** 2:
                    color = "ink"
                row.append((dx, color))
            if not row:
                continue
            start, color = row[0]
            end = start
            for dx, next_color in row[1:] + [(r + 2, None)]:
                if next_color != color or dx != end + 1:
                    self.rect(x + start, y + dy, x + end, y + dy, color)
                    start, color = dx, next_color
                end = dx

    def recipe(self):
        return PixelDrawing(
            width=self.width, height=self.height, palette=PALETTE, frames=(tuple(self.ops),)
        )


def arena():
    d = Drawing(512, 320)
    d.rect(0, 0, 511, 319, "ink")
    for y, color in ((0, "deep"), (60, "navy"), (110, "slate")):
        d.rect(0, y, 511, y + 59, color)
    # Campus horizon: original silhouettes, not a claim of exact architecture.
    for x, h in (
        (2, 37),
        (38, 48),
        (74, 30),
        (106, 62),
        (151, 33),
        (335, 38),
        (368, 58),
        (407, 36),
        (447, 48),
        (484, 31),
    ):
        d.rect(x, 156 - h, min(x + 25, 511), 158, "deep")
        d.rect(x + 3, 156 - h + 3, min(x + 23, 511), 158, "navy")
        for xx in range(x + 5, min(x + 22, 511), 7):
            for yy in range(164 - h, 153, 9):
                d.rect(xx, yy, xx + 2, yy + 3, "amber")
    d.rect(119, 87, 129, 129, "brick")
    d.rect(122, 78, 126, 87, "paper")
    d.poly([[118, 79], [124, 69], [130, 79]], "deep")
    # Stadium girders and roof, upper light from the court lamps.
    d.poly([[0, 16], [42, 28], [42, 35], [0, 24]], "steel")
    d.poly([[511, 16], [469, 28], [469, 35], [511, 24]], "steel")
    for x in (12, 50, 454, 492):
        d.rect(x, 30, x + 2, 155, "deep")
        d.rect(x - 6, 37, x + 8, 42, "white")
        d.line(x - 4, 44, x + 7, 44, "amber")
    d.poly([[0, 155], [511, 155], [511, 231], [0, 231]], "navy")
    for row in range(6):
        yy = 158 + row * 10
        d.line(0, yy + 8, 511, yy + 8, "ink")
        for col in range(64):
            xx = col * 8 + (row % 2) * 2
            if xx + 4 > 511:
                continue
            color = ("orange", "slate", "white", "navy", "burnt")[(col * 7 + row * 3) % 5]
            d.rect(xx, yy + 1, xx + 3, yy + 3, "skin_lit" if col % 3 else "steel")
            d.rect(xx - 1 if xx else 0, yy + 4, xx + 4, yy + 7, color)
    d.rect(0, 218, 511, 230, "deep")
    d.line(0, 218, 511, 218, "orange")
    d.text("ILLINOIS", 20, 221, "white")
    d.text("FIGHTING ILLINI", 361, 221, "white")
    d.poly([[70, 231], [442, 231], [511, 319], [0, 319]], "wood")
    for yy in range(234, 319, 7):
        d.line(max(0, 70 - (yy - 231)), yy, min(511, 442 + (yy - 231)), yy, "wood_lit")
        for xx in range(95 + (yy % 3) * 11, 460, 69):
            d.line(xx, yy, xx - 2, yy + 5, "wood_dark")
    d.poly([[89, 238], [423, 238], [484, 311], [28, 311]], "white")
    d.poly([[90, 240], [422, 240], [480, 309], [32, 309]], "wood")
    d.line(256, 240, 256, 309, "white")
    d.ellipse(222, 260, 290, 289, "white")
    d.ellipse(224, 262, 288, 287, "wood")
    d.rect(247, 268, 265, 282, "orange")
    d.rect(251, 266, 261, 284, "orange")
    d.poly([[90, 254], [145, 254], [128, 285], [51, 285]], "navy")
    d.poly([[366, 254], [422, 254], [461, 285], [382, 285]], "navy")
    d.poly([[91, 255], [144, 255], [127, 284], [53, 284]], "blue")
    d.poly([[367, 255], [421, 255], [459, 284], [383, 284]], "blue")
    d.line(144, 255, 127, 284, "white")
    d.line(367, 255, 383, 284, "white")
    # Near basket: layered support, backboard, net and cast shadow.
    d.poly([[416, 287], [443, 282], [479, 289], [450, 297]], "wood_dark")
    d.rect(435, 216, 440, 287, "ink")
    d.rect(436, 216, 438, 283, "steel")
    d.rect(407, 192, 460, 224, "ink")
    d.rect(410, 195, 457, 221, "white")
    d.rect(412, 197, 455, 219, "slate")
    d.rect(425, 207, 443, 219, "white")
    d.rect(428, 210, 440, 218, "slate")
    for yy in range(226, 240, 3):
        d.line(427 + (yy - 226) // 5, yy, 444 - (yy - 226) // 5, yy, "paper")
    for xx in (428, 433, 438, 443):
        d.line(xx, 226, 436 + (xx - 435) // 2, 239, "white")
    d.ellipse(423, 220, 447, 226, "ink")
    d.ellipse(424, 221, 446, 225, "orange")
    d.line(426, 222, 444, 222, "peach")
    # Foreground banners and a ball retain interest below the title.
    for x in (12, 477):
        d.rect(x, 90, x + 20, 131, "ink")
        d.rect(x + 2, 92, x + 18, 126, "orange")
        d.rect(x + 7, 98, x + 13, 118, "navy")
        d.rect(x + 5, 97, x + 15, 100, "navy")
        d.rect(x + 5, 116, x + 15, 119, "navy")
        d.line(x + 3, 94, x + 17, 94, "peach")
    d.ball(160, 299, 12)
    return d


def prop(kind):
    d = Drawing(256, 192)
    d.ellipse(24, 167, 234, 185, "ink")
    if kind == "collect":
        # Physical source sheets falling into an Illini equipment/data crate.
        for x, y in ((29, 19), (90, 5), (150, 28)):
            d.rect(x + 5, y + 5, x + 64, y + 92, "ink")
            d.rect(x, y, x + 58, y + 85, "paper")
            d.rect(x + 3, y + 3, x + 55, y + 81, "white")
            d.rect(x + 6, y + 9, x + 52, y + 18, "navy")
            for yy in range(y + 26, y + 74, 8):
                d.line(x + 7, yy, x + 47 - (yy % 3) * 4, yy, "steel")
            d.rect(x + 7, y + 27, x + 19, y + 42, "orange")
        d.poly([[30, 117], [216, 117], [234, 172], [22, 172]], "burnt")
        d.rect(27, 123, 223, 160, "orange")
        d.rect(22, 119, 229, 126, "peach")
        d.rect(44, 136, 202, 151, "navy")
        d.text("FIGHTING ILLINI", 81, 140, "white")
    elif kind == "records":
        for x, y, col in ((28, 72, "orange"), (49, 55, "blue"), (70, 38, "slate")):
            d.rect(x, y, x + 140, y + 89, "ink")
            d.rect(x + 3, y + 3, x + 136, y + 84, col)
            d.rect(x + 6, y + 73, x + 134, y + 82, "paper")
            for yy in range(y + 75, y + 82, 3):
                d.line(x + 10, yy, x + 129, yy, "steel")
            d.rect(x + 12, y + 8, x + 128, y + 56, "navy")
        d.text("RECORDBOOK", 93, 57, "white")
        for xx in range(90, 193, 17):
            for yy in range(75, 95, 7):
                d.rect(xx, yy, xx + 11, yy + 2, "peach" if yy % 2 else "steel")
        d.ball(215, 147, 20)
    elif kind == "profiles":
        for x, y, col in ((24, 31, "blue"), (86, 12, "orange"), (150, 35, "slate")):
            d.rect(x + 4, y + 5, x + 73, y + 133, "ink")
            d.rect(x, y, x + 69, y + 126, "paper")
            d.rect(x + 3, y + 3, x + 66, y + 123, "navy")
            d.rect(x + 7, y + 7, x + 62, y + 77, col)
            d.poly(
                [
                    [x + 21, y + 24],
                    [x + 28, y + 19],
                    [x + 40, y + 19],
                    [x + 48, y + 24],
                    [x + 58, y + 39],
                    [x + 49, y + 44],
                    [x + 46, y + 36],
                    [x + 46, y + 67],
                    [x + 22, y + 67],
                    [x + 22, y + 36],
                    [x + 18, y + 44],
                    [x + 9, y + 39],
                ],
                "white",
            )
            d.rect(x + 30, y + 30, x + 37, y + 52, "navy")
            for yy, w in ((86, 48), (96, 33), (106, 41)):
                d.rect(x + 9, y + yy, x + w, y + yy + 3, "steel")
    elif kind == "map":
        d.rect(15, 14, 237, 172, "ink")
        d.rect(19, 18, 233, 168, "wood_dark")
        d.rect(24, 23, 228, 162, "paper")
        for xx in range(30, 225, 13):
            d.line(xx, 25, xx, 160, "white")
        for yy in range(30, 159, 13):
            d.line(26, yy, 226, yy, "white")
        d.poly(
            [
                [38, 55],
                [57, 47],
                [72, 51],
                [84, 45],
                [103, 54],
                [120, 49],
                [136, 57],
                [149, 52],
                [156, 65],
                [173, 64],
                [187, 55],
                [209, 52],
                [212, 63],
                [200, 76],
                [189, 82],
                [185, 102],
                [173, 116],
                [180, 136],
                [174, 141],
                [162, 118],
                [150, 110],
                [129, 109],
                [122, 121],
                [112, 119],
                [103, 107],
                [83, 104],
                [73, 94],
                [56, 90],
                [50, 73],
            ],
            "slate",
        )
        for x, y in ((61, 70), (94, 81), (126, 66), (163, 82), (189, 68)):
            d.line(x, y, 149, 90, "blue")
            d.rect(x - 3, y - 3, x + 3, y + 3, "navy")
            d.rect(x - 1, y - 1, x + 1, y + 1, "orange")
        d.rect(144, 79, 153, 99, "orange")
        d.rect(141, 87, 156, 92, "orange")
        d.text("HOMETOWNS", 91, 143, "navy")
    else:
        d.rect(42, 14, 216, 109, "ink")
        d.rect(46, 18, 212, 105, "white")
        d.rect(50, 22, 208, 101, "navy")
        d.rect(104, 58, 155, 98, "white")
        d.rect(108, 62, 151, 94, "navy")
        d.rect(125, 111, 133, 169, "steel")
        for yy in range(111, 147, 5):
            d.line(105 + (yy - 111) // 4, yy, 157 - (yy - 111) // 4, yy, "paper")
        for xx in range(106, 157, 8):
            d.line(xx, 111, 131 + (xx - 131) // 2, 148, "white")
        d.ellipse(100, 100, 161, 113, "ink")
        d.ellipse(102, 102, 159, 110, "orange")
        d.rect(93, 165, 166, 174, "navy")
        d.ball(75, 139, 22)
    return d


def player():
    frames = []
    for i, by in enumerate((33, 43, 52, 43)):
        d = Drawing(48, 64)
        d.ellipse(9, 59, 45, 63, "deep")
        # Generic athlete, no real player's likeness, statistics or jersey number.
        bend = i % 2
        d.poly([[16, 39], [23, 40], [19, 48], [17, 56], [11, 56], [13, 47]], "ink")
        d.poly([[17, 42], [20, 42], [16, 49], [15, 54], [13, 54], [15, 47]], "skin")
        d.poly([[23, 39], [30, 39], [32, 46], [35 + bend, 55], [30, 57], [27, 49], [23, 45]], "ink")
        d.poly([[26, 42], [29, 42], [30, 47], [33 + bend, 54], [31, 54], [28, 48]], "skin_lit")
        d.rect(12, 54, 16, 57, "white")
        d.rect(31 + bend, 54, 34 + bend, 57, "white")
        d.rect(9, 57, 18, 61, "ink")
        d.rect(10, 58, 17, 59, "white")
        d.line(9, 60, 19, 60, "orange")
        d.rect(30 + bend, 57, 40 + bend, 61, "ink")
        d.rect(31 + bend, 58, 39 + bend, 59, "white")
        d.line(30 + bend, 60, 41 + bend, 60, "orange")
        # Bent non-dribbling arm: shoulder, elbow and a short forward forearm.
        d.poly([[12, 20], [16, 23], [11, 28], [15, 30], [13, 34], [6, 29], [6, 26]], "ink")
        d.poly([[12, 23], [13, 24], [9, 28], [13, 30], [12, 32], [8, 29], [8, 27]], "skin")
        d.rect(11, 30, 13, 32, "skin_lit")
        d.poly([[14, 19], [28, 19], [33, 27], [31, 39], [14, 40], [10, 28]], "ink")
        d.poly([[16, 20], [26, 20], [29, 27], [28, 35], [14, 35], [13, 27]], "orange")
        d.rect(15, 23, 18, 33, "peach")
        d.rect(21, 25, 24, 31, "white")
        d.rect(13, 36, 29, 42, "navy")
        d.line(14, 38, 28, 38, "white")
        d.rect(14, 39, 16, 42, "orange")
        d.rect(27, 39, 29, 42, "orange")
        # Release the ball instead of lengthening the forearm as it drops.
        d.poly(
            [
                [28, 21],
                [32, 21],
                [36, 27],
                [38, 30],
                [41, 30],
                [42, 34],
                [36, 35],
                [31, 30],
                [28, 26],
            ],
            "ink",
        )
        d.poly(
            [[29, 23], [31, 23], [33, 28], [37, 32], [40, 31], [40, 33], [36, 33], [32, 29]],
            "skin_lit",
        )
        d.rect(17, 14, 25, 21, "skin")
        d.rect(16, 7, 27, 16, "ink")
        d.rect(17, 8, 27, 15, "skin_lit")
        d.rect(15, 5, 25, 9, "hair")
        d.rect(14, 7, 18, 12, "hair")
        d.rect(24, 11, 25, 12, "ink")
        d.ball(40, by, 6)
        frames.append(tuple(d.ops))
    return PixelDrawing(width=48, height=64, palette=PALETTE, frames=tuple(frames), frame_ms=180)
