# Phase 9a–9c: independent gallery-card packages

Cards now have a separate versioned package and builder. A card build never builds
or modifies a case-study reader, project scene or existing card directory. Final
visual design is deferred until the user's separate `cbertrand451.github.io`
project establishes a reference. The [pixel-art direction](pixel-art-direction.md)
and the supplied references remain the quality target.

The production gallery belongs to `cbertrand451.github.io`. Its cards will link to
project subpages on that same website. Separate card/case-study packages describe
independent update scopes within the main site, not separate production hosts.

The subsequent [collectible-card reference](design-references/05-collectible-cards.png)
clarifies the intended gallery format: upright pixel-art frames, large project
titles centered where the example's characters stand, and smaller descriptions
either in a bottom panel or directly below each card. Phase 9b implements both
placements, centered title artwork and a replaceable frame. The final illustration
detail remains deferred; game stats/characters are not required.

## Offline preview

Run from the inner repository directory:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent card-demo --example python_cli --output .portfolio-agent/card-v1
.\.venv\Scripts\python.exe -m portfolio_agent verify-card .portfolio-agent/card-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-card .portfolio-agent/card-v1
```

Open `http://127.0.0.1:8770/`; stop with Ctrl+C. The default title illustration is
provisional original pixel lettering, not the final detailed hero design. The
demo is synthetic and creates no state or approvals. These standalone commands
reject `--state` and `--shared`.

## Build from reviewed content

Use a completed generation task whose frozen targets include `card` and whose
exact saved draft has explicit content approval:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 build-card GENERATION_TASK_ID --output .portfolio-agent/reviewed-card-v1
```

`--shared` uses the existing configured shared state/artifact backend instead.
Building reads authoritative task/artifact data without changing queue state,
approval receipts or shared revisions. Case-study-only drafts cannot build cards;
card-only drafts cannot build case studies. Both-target drafts can feed separate
builders without coupling their output directories.

## Editable composition and integration metadata

Copy the generated `layout.json` outside the package, then edit it:

```json
{
  "contract": "gallery-card-layout-v2",
  "composition": "collectible",
  "description_placement": "below",
  "technology_limit": 4,
  "case_study_path": "/projects/example/"
}
```

Choose `bottom` or `below` for the description. Pass `--layout PATH` to `build-card` or
`card-demo`, always with a new output directory. The destination is optional,
validated site-root-relative metadata for future website integration. Previews
display it as a proposed route rather than creating a broken link to an unbundled
reader. No existing website route or deployment is asserted. Older v1 layouts
(`poster`/`horizontal`) and packages remain readable/buildable for compatibility;
new builds default to the collectible layout.

## Preserved artwork and source indicators

Use existing `artwork-import` commands to add original PNG/JPEG artwork to a
versioned library, with the same project identity as the draft. Select assets
explicitly with `--asset-library PATH --title-asset KEY --scene-asset KEY` on
`build-card` or `card-demo`; `--reference-assets KEY ...` preserves additional
references. Both title and background are optional. Backgrounds support portrait
images within the library's existing limits and are fitted without cropping.
Card selections do not implicitly adopt scene-library defaults.

Selected bytes, attribution, record identities and transitive references are
bundled and verified. Originals and earlier revisions remain intact. A new
library revision affects only explicitly rebuilt packages; it does not alter
an approved card. Selecting artwork does not approve it globally.

Technology indicators project only facts already selected in the reviewed draft:
language file hints and declared dependencies. They are labeled accordingly and
retain evidence in the disclosure. They do not infer runtime use or silently add
unapproved analysis facts. `technology_limit` ranges from 0 to 6. Category remains
unknown until suitable reviewed evidence/context exists.

## Contract and review boundary

The package contains `index.html`, `assets/styles.css`, `assets/title.svg`,
`card.json`, `layout.json`, `artwork.json`, `README.txt`, optional selected images
and a manifest written last. Current contracts are `gallery-card-v1`,
`gallery-card-layout-v2`, `gallery-card-preview-v2`, `gallery-card-html-v2` and
`gallery-card-artwork-v1`. The card retains exact draft provenance. Its visible
summary uses only the draft's reviewed summary claims; source references,
unresolved questions and limitations remain available in an expandable disclosure.
The initial v1 rendering source remains preserved for older packages.

All packages remain `unreviewed_design_preview`; content approval does not approve
card design or publication. Synthetic examples cannot claim content approval.
The existing case-study/scene design decisions grant no card approval. Phase 9c
adds [independent card review](card-review.md), using real Chromium evidence and
durable local/shared decisions. Package files remain immutable previews; the
separate database receipt records approval or rejection.

Verification checks bounded allowlisted files, hashes, provenance consistency and
canonical rendering. It does not authenticate a standalone package against the
task database or authorize publication. The server serves an immutable verified
snapshot on loopback with restrictive headers; extra files are not served.
Existing output directories are refused, including manually edited packages.
Publishing, in-place updates and conflict reconciliation remain Phase 10 work.

## Validation

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_card_reviews.py tests/test_cards.py -q
$env:PORTFOLIO_BROWSER_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest tests/test_frontend_browser.py -k 'collectible or gallery_card' -q
```

The browser checks require the existing optional Playwright/Chromium setup. They
exercise both compositions at mobile and desktop sizes, title loading, overflow,
skip navigation and keyboard disclosure. Automated checks do not approve visual
quality. The ordinary suite covers local/shared approval gates, independent
outputs, read-only builds, escaping, manifest integrity and immutable previews.
