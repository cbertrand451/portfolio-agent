# Pixel-art capabilities

The five skills in `.agents/skills/` guide new Codex sessions. The runtime extends
the Python agent; it does not install third-party skills, enable MCP servers,
execute drawing programs, contact image APIs, or publish sites. Pillow and Python
Playwright are the existing optional dependencies. No new runtime dependency is added.

## First local world

Run from this repository directory with Python 3.11+ and `.[artwork,frontend]`.
Existing developer environments already include Pillow. For a fresh environment:

```sh
python -m pip install -e '.[dev,frontend]'
python -m playwright install --with-deps --only-shell chromium
```

Use fresh output directories; builders never overwrite packages. On Windows,
replace `python` with `.\.venv\Scripts\python.exe` as needed.

```sh
python -m portfolio_agent pixel-world-template > .portfolio-agent/world.json
python -m portfolio_agent project-scene-demo --world .portfolio-agent/world.json --output .portfolio-agent/world-v1
python -m portfolio_agent preview-project-scene .portfolio-agent/world-v1
python -m portfolio_agent validate-project-scene .portfolio-agent/world-v1 --output .portfolio-agent/world-checks-v1
```

Open the preview URL printed by the CLI; stop with Ctrl+C. The original example
is an evening study with separate architecture, furniture, objects, lamp and
steam layers. Hover/focus animates steam; the lighting button selects an atlas
frame; pointer tracking creates small foreground displacement; seeded canvas dust
provides atmosphere. Keyboard, touch, pause and reduced-motion paths are supported.
This is an editable reference study, not approved final portfolio art.

Real builds use `build-project-scene TASK_ID --world WORLD.json --output NEW_PATH`
with the existing state/artifact setup and a completed content-approved task.
Existing scene design review, draft PR and publication workflows accept the new
packages through the same source-bound gates. No autonomous generation creates a
content/design approval or publication authorization.

## Drawing and world recipes

`pixel-drawing-v1` is declarative JSON. It supports named palettes, transparent
RGBA output, rectangles, lines, ellipses and polygons with integer coordinates.
Each frame lists drawing operations in painter order; each point is `[x,y]`.
No antialiasing, resampling, Python, Lua, shell commands or URLs are evaluated.

```json
{
  "contract": "pixel-drawing-v1",
  "width": 16,
  "height": 16,
  "palette": {"wood": "#956447", "light": "#edbb6e"},
  "frames": [
    [{"kind": "rectangle", "points": [[4,4],[11,11]], "color": "wood"}],
    [{"kind": "rectangle", "points": [[4,4],[11,11]], "color": "light"}]
  ],
  "frame_ms": 240
}
```

Save as a recipe and generate into the existing immutable artwork library:

```sh
python -m portfolio_agent artwork-generate --library visual-library/artwork --project OWNER/REPO --key lamp-proposal --role reference --prompt "Original amber lamp" --recipe lamp.json
```

The renderer stores the frozen recipe, prompt, references and optional existing
`--style-brief FILE`. Provider identity is `procedural-pixel-v1`; the old mock
remains the default without `--recipe`. The renderer does not interpret prompts
or reference pixels: the agent designs the recipe. Generated assets remain
unreviewed. Use a new key for alternatives; replacement requires the current ID.

Canvas edges are at most 512 pixels; horizontal sheets are at most 2048 pixels
wide; at most 16 frames and 8192 operations per drawing. Imports still obey the
existing 1 MiB / 2048-pixel limits. Stored artwork requests are at most 24 KiB,
so divide complex scenes into layers. Existing `artwork-import` preserves user
PNG/JPEG bytes. Sprite sheets use PNG with transparency and separate metadata;
animated GIF/APNG imports remain unsupported.

`pixel-world-v1` has width/height, a mood/alternative description, seed, particle
budget, optional visual-memory `reference_revision`, and up to twelve ordered
layers. The template prints a complete valid example. A layer has:

- `key`, `x`, `y`, `width`, `height`: bounded canvas geometry.
- Exactly one of `drawing` or `asset_id`: a recipe or exact preserved PNG revision.
- `frames`, `frame_ms`: horizontal atlas metadata, checked against recipe/image size.
- `behavior`: `still`, `hover`, `ambient` or `toggle`.
- `parallax`: integer displacement budget from 0 to 4.

For imported art supply `--asset-library visual-library/artwork`. Its records
must match the project; the builder copies and freezes the exact revision and
its attribution. Reference IDs are resolved through the existing artwork rules.
Layer frames cannot extend beyond the world. The example canvas is 320x200;
other bounded sizes are supported. Integer 1x/2x/3x scales are used where they fit,
with responsive fitting for narrower screens. All background images use
nearest-neighbor rendering. Body text remains ordinary readable HTML.

World layer metadata describes the actual visible art. Existing source hotspots
use normalized 320x200 geometry; inspect their alignment for every new composition.
`--binding-file` still binds custom-hero hotspots to exact asset/draft IDs. Useful
links remain available outside the illustration. No game mechanics are required.

## Persistent visual memory

`visual-library/catalog.json` is a versioned, append-only decision history with
optimistic revision checks and an exclusive write lock. Original artwork belongs
in `visual-library/artwork`, the existing content-addressed artwork store. The
seed catalog indexes the existing supplied reference images by source path and
SHA-256; those images remain inspiration-only and unreviewed in this catalog.
It also contains original animation examples, palette and current design guidance.
No historical user-created art is invented or labelled approved.

