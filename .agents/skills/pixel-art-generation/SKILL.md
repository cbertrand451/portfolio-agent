---
name: pixel-art-generation
description: Create or revise original transparent pixel-art PNGs, sprite sheets and background layers using bounded declarative recipes for portfolio websites.
---

# Pixel art generation

Read [the operating guide and recipe schema](../../../docs/pixel-capabilities.md).
Read the current project brief and export its visual memory. Choose a real grid,
named palette, silhouettes, material ramps and consistent light before adding detail.

The free default is `PixelDrawing`: rectangle, line, ellipse and polygon operations
in JSON, rendered with Pillow. No generated Python/Lua is executed. Use
`artwork-generate --recipe FILE` with project, key, role and prompt to preserve
the complete request and immutable PNG in the existing library. This renderer
executes the authored recipe; it does not interpret prose or reference pixels.
An agent must design and revise the recipe to match the brief.

Draw major masses, inspect 1x/nearest-neighbor enlarged output, then refine shadow
planes, highlights, edges and selected material texture. Deliberate pixel clusters
matter more than shape count. Avoid tracing restricted reference sprites or merely
pixelating a smooth image. Keep original editable JSON beside exported art.

PNG backgrounds start transparent. Draw a background explicitly only when wanted.
Multiple frames export one horizontal atlas; retain frame dimensions, count and
timing with it. Keep frame anchors consistent to avoid animation jitter. Put large
environment elements into separate world layers, with transparency around objects.

Import user art byte-for-byte with `artwork-import`. Replacements require its
current record ID; create a new key for agent alternatives. World layers may bind
an exact PNG artwork ID, including user-authored sprite sheets. Do not infer that
generated art is accepted or that declared licensing has been independently verified.

Inspect outputs for opacity, stray pixels, palette use, readable silhouettes,
seams, duplicated frames and mobile clarity. Continue through `pixel-art-review`.
For optional tools read [the upstream evaluation](../../../docs/pixel-tool-evaluation.md).
Do not install Aseprite/MCP, Astra, NumPy/SciPy or paid generation by default.
If an optional provider is unavailable, continue with the declarative renderer
and report the quality limit honestly; do not label mock output as finished art.
