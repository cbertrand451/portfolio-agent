---
name: pixel-art-worldbuilding
description: Compose layered, responsive pixel-art environments around reviewed GitHub project content and navigation, creating explorable portfolio websites without required game mechanics.
---

# Pixel art worldbuilding

Read [the package workflow](../../../docs/pixel-capabilities.md), the project brief,
scoped visual memory and the approved source content. The repository generates
portable static subpages for the existing portfolio; the homepage and publishing
remain separate workflows.

Plan a scene with background architecture/landscape, midground functional objects,
foreground detail and a focal lighting treatment. Use negative space and scale to
frame readable content. Make objects relevant to the project without implying that
a visual metaphor is verified software architecture. Avoid recycling the same room
for every project. Use mature, cozy nostalgia as the current direction, not stock
game HUDs, avatars, scores, movement controls or content hidden behind puzzles.

Start from `pixel-world-template` for a working original recipe, then author the
project's own layers, palette, geometry and interactions. This example is a study,
not an approved aesthetic or detail ceiling. `PixelWorld` allows different canvas
sizes and bounded ordered layers. Use generated drawings or exact preserved PNG
artwork IDs; keep source attribution and permission declarations.

Build synthetic studies with `project-scene-demo --world FILE`; build real pages
with `build-project-scene TASK_ID --world FILE` after content approval. Bind manual
art through the existing artwork library. Existing `--binding-file` ties custom
hotspots to exact art and approved draft revisions. Never overwrite user artwork
or edit a hashed output directory. Rebuild into a fresh output path.

Check narrow mobile layouts, title/body legibility, focus indicators, layer seams,
hotspot alignment, motion alternatives and reader navigation. Integer display
scales are preferred; narrow screens may fit within the available width using
nearest-neighbor rendering. Keep useful content outside the art in semantic HTML.
Use `pixel-art-review` before proposing design acceptance. Publication still needs
the existing exact-package design approval and explicit publication authorization.
