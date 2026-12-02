# Phase 8a: the pixel-world foundation

Design 1 starts with an original, quiet workshop: a night window, a warm desk,
books, a plant and a computer. This is an unpublished scene study using synthetic
case studies. It establishes the shared visual and interaction foundation; it is
not an approved personal homepage, gallery-card package or deployed portfolio.
The pegboard backup remains separate and unchanged.

## Try the workshop

Run from the inner `portfolio-agent` repository folder:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent scene-demo --output .portfolio-agent/workshop-v1
.\.venv\Scripts\python.exe -m portfolio_agent verify-scene .portfolio-agent/workshop-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-scene .portfolio-agent/workshop-v1
```

Open `http://127.0.0.1:8768/`. The computer links to the case-study list, the
bookshelf links to the field notes, and the desk-lamp checkbox toggles a stepped
light overlay. All three case-study links open working, bundled examples. Plain
text links provide alternatives to scene hotspots. Tab/Enter activate links and
Space toggles the focused checkbox. Field notes use native expandable disclosures.
No scripts, external fonts, downloaded artwork, AI or credentials are required.

Stop the server with Ctrl+C. Choose a new output directory for each build. All
scene commands are standalone and reject `--state` and `--shared`; they never
advance jobs or record approvals. `verify-scene` checks file consistency, not
authenticity or approval.

## Shared style specification

The reusable source models live in `scenes.py`, with original geometry in
`scene_art.py`, page composition in `page_assets/workshop.html` and shared CSS in
`page_assets/scene.css`. The generated package exports the following contracts:

| File | Contract and role |
| --- | --- |
| `tokens.json` | `pixel-world-tokens-v1`: palette, canvas, display scales, outlines, light/shadow, type and motion rules |
| `scene.json` | `pixel-scene-v1`: composition, ordered layers and bounded navigation hotspots |
| `art-direction.json` | `pixel-art-direction-v1`: proposed art direction, original geometry source, empty reference list and manual-art preservation policy |
| `manifest.json` | `pixel-scene-preview-v1`: exact allowlisted files, sizes, hashes and unreviewed scene status |

The initial palette uses deep blue/charcoal, warm wood and amber, paper, muted sage
and teal. All palette inputs are validated six-digit hex colors. The art uses a
320 × 200 coordinate grid, integer geometry, sparse texture and crisp edges.
Native, 2× and 3× presentation sizes keep the scene at 320, 640 or 960 pixels wide
at supported breakpoints. Typography remains normal readable web text, with a
16px body minimum and selective serif headings. The two-pixel outline baseline
allows thicker structural frames. Warm upper-left light and hard lower-right
shadows give future scenes a consistent direction.

SVG layer IDs are `architecture`, `furniture`, `objects` and `lighting`. Two
typed hotspots identify the computer and bookshelf in canvas coordinates, with
bounds and destination validation. Their CSS geometry derives from that data.
Links stay semantic HTML above the illustration, so the art is not the only route
through the page. There is no idle animation; reduced-motion preferences also
disable smooth scrolling. The lighting toggle is a native checkbox and CSS state.

The art is original code-native geometry, not copied game art or a generated raster
asset. No image-generation provider has been selected or called. Art direction is
explicitly `proposed`, not approved style memory. The preservation policy gives
user art priority and requires explicit authorization for replacement. Actual
custom-asset ingestion and reference management arrive in Phase 8b; this increment
does not accept or replace user artwork.

## Package and verification boundary

The package contains HTML, CSS, the studio SVG, three metadata files, a README,
a root manifest and three complete synthetic case-study packages: 26 files total,
bounded to 2 MiB. Every root manifest path must match the fixed allowlist. Nested
case-study manifests are independently verified as well. Relative asset and page
links make the output portable to static hosting, including future GitHub Pages
publication, without a build runtime or service.

The builder creates the output directory exclusively and writes the root manifest
last. It never overwrites an existing directory. Failed builds may leave incomplete
output; verification will reject it. Manually editing source files in a generated
package invalidates its hashes. Keep experiments in a separate copy or edit the
renderer source and build a new directory. Automatic edit reconciliation remains
Phase 10 work.

The loopback server uses the same immutable snapshot/Host-header/allowlist boundary
as case-study previews. SVG receives its proper image content type, and the scene
CSP allows only same-origin styles and images. Scripts and external services remain
blocked. The case-study reader keeps its existing stricter page policy. Extra files
on disk are not served. No project state, private artifacts or credentials are
included in the demo package.

## Browser checks and GitHub artifacts

With the optional Playwright setup from the [design-review guide](design-review.md):

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent validate-scene .portfolio-agent/workshop-v1 --output .portfolio-agent/workshop-checks-v1
```

This starts and stops its own headless Chromium and loopback server. It verifies
mobile/desktop integer scaling, loaded artwork, horizontal overflow, keyboard lamp
control, hotspot destinations, field-note disclosures, all three nested example
links and the keyboard skip link. Requests outside the verified package are blocked.
Successful validation writes `validation.json`, `390.png` and `1280.png`; the report
uses `pixel-scene-frontend-validation-v1` and includes the exact package hash and
screenshot hashes. Failure leaves no successful final report.

The existing dedicated frontend CI job runs the scene browser tests and saves a
workshop preview and evidence inside its `frontend-evidence-RUN_ID-ATTEMPT` artifact.
These include a test proving a broken lamp interaction fails. The ordinary unit
suite covers typed geometry, safe palette/text handling, source links, manual-file
preservation, partial writes, nested hashes and the snapshot server. Existing
case-study tests continue to run.

Passing QA is not design approval. Scene packages cannot enter the case-study
design approval path, and no scene approval or publication receipt is created.
The current content/design approvals remain intact and separate from this study.

## Remaining Phase 8 increments

- **8b:** reference registry, custom raster-asset import, provenance/licensing,
  manual-asset preservation and the replaceable image-generation interface.
- **8c:** project-specific art-direction specifications and reusable interactions,
  grounded in approved project content and reviewed visual metaphors.
- **8d:** scene visual-review integration, responsive/performance checks and explicit
  design decisions before any publication workflow.

Gallery cards and their independent lifecycle remain Phase 9; review branches,
publishing and preservation of manual edits remain Phase 10.
