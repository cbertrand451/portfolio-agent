# Phase 9c: independent card design review

Card content approval, card design approval, reader/scene design approval and
publication are separate decisions. Preparing a review collects evidence; it
does not make the human decision. Synthetic examples cannot receive real approval.

## Test the layout without AI

Install the optional Playwright/Chromium setup described in
[design review](design-review.md), then run from the inner repository directory:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent card-demo --output .portfolio-agent/card-v2
.\.venv\Scripts\python.exe -m portfolio_agent validate-card .portfolio-agent/card-v2 --output .portfolio-agent/card-checks-v2
```

Validation saves `390.png`, `1280.png` and `validation.json`. It checks canonical
package rendering, loaded art, centered title, description placement, horizontal
overflow, readable summary type, keyboard skip navigation, native disclosure and
unexpected requests/errors. It grants no visual-quality or publication approval.

## Prepare a real review

Build a current v2 card from a completed generation task with exact content
approval and `card` target scope. Use the same state database for preparation:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 build-card GENERATION_TASK_ID --output .portfolio-agent/reviewed-card-v2
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 prepare-card-review .portfolio-agent/reviewed-card-v2 --output .portfolio-agent/reviewed-card-checks-v2
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 card-review .portfolio-agent/reviewed-card-v2
```

Use `--shared` instead of `--state` for configured shared storage. Preparation
revalidates the saved authoritative draft, its approval digest, card scope,
canonical renderer, layout and preserved artwork. The service runs Chromium
itself; a supplied validation report cannot stand in for that check. Only passing
evidence registers `awaiting_design_review`. v1 cards must be rebuilt before review.

## Inspect and decide

Inspect both screenshots and the exact loopback preview with `preview-card`.
Check the title, frame, artwork, description placement and project identity.
The current frame/art fallback remains provisional pending the separately built
main portfolio and the user's [detailed pixel-art direction](pixel-art-direction.md).

Use the returned exact package digest for one human decision:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 approve-card-design .portfolio-agent/reviewed-card-v2 --package-sha256 PACKAGE_DIGEST
# Or, while pending:
# .\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 reject-card-design .portfolio-agent/reviewed-card-v2 --package-sha256 PACKAGE_DIGEST
```

The transition is once from `awaiting_design_review` to `approved` or `rejected`.
Changed files, art revisions or layouts have a different package identity and
need new browser evidence and human review. Conflicting/repeated decisions fail
without duplicate audit entries. Preparing an already registered package returns
its existing receipt. Case-study/scene approvals do not transfer to cards.

## Storage and boundaries

Receipts use `gallery-card-design-review-v1`, with exact package, approved draft,
layout and artwork digests, selected asset IDs, browser version and screenshot
hashes. Asset approval applies within that package only. Author-context approval
is not part of this contract. `publication_authorized` always stays false.

First successful preparation adds version-1 `card_design_schema`,
`card_design_reviews` and `card_design_audit` tables. Local migration first saves
a SQLite backup; shared storage retains prior revisions. Existing task snapshots,
reader/scene reviews and artwork originals remain unchanged. Shared image
validation checks card target scope, source approval and exact audit history.
Use current software for databases containing the new table family.

Publishing and preservation of edits during website updates remain Phase 10 work.
Issue-based card design decisions are not enabled by these trusted CLI commands.
