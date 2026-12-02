# Phase 9a: independent gallery-card packages

Cards now have a separate versioned package and builder. A card build never builds
or modifies a case-study reader, project scene or existing card directory. Final
visual design is deferred until the user's separate `cbertrand451.github.io`
project establishes a reference. The [pixel-art direction](pixel-art-direction.md)
and the supplied references remain the quality target.

The subsequent [collectible-card reference](design-references/05-collectible-cards.png)
clarifies the intended gallery format: upright pixel-art frames, large project
titles centered where the example's characters stand, and smaller descriptions
either in a bottom panel or directly below each card. Both placements should be
supported in the eventual design. The Phase 9a layouts below are functional
placeholders, not the final visual treatment; game stats/characters are not required.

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
  "contract": "gallery-card-layout-v1",
  "composition": "horizontal",
  "case_study_path": "/projects/example/"
}
```

Choose `poster` or `horizontal`. Pass `--layout PATH` to `build-card` or
`card-demo`, always with a new output directory. The destination is optional,
validated site-root-relative metadata for future website integration. Previews
display it as a proposed route rather than creating a broken link to an unbundled
reader. No existing website route or deployment is asserted.

## Contract and review boundary

The package contains `index.html`, `assets/styles.css`, `assets/title.svg`,
`card.json`, `layout.json`, `README.txt` and a manifest written last. Contracts are
`gallery-card-v1`, `gallery-card-layout-v1`, `gallery-card-preview-v1` and
`gallery-card-html-v1`. The card retains exact draft provenance. Its visible
summary uses only the draft's reviewed summary claims; source references,
unresolved questions and limitations remain available in an expandable disclosure.
Category remains unknown rather than inferred. Separate curated technology badges,
custom artwork binding and durable card design decisions are subsequent work.

All packages remain `unreviewed_design_preview`; content approval does not approve
card design or publication. Synthetic examples cannot claim content approval.
The existing case-study/scene design decisions grant no card approval.

Verification checks bounded allowlisted files, hashes, provenance consistency and
canonical rendering. It does not authenticate a standalone package against the
task database or authorize publication. The server serves an immutable verified
snapshot on loopback with restrictive headers; extra files are not served.
Existing output directories are refused, including manually edited packages.
Publishing, in-place updates and conflict reconciliation remain Phase 10 work.

## Validation

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_cards.py -q
$env:PORTFOLIO_BROWSER_TESTS = '1'
.\.venv\Scripts\python.exe -m pytest tests/test_frontend_browser.py -k gallery_card -q
```

The browser checks require the existing optional Playwright/Chromium setup. They
exercise both compositions at mobile and desktop sizes, title loading, overflow,
skip navigation and keyboard disclosure. Automated checks do not approve visual
quality. The ordinary suite covers local/shared approval gates, independent
outputs, read-only builds, escaping, manifest integrity and immutable previews.