```sh
python -m portfolio_agent visual-memory-list --library visual-library
python -m portfolio_agent visual-memory-brief --library visual-library --project OWNER/REPO
```

For another library use `visual-memory-init --library NEW_DIRECTORY`. New entries
are JSON objects with `key`, `kind`, `description`, optional `project`, `tags`,
`colors`, `asset_ids`, `source`/`source_sha256`, `permission`, `status` and
`decision_note`. Kinds are artwork, palette, animation, rule and feedback.
Omit `project` for global scope. Source URLs/paths are provenance only; never fetched
or executed. Asset IDs are verified against the library's `artwork` subdirectory.

```sh
python -m portfolio_agent visual-memory-add --library visual-library --file entry.json --revision CURRENT_REVISION
```

Agent proposals must be `unreviewed`. After an explicit user choice, the trusted
CLI can record `accepted` or `rejected` with `--record-user-decision` and a note.
Do not use this switch to turn an autonomous review into user approval. A new
record supersedes its scoped key without deleting history. Scoped items override
global items with the same key; rejections remain visible as avoid rules.
`permission=inspiration_only` is independent of acceptance. Production use needs
accurate permission/attribution declarations and the usual package approvals.

Existing `record-feedback`, `feedback-history` and `style-brief` continue to hold
scoped user preferences in local/shared state. Read both sources; explicit newer
user feedback overrides baseline defaults. Freeze the reference catalog revision
in the world and the applicable style brief in generated artwork requests.

## Evidence, evaluation and refinement

`validate-project-scene` preserves legacy validation and adds real v2 world
checks. It captures `390.png`, `1280.png` and reduced/lit/paused state images at
both widths. Reports include package/screenshot hashes, Chromium version, viewport
sizes and seeds. It tests lighting via keyboard/touch, hover/focus behavior,
pointer response, moving/stopped canvas, reader links and blocked network requests.
All output images and their hashes are verified before an evaluation is recorded.

```sh
python -m portfolio_agent pixel-evaluation-template .portfolio-agent/world-v1 --checks .portfolio-agent/world-checks-v1 > .portfolio-agent/evaluation.json
```

Open **all** images named by the template before filling `inspection_statement`.
Set `disposition` to `revise`, `ready_for_human_review`, or `blocked`. Findings
contain `criterion`, concrete `observation`, and `proposed_change`. Criteria:
pixels, palette, lighting, composition, typography, motion, accessibility,
responsive and provenance. Revising/blocked evaluations require findings.
No numerical aesthetic score is fabricated by the renderer.

```sh
python -m portfolio_agent pixel-evaluate .portfolio-agent/world-v1 --checks .portfolio-agent/world-checks-v1 --file .portfolio-agent/evaluation.json --output .portfolio-agent/evaluation-receipt-v1.json
python -m portfolio_agent pixel-refine --evaluation .portfolio-agent/evaluation-receipt-v1.json --world .portfolio-agent/world-v2.json --output .portfolio-agent/round2
```

Refinement requires a changed world recipe and a prior `revise` evaluation. It
preserves the verified reader/source, builds a fresh package, runs Playwright,
and saves `run.json` plus `evaluation-template.json`. If the prior package used
preserved artwork, supply its original `--asset-library`. Failed browser validation
leaves no successful report. Inspect the new images, complete the new evaluation,
then record it with `--previous PREVIOUS_RECEIPT`. Receipts carry their preceding
evaluations; each lineage is capped at three evaluated rounds. Stop sooner for a
blocker or a user taste decision. Refinement never inherits design approval.

Screenshots of stopped states support comparisons; arbitrary live animation frames
are not portable pixel baselines. Compare like browser/platform/state/seed captures.
Visual review still assesses deliberate clusters, materials, lighting, depth,
title craft, mobile readability and whether motion is suitably restrained.

## Security, compatibility and CI

Legacy readers/scenes keep their original CSP and manifest contracts. V2 project
packages add `world.json`, generated layer PNGs and one canonical JS file. It has
no network/storage/eval features. CSP authorizes its exact hash and SRI verifies
the external file; no `unsafe-inline`, `unsafe-eval`, or general script origin is
enabled. The loopback server serves only verified manifest payloads, including
the JS MIME type. Canonical runtime/layer verification rejects rehashed substitutions.
The script is also included in installed wheels. Builds and changes require new
packages; changing the installed runtime requires rebuilding interactive packages.

CI runs unit checks and headless Chromium with no credentials or paid services.
The frontend artifact contains the world package, state screenshots and validation;
installed-wheel qualification separately exercises the world runtime/resources.
For local browser regression checks:

```sh
PORTFOLIO_BROWSER_TESTS=1 python -m pytest tests/test_frontend_browser.py tests/test_pixel_world.py
```

PowerShell uses `$env:PORTFOLIO_BROWSER_TESTS = '1'` before the pytest command.
No global skill installation is needed. Skills are repository resources, not wheel
package data: open this repository for Codex discovery; wheels contain runtime code.
Optional upstream engines require the qualification described in
[the source evaluation](pixel-tool-evaluation.md), not an implicit installation.
