# Phase 7c: frontend validation and durable design review

Design approval is a separate, explicit decision for the exact six-file preview
package. It does not change the generation task, approve author context, publish
files, create a PR or deploy a website. Content, design and publication remain
separate gates. This increment adds the design gate and automated browser evidence;
publication remains future work.

## Test a preview without AI

The ordinary agent and preview server need no browser dependency. To run automated
frontend checks locally, install the optional Playwright dependency and Chromium
from the inner `portfolio-agent` repository folder:

```powershell
.\.venv\Scripts\python.exe -m pip install -e '.[dev,frontend]'
.\.venv\Scripts\python.exe -m playwright install --only-shell chromium
.\.venv\Scripts\python.exe -m portfolio_agent case-study-demo --output .portfolio-agent/design-demo-v1
.\.venv\Scripts\python.exe -m portfolio_agent validate-case-study .portfolio-agent/design-demo-v1 --output .portfolio-agent/design-checks-v1
```

The validation command prints a report and writes `validation.json`, `390.png`
and `1280.png` into a new directory. Inspect both screenshots and try the page
using `preview-case-study`. Output directories are never replaced. Failed checks
may leave partial screenshots but do not write a successful final report.

The command starts and stops its own loopback server and browser. It checks:

- Static structure, required review sections, unique IDs, valid internal links,
  restrictive CSP and the packaged local stylesheet.
- Mobile (390 × 844) and desktop (1280 × 900) layout, horizontal overflow, base
  text size, nonzero content width and loaded styles.
- Section navigation, native evidence disclosures and the keyboard skip link.
- Unexpected page errors or requests beyond the page and stylesheet.

Requests are restricted to the owned loopback origin. Tests do not click GitHub
source links or execute repository code. Browser environment variables whose names
contain TOKEN, SECRET, PASSWORD or API_KEY are excluded. Browser checks are a
bounded frontend regression contract, not a full accessibility audit or a human
design decision. Screenshots contain the preview content.

See the official [Playwright browser setup guide](https://playwright.dev/python/docs/browsers)
for supported platforms and browser installation. On Linux CI the workflow uses
`playwright install --with-deps --only-shell chromium` to install system libraries.
No Ollama or other AI service is needed for this step.

## Prepare a real design review

Build a version-2 preview from a completed, approved generation task using the
[case-study guide](case-studies.md). Use the same task state, artifacts and compatible
analysis runtime when preparing its review:

```powershell
$generationState = ".portfolio-agent/analysis-job-demo/state.sqlite3"
$package = ".portfolio-agent/project-preview-v1"
$review = .\.venv\Scripts\python.exe -m portfolio_agent --state $generationState prepare-design-review $package --output .portfolio-agent/project-design-checks-v1 | ConvertFrom-Json
$review.package_sha256
$review.state
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState design-review $package
```

Preparation independently revalidates the completed generation task and exact
approved draft, case-study scope, current renderer output and packaged CSS. A
synthetic demo cannot be registered for approval. Rehashing edited HTML, CSS or
content does not grant approval: modified pages must be rebuilt from the supported
renderer/content workflow. Version-1 packages remain previewable but must be
rebuilt before entering this new review workflow.

Preparation runs the real browser checks itself. It does not accept a supplied
report as proof of passing validation. Only a successful report is registered,
with screenshot hashes, browser version, source identity, context review state
and a portable SHA-256 digest of all six package files, including the manifest.
Changing any package file creates a different review identity. The package must
remain unchanged throughout validation. Repeated preparation of an already
registered package returns its existing record and preserves any decision.

## Decide after inspection

After inspecting the exact preview and both screenshots, explicitly approve its
design or reject it, copying the returned digest:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState approve-design $package --package-sha256 $review.package_sha256

# Alternative, while the design review is still pending:
# .\.venv\Scripts\python.exe -m portfolio_agent --state $generationState reject-design $package --package-sha256 $review.package_sha256
```

The transitions are `awaiting_design_review → approved` or `→ rejected`. A repeated
or conflicting decision fails without adding another audit entry. A changed
package cannot use the old digest or inherit its decision. To revise a rejected
design, build a different package and prepare a new review. Source and content
approval are revalidated again when deciding.

These are trusted local CLI decisions. GitHub Issue authorization and design
command intake are not wired into this increment. Author-context notes remain
`awaiting_review` even if the design is approved. `publication_authorized` remains
false in every record. The immutable page itself continues to say design review
is pending; the separate database receipt is authoritative, rather than rewriting
the package being approved.

## Storage and GitHub operation

Use `--config CONFIG --shared` instead of `--state` for the existing private
GitHub-backed database. Preparing a review explicitly adds the version-1
`design_schema`, `design_reviews` and `design_audit` table family. Task snapshot
version 3 and earlier application tables are unchanged. Local preparation preserves
a SQLite backup before adding the family for the first time. Older binaries do
not understand the new family; use the current agent for a database containing it.

Package files and screenshots remain in your chosen output directories; the
database stores their identity and report, not image blobs. Preserve the files
or download the CI artifacts for human inspection. `design-review` is read-only
and creates no tables. Preparation/decisions use the same transactional local
database or shared conditional save as the rest of the agent. Shared uncertain
saves are resolved by reading the existing receipt; retrying never silently
replaces a committed decision. No worker sleeps while waiting for review.

The Tests workflow has a dedicated Chromium job. It runs real-browser regression
tests (including a deliberately overflowing page that must fail), then builds and
validates the three synthetic examples. The `frontend-evidence-RUN_ID-ATTEMPT`
artifact contains previews, validation JSON and screenshots retained for seven
days. It is evidence for testing, not a design approval or live deployment. The
normal Python 3.11/3.12/3.13 jobs keep browser tests opt-in; the dedicated job
requires them using `PORTFOLIO_BROWSER_TESTS=1`.

Phase 8 is the next implementation phase: the primary pixel-art scene architecture,
design tokens, art direction and interactions. The reader remains the technical
case-study foundation. Pixel-art assets, card generation, publication, PR-based
updates and manual-edit reconciliation retain their separate later phases.
