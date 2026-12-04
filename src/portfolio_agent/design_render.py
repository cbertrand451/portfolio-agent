"""Canonical, portable, unpublished design drafts. Model output is data, never HTML/code."""

# ruff: noqa: E501 -- HTML templates are kept as complete markup fragments.

import base64
import hashlib
import html
import json
import re
import struct
import zlib
from importlib.resources import files
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from .analysis import _linked
from .autodesign_models import DesignDraft, contrast
from .evidence import json_object
from .pages import PageError, _bounded_file, _safe_directory
from .pixel_drawing import render_drawing
from .pixel_letters import GLYPHS
from .preview_server import TYPES, snapshot_server

MAX_DESIGN_BYTES = 8 * 1024 * 1024


def resource(name):
    return files("portfolio_agent").joinpath("page_assets/" + name).read_bytes()


def design_png(drawing):
    """Fixed PNG encoding: identical pixels survive differing system zlib compressors."""
    from PIL import Image

    with Image.open(BytesIO(render_drawing(drawing))) as image:
        raw = image.convert("RGBA").tobytes()
        width, height = image.size
    stride = width * 4
    scanlines = b"".join(b"\0" + raw[y * stride : (y + 1) * stride] for y in range(height))
    # Explicit uncompressed DEFLATE blocks avoid platform/version compressor choices.
    blocks = []
    for start in range(0, len(scanlines), 65535):
        block = scanlines[start : start + 65535]
        final = start + len(block) == len(scanlines)
        blocks.append(
            bytes([int(final)]) + struct.pack("<HH", len(block), len(block) ^ 65535) + block
        )
    encoded = b"\x78\x01" + b"".join(blocks) + struct.pack(">I", zlib.adler32(scanlines))

    def chunk(kind, value):
        return (
            struct.pack(">I", len(value))
            + kind
            + value
            + struct.pack(">I", zlib.crc32(kind + value))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", encoded)
        + chunk(b"IEND", b"")
    )


def design_csp():
    digest = base64.b64encode(hashlib.sha256(resource("design.js")).digest()).decode()
    return (
        "default-src 'none'; img-src 'self'; font-src 'self'; style-src 'self'; "
        f"script-src 'sha256-{digest}'; connect-src 'none'; base-uri 'none'; "
        "form-action 'none'; object-src 'none'"
    )


def title_svg(title, palette):
    words = re.sub("[^A-Z0-9 ]", " ", title.upper()).split()
    rows = [""]
    for word in words:
        for offset in range(0, len(word), 18):
            part = word[offset : offset + 18]
            if len(rows[-1]) + len(part) + 1 > 18:
                rows.append("")
            rows[-1] = f"{rows[-1]} {part}".strip()
    rows = rows[:5]
    width = max(60, max(map(len, rows), default=1) * 8 + 8)
    height = len(rows) * 12 + 6
    pixels = []
    for row, text in enumerate(rows):
        left = (width - len(text) * 8) // 2
        for col, char in enumerate(text):
            if char == " ":
                continue
            for y, bits in enumerate(GLYPHS.get(char, GLYPHS["A"]).split("/")):
                for x, bit in enumerate(bits):
                    if bit == "1":
                        pixels.append((left + col * 8 + x, 3 + row * 12 + y))
    rects = []
    for dx, dy, color in ((2, 3, palette.shadow), (1, 2, palette.accent), (0, 0, palette.ink)):
        rects.extend(
            f'<rect x="{x + dx}" y="{y + dy}" width="1" height="1" fill="{color}"/>'
            for x, y in pixels
        )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        'shape-rendering="crispEdges">' + "".join(rects) + "</svg>"
    ).encode()


