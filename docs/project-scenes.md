# Phase 8c: project art direction and interactions

Project scenes combine a pixel-art hero, evidence-bound visual proposal, source
notes and a complete case-study reader. Real builds require a completed,
content-approved generation task with `case_study` scope. The builder independently
revalidates that task/artifact through the existing case-study build path and
does not change task state, artwork selections, design receipts or publication.

Major titles remain pixel-art lettering; descriptions and subheaders use normal
fonts. The shared palette, grid and original geometry preserve the workshop's world
while giving the supported compositions different artwork and reading arrangements.

## Try the examples

Run from the inner `portfolio-agent` repository folder:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent project-scene-demo --example python_cli --output .portfolio-agent/terminal-project-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-project-scene .portfolio-agent/terminal-project-v1
```

Open `http://127.0.0.1:8769/` and stop the server with Ctrl+C. Use another new output
directory with `--example node_service` or `--example injection_notebook` to try the
other compositions. Synthetic examples are clearly labeled and grant no approvals.
They require no GitHub credentials or AI service.

The proposal uses selected, grounded facts rather than the repository name:

| Evidence present in the reviewed draft | Proposed composition | Interaction |
| --- | --- | --- |
| Notebook citations | Notebook desk | Inspect notebook source notes |
| Dockerfile citations | Configuration shelf | Inspect container declarations |
| Declared entry points | Terminal station | Inspect declared interfaces |
| Other/limited selected facts | General source studio | Inspect available source notes or open questions |

The precedence is notebook, Dockerfile, entry point, then general studio. This is
a deterministic visual-metaphor policy, not a project-category classifier. A
Dockerfile does not prove deployment or runtime architecture; stored notebook
outputs do not establish results. Purpose, verified relationships and impact stay
open questions until appropriate human context/evidence is reviewed.

Each illustration has a keyboard-accessible source hotspot, regular link
alternatives, expandable citations, original clarification questions and a working
link to the bundled reader. Notebook source notes use a different arrangement;
configuration notes and rationale have another reading order. The art differs in
geometry/composition, beyond changing colors.

## Build from approved project content

Complete the [generation content-review workflow](generation-jobs.md), including
the `run` after `approve-content`, then use the same state and compatible runtime:

```powershell
$generationState = ".portfolio-agent/analysis-job-demo/state.sqlite3"
$generationTaskId = "COMPLETED_GENERATION_TASK_ID"
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState build-project-scene $generationTaskId --output .portfolio-agent/project-scene-v1
.\.venv\Scripts\python.exe -m portfolio_agent verify-project-scene .portfolio-agent/project-scene-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-project-scene .portfolio-agent/project-scene-v1
```

Use `--config CONFIG --shared` instead of `--state` for the existing private
shared database/artifact backend. This is a read-only operation there as well.
Queued, awaiting-review, incomplete, corrupt, incompatible or card-only jobs fail.
The real source identity comes from the frozen task/draft, not a user-supplied
repository label or standalone analysis file. No new inference is requested.

`project.json` preserves the complete page source, generation identity and original
approved-draft digest. `direction.json` records its exact canonical content hash,
proposed composition, rationale, typography rules and selected fact IDs. The
`reader/` directory keeps the original built case-study package and its manifest.
The root package verifies that reader content matches its source record.

## Preserve selected artwork

Both build commands accept the [artwork-library options](artwork.md):
`--asset-library PATH`, `--title-asset KEY_OR_ID`, `--scene-asset KEY_OR_ID` and
`--reference-assets KEY_OR_ID ...`. Assets must match the source draft's repository
identity. For synthetic examples, these are `benchmark/python_cli`,
`benchmark/node_service` and `benchmark/injection_notebook`.

Manual artwork keeps selection priority. Existing originals/revisions are never
rewritten. Previews freeze the selected bytes, attribution and references in
`artwork.json`. A custom title uses its supplied alternative text as the semantic
heading. Arbitrary custom scene images use normal link navigation unless an exact
binding specification is supplied; object locations are never guessed.

## Bind custom objects to content

First build a project preview with a selected custom scene asset. Then print its
binding template:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent project-bindings-template .portfolio-agent/project-scene-v1 | Set-Content -Encoding utf8 .portfolio-agent/project-bindings.json
```

Keep the `scene_asset_id` and `draft_content_sha256` unchanged. The empty `hotspots`
list deliberately requires editing before it can be used. Add one to four entries,
using the original 320×200 canvas coordinates. For example:

```json
{
  "key": "primary",
  "target": "reader",
  "x": 40,
  "y": 40,
  "width": 60,
  "height": 40,
  "fact_ids": []
}
```

Keys are `primary`, `secondary`, `tertiary` or `quaternary`. Targets are `reader`,
`questions` or `facts`. Fact targets require one to ten distinct fact IDs from the
source draft; other targets have no fact IDs. Labels/URLs derive from these known
targets, rather than accepting arbitrary actions. Coordinates must be integral,
inside the canvas, at least 24×24, distinct and nonoverlapping.

Pass `--binding-file .portfolio-agent/project-bindings.json` when building a new
output directory. Changed artwork IDs, changed content hashes, unknown facts,
invalid geometry or duplicate JSON keys fail before output is created. All
bindings remain proposed; matching identity and passing browser tests do not
replace human visual review of what an object represents.

## Package and frontend validation

The package uses `pixel-project-preview-v1`, `pixel-project-scene-v1`,
`pixel-project-direction-v1` and optional `pixel-project-bindings-v1` contracts.
It has 16 files by default, plus selected images/references, within 8 MiB. Fixed
file names and hash-derived artwork paths form the only allowed server paths.
The builder refuses existing output directories and writes the manifest last.
The loopback preview serves a verified immutable snapshot with the existing
restrictive CSP, Host-header and content-type protections.

`verify-project-scene` checks file consistency and cross-record identity, not
independent approval authenticity. As with earlier previews, self-edited hashes
cannot supply authoritative content, artwork, design or publication decisions.
[Phase 8d scene visual review](scene-review.md) supplies separate authoritative
decisions. The Phase 7c case-study design commands do not approve scene packages.

With the optional Playwright setup:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent validate-project-scene .portfolio-agent/project-scene-v1 --output .portfolio-agent/project-scene-checks-v1
```

Checks cover mobile/desktop art scaling, loaded images, horizontal overflow,
keyboard hotspots and skip link, native source disclosures and actual reader
navigation. Requests are limited to the owned package; cited GitHub links are not
clicked. Success writes `validation.json`, `390.png` and `1280.png`, with package
and screenshot hashes under `pixel-project-frontend-validation-v1`.

CI runs scope/source/preservation tests on Python 3.11/3.12/3.13. Its Chromium job
validates the three compositions and a custom-art reader hotspot, then includes
project previews and screenshot evidence in the existing frontend artifact.
Durable scene visual review is implemented in Phase 8d; publication and independent
gallery cards retain their later phases.
