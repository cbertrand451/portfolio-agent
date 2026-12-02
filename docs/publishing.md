# Phase 10a: publication bundles and preservation of manual edits

This increment prepares reviewable local changes from exact content/design-approved
packages. It never changes the destination checkout, commits files, creates a PR,
merges or deploys. The main `cbertrand451.github.io` website can continue to be
built separately. Final style integration remains deferred to that website.

## Inputs and approval gates

Supply a current gallery card, case-study reader, project scene, or a card plus
one case-study format. Combined inputs must represent the same repository.
Each package must have completed content review and its own exact approved design
receipt in the selected local/shared database. A reader approval does not approve
a scene or card. Synthetic demos, pending/rejected designs, changed packages and
unreviewed author context cannot enter a publication plan.

Design approval only makes a package eligible for planning. It grants no final
publication authority. All plans have `publication_authorized: false`.

## Prepare a plan

Run from the inner agent repository directory, using an existing local website
checkout or a disposable destination folder. Keep the output bundle outside both
the destination and source package directories:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 prepare-publication --destination C:\Sites\portfolio --card .portfolio-agent/reviewed-card --reader .portfolio-agent/reviewed-reader --output .portfolio-agent/publication-v1
```

Use only `--card` to update the card independently; use only `--reader` for a
standalone reader, or `--scene` for a project scene with its bundled reader.
`--reader` and `--scene` cannot both claim the case-study target. Opt-in `--shared`
uses the existing shared state/artifact backend for read-only approval checks.
There is no destination network request or write.

The result contains the exact plan digest, source package/review identities,
destination file preconditions, planned writes/deletions and conflicts. Status is:

- `ready_for_review`: changes are prepared and no preservation conflict was found.
- `blocked`: manual changes, missing managed files or unowned collisions need resolution.
- `no_changes`: the selected outputs already match the approved packages and index.

The bundle contains `plan.json` and only the proposed write payloads under `files/`.
Deletions are listed as operations, never performed. Existing output directories
are refused and the plan file is written last. Plans are bounded, immutable review
artifacts; edit the actual inputs and prepare a new plan instead of editing one.

## Output and ownership contract

The production destination is the existing `cbertrand451/cbertrand451.github.io`
website repository, served at `https://cbertrand451.github.io/`. Each project is a
subpage of that website, with its gallery card linking to its case study. Project
source repositories do not require separate production Pages deployments. A
disposable site used during qualification is only a test destination.

The dedicated site namespace is deliberately separate from the manually built
homepage, routing, components and styles:

```text
portfolio-generated/
  index.json
  owner/repository/
    card/              # independent card package
    case-study/        # reader OR project scene with nested reader
```

These paths are below the main website root. For example, the current generated
case-study package for `cbertrand451/example` would be served beneath
`https://cbertrand451.github.io/portfolio-generated/cbertrand451/example/case-study/`.
The future homepage integration can expose a friendlier `/projects/example/`
route while preserving the scoped ownership contract; that route mapping is not
implemented or asserted by publication planning today. Production finalization
uses the main site's root URL (`https://cbertrand451.github.io/`).

`index.json` uses `portfolio-managed-output-v1`. It records separate per-project,
per-target ownership with file paths, sizes, hashes and package/review identities.
Paths use canonical lowercase repository identities and reject traversal, protected
directories, Windows device names and ambiguous target ownership. Package source
files are kept intact; the planner does not rewrite approved HTML, title artwork
or disclosure labels. Wiring these packages into the future main site is separate
work. Proposed case-study routes remain metadata, not proof of a deployed route.

The first plan proposes a new index; it does not install it. Subsequent plans need
the index from an accepted, separately applied change. This increment intentionally
has no apply/bootstrap command that adopts an existing website automatically.

## Preservation behavior

- A previously managed file must still match its recorded hash and size. Edits
  produce `manual_edit`; a missing file produces `managed_file_missing` rather
  than silently restoring something a person deleted.
- An existing file without ownership produces `unowned_file_collision`, even if
  its bytes happen to match the proposed output. The planner does not adopt it.
- An obsolete managed file is proposed for deletion only within the explicitly
  selected target, and manual edits still block that plan.
- Unrelated files and unselected targets are preserved. A card-only plan does not
  inspect, rebuild or overwrite the case-study files; its existing ownership record
  remains intact. Extra manually added files are not scheduled for deletion.
- Invalid indexes, links/reparse points and unreadable/over-budget files fail
  closed before a destination write. Large website trees are not recursively read.

Resolve conflicts deliberately in the source/site workflow and create a new plan.
There is no force-overwrite option.

## Recheck before any later publishing action

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 check-publication-plan .portfolio-agent/publication-v1
```

Rechecking verifies staged bytes, source integrity, authoritative content/design
approval and current destination hashes. Destination changes report `stale`.
Changing bundle files and recomputing their hashes cannot turn them into approved
content: the service independently reconstructs the complete plan from its approved
sources and the destination ownership index. Removed conflicts or omitted changes
are rejected as well. Standalone file hashes are not a signature or approval.

A future PR writer must use the verified payload allowlist and explicit operations,
never add every file found in a bundle directory. `plan.json` contains local paths
and belongs to the review bundle, not the website payload tree.

## Remaining publishing work

[Phase 10b](publication-prs.md) binds plans to a verified destination Git revision,
creates review branches/draft PRs on explicit `--apply`, and reconciles interrupted
remote writes without blindly repeating a PR POST.
[Phase 10c](publication-releases.md) adds final authorization, manual-merge checks
and recorded static-deployment evidence. No live publishing workflow is enabled here.

Tests in `tests/test_publishing.py` use disposable destination folders and fake
approved local/shared runtimes. They simulate a prior accepted change only inside
test fixtures; no test touches the user's real website or GitHub repository.