def payloads_for(draft):
    e = html.escape
    plan = draft.plan
    context = draft.request.context
    source = f"https://github.com/{context.repository}"
    source_ref = "/blob/" + context.commit_sha + "/" if context.commit_sha else "/blob/HEAD/"
    chapters = []
    for index, chapter in enumerate(plan.chapters, 1):
        links = " · ".join(
            f'<a href="{source + source_ref + quote(path, safe="/")}">{e(path)}</a>'
            for path in chapter.evidence_paths
        )
        notes = f"<details><summary>Look behind this chapter</summary><p>{links}</p></details>"
        if chapter.interaction == "reveal":
            notes = f'<button class="reveal" aria-expanded="false" aria-controls="note-{chapter.key}">Look closer +</button><div class="note" id="note-{chapter.key}" hidden><p>Source material for this part of the story:</p><p>{links}</p></div>'
        chapters.append(
            f'<section class="chapter {chapter.interaction}" id="{chapter.key}">'
            f'<div class="chapter-copy"><p class="kicker">{index:02d}</p><h2>{e(chapter.title)}</h2>'
            f'<p>{e(chapter.text)}</p>{notes}</div><figure><img class="chapter-art" '
            f'src="assets/{chapter.key}.png" width="320" height="200" alt="{e(chapter.art_direction, quote=True)}">'
            f"<figcaption>{e(chapter.title)}</figcaption></figure></section>"
        )
    integrity = (
        "sha256-" + base64.b64encode(hashlib.sha256(resource("design.js")).digest()).decode()
    )
    mock = draft.provider.kind == "mock"
    status = (
        "Synthetic test fixture" if mock else "Generated design draft · review before publishing"
    )
    document = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="{design_csp()}"><title>{e(plan.title)}</title><link rel="stylesheet" href="assets/design.css"><script src="assets/design.js" integrity="{integrity}" defer></script></head><body class="layout-{plan.layout}"><a class="skip" href="#story">Skip to story</a><div class="draft-note">{status}</div><button class="motion" aria-pressed="false">Pause motion</button><main><header class="hero"><div class="hero-scene"><img src="assets/hero.png" width="320" height="200" alt="{e(plan.hero_direction, quote=True)}"></div><div class="hero-copy"><p class="subject">{e(plan.subject)}</p><h1 class="sr">{e(plan.title)}</h1><img class="title-art" src="assets/title.svg" alt="" aria-hidden="true"><p class="byline">By {e(draft.author)}</p><a class="button" href="#story">Explore the story ↓</a></div></header><div class="entrance"><p>{e(plan.metaphor)}</p><a class="button" href="{source}">Explore the project ↗</a></div><div id="story" class="story">{"".join(chapters)}</div><footer><p>{e(context.repository)}</p><a href="{source}">View source ↗</a><a href="card.html">See the project card →</a><p class="fine">Writing and artwork are proposals awaiting review.</p></footer></main></body></html>'''
    card = f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(plan.title)} · card</title><link rel="stylesheet" href="assets/design.css"></head><body><a class="skip" href="#card">Skip to card</a><main class="card-page" id="card"><h1 class="sr">{e(plan.title)} project card</h1><a class="collectible" href="index.html"><img class="card-scene" src="assets/hero.png" alt=""><img class="card-title" src="assets/title.svg" alt="{e(plan.title, quote=True)}"><span>Explore the project ↗</span></a><p>{e(plan.chapters[0].text)}</p><p class="fine">{status}</p></main></body></html>'''
    colors = (
        ":root{"
        + "".join(f"--{name}:{color};" for name, color in plan.palette.model_dump().items())
        + "}\n"
    )
    foreground = max(
        (plan.palette.ink, plan.palette.background, plan.palette.shadow),
        key=lambda value: contrast(value, plan.palette.accent),
    )
    colors += f":root{{--accent-ink:{foreground};}}\n"
    result = {
        "index.html": document.encode(),
        "card.html": card.encode(),
        "design.json": draft.model_dump_json(indent=2).encode(),
        "assets/design.css": colors.encode() + resource("design.css"),
        "assets/design.js": resource("design.js"),
        "assets/title.svg": title_svg(plan.title, plan.palette),
        "assets/pixelify.ttf": resource("pixelify.ttf"),
        "assets/OFL.txt": resource("OFL.txt"),
    }
    result.update(
        {f"assets/{key}.png": design_png(drawing) for key, drawing in draft.drawings.items()}
    )
    return result


def write_design(draft, output):
    output = output.absolute()
    _safe_directory(output.parent, create=True)
    if output.exists():
        raise PageError("design_output_exists")
    payloads = payloads_for(draft)
    if sum(map(len, payloads.values())) > MAX_DESIGN_BYTES:
        raise PageError("design_package_too_large")
    receipt = {
        "contract": "project-design-preview-v1",
        "files": {path: hashlib.sha256(data).hexdigest() for path, data in payloads.items()},
        "csp": design_csp(),
        "content_review_required": True,
        "design_approved": False,
        "publication_authorized": False,
    }
    payloads["receipt.json"] = (json.dumps(receipt, indent=2) + "\n").encode()
    output.mkdir()
    (output / "assets").mkdir()
    for name, data in payloads.items():
        with (output / name).open("xb") as stream:
            stream.write(data)
    return receipt


def read_design(directory):
    directory = directory.absolute()
    _safe_directory(directory)
    try:
        draft = DesignDraft.model_validate_json(
            _bounded_file(directory / "design.json", MAX_DESIGN_BYTES)
        )
        expected = payloads_for(draft)
        receipt = json.loads(
            _bounded_file(directory / "receipt.json", 65536), object_pairs_hook=json_object
        )
        wanted = {
            "contract": "project-design-preview-v1",
            "files": {name: hashlib.sha256(data).hexdigest() for name, data in expected.items()},
            "csp": design_csp(),
            "content_review_required": True,
            "design_approved": False,
            "publication_authorized": False,
        }
        if receipt != wanted:
            raise PageError("design_receipt_mismatch")
        allowed = {*expected, "receipt.json"}
        actual = {
            p.relative_to(directory).as_posix() for p in directory.rglob("*") if not p.is_dir()
        }
        if any(_linked(path.lstat()) for path in directory.rglob("*")):
            raise PageError("design_linked_path")
        if actual != allowed or sum(map(len, expected.values())) > MAX_DESIGN_BYTES:
            raise PageError("design_file_set_mismatch")
        for name, data in expected.items():
            if _bounded_file(directory / name, MAX_DESIGN_BYTES) != data:
                raise PageError("design_payload_mismatch")
        return draft, expected
    except (ValueError, UnicodeError, KeyError, TypeError):
        raise PageError("design_invalid_package") from None


def design_server(directory, port=0):
    _, payloads = read_design(Path(directory))
    TYPES[".ttf"] = "font/ttf"
    return snapshot_server(payloads, port, csp=design_csp())
