# Phase 8d: scene visual review

Scene review records a human design decision for an exact, approved-content
project preview. It is independent of the Phase 7c reader-page decision. It never
publishes files, creates a PR, deploys a site or changes generation-task state.

## Prepare a scene

Build a scene from a completed, content-approved generation task using the
[project-scene guide](project-scenes.md). Run the following from the inner
`portfolio-agent` repository with the same state, artifacts and compatible
runtime configuration used for generation:

```powershell
$generationState = ".portfolio-agent/analysis-job-demo/state.sqlite3"
$scene = ".portfolio-agent/project-scene-v1"
$checks = ".portfolio-agent/project-scene-review-v1"
$review = .\.venv\Scripts\python.exe -m portfolio_agent --state $generationState prepare-scene-review $scene --output $checks | ConvertFrom-Json
$review.package_sha256
$review.state
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState scene-review $scene
```

Preparation requires the optional [Chromium setup](design-review.md#test-a-preview-without-ai).
It runs the browser itself; a supplied report or edited manifest cannot replace
validation. Synthetic `scene-demo` and `project-scene-demo` packages cannot enter
this approval workflow. They remain useful for testing without an AI service.

Before registering anything, preparation independently checks the completed
generation task, case-study scope, frozen approved draft and authoritative saved
artifact. It validates the nested reader and matches its exact package to the
scene snapshot. It also checks the current canonical scene renderer, shared
tokens, original generated SVG illustrations, pixel title and CSS. Selected
custom image bytes, references and metadata are verified and preserved.
Hand-edited output HTML/CSS/SVG must be rebuilt through the supported builder.

Browser checks cover mobile and desktop layout/scaling, loaded art, keyboard
hotspots, source disclosures, skip navigation, reader navigation and unexpected
requests. Only a passing report produces `awaiting_design_review`. Task changes
or package changes during preparation prevent registration.

## Inspect and decide

Open `$checks/390.png` and `$checks/1280.png`, and try the exact preview:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent preview-project-scene $scene
```

Open `http://127.0.0.1:8769/`; stop the server with Ctrl+C. Inspect the pixel-art
major title, readable descriptions/subheaders, framing, palette and mobile layout.
Try keyboard navigation, source hotspots and the reader link. Check that the
chosen visual metaphor fits the reviewed facts and that custom hotspots align
with the intended objects. Automated browser checks cannot make these human
visual judgments.

After inspection, explicitly record one decision using the returned digest:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState approve-scene-design $scene --package-sha256 $review.package_sha256

# Alternative while still pending:
# .\.venv\Scripts\python.exe -m portfolio_agent --state $generationState reject-scene-design $scene --package-sha256 $review.package_sha256
```

The transition is `awaiting_design_review → approved` or `→ rejected`, once.
Repeated/conflicting decisions fail without duplicate audit entries. The saved
source and renderer are checked again when deciding. Changing any package file,
including artwork, bindings, tokens, reader or manifest, creates a different
review identity. A changed package needs new browser evidence and human review.
Build revisions into new output directories; existing output is never overwritten.

These are trusted CLI decisions. Issue-based scene commands remain separate
future work. Preparing evidence does not approve a design automatically. This
implementation does not approve any user's real design on their behalf.

## Receipt and storage

The `pixel-project-design-review-v1` receipt contains the exact package digest,
repository/task/approved-draft identity, browser version, required checks and
screenshot hashes. It also records canonical direction, token, artwork and
optional binding digests, plus selected artwork/reference record IDs. A decision
approves their use within this exact package; it does not globally approve or
rewrite library assets. Source direction/binding records remain labeled proposed
inside the immutable package; the separate database receipt holds the decision.

`publication_authorized` always remains false. Reader design approval, author
context review and content approval do not transfer to scene design, or vice
versa. Existing unresolved content questions remain unresolved.

`scene-review` is read-only and creates no schema. First successful preparation
adds the version-1 `scene_design_schema`, `scene_design_reviews` and
`scene_design_audit` family. Local storage creates a SQLite backup before first
adding it. The task snapshot format and earlier table families are unchanged.
Use the current binary for state containing these tables; older binaries do not
understand the new family.

Use `--config CONFIG --shared` instead of `--state` for the existing private
GitHub-backed storage. Receipts and audit entries use the same conditional save
and uncertain-commit recovery as reader review. After an uncertain save, query
`scene-review` before retrying a decision. The database stores identities/reports;
preserve the preview, screenshots and `validation.json` in their output folders.
No worker waits or consumes runner time while human review is pending.

Tests cover both local/shared storage, reader/scene isolation, exact-once
decisions, changed and rehashed packages, preserved custom artwork, binding
identity, failed/changed validation and audit integrity. CI's Chromium job also
prepares real source-gated scenes using deterministic test fixtures and confirms
they remain pending human review. The synthetic preview artifact remains testing
evidence with seven-day retention, not an approval or deployment.

Phase 8a–8d is implemented for manual operation. Independent gallery cards are
Phase 9; publication and update reconciliation remain Phase 10.
