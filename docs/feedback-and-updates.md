# Feedback memory and targeted updates (Phase 11)

These commands support manual refinement using the existing local/shared state,
artifact and review boundaries. They do not monitor repositories, rewrite an
approved page, approve a design or publish a website automatically.

## Preserve and inspect preferences

The built-in baseline records the user's [pixel-art direction](pixel-art-direction.md):
fine visible pixels, layered shading/depth, varied moods, comparable craft, distinct
project covers, dimensional title lettering and collectible upright cards with a
large centered title and bottom/below descriptions. Final polish still follows
the separately built main website. No universal palette or cozy-room theme is inferred.
Reference images remain in `docs/design-references`; this baseline grants no asset
license or package approval.

Use an initialized agent database. For a new local preference-only workspace,
`python -m portfolio_agent --state .portfolio-agent/state.sqlite3 status` creates
an empty task store without scheduling any work. These examples use that state:

```powershell
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 feedback-history
```

The response contains a `revision`. Create a small UTF-8 JSON file such as:

```json
{
  "repository": null,
  "target": "card",
  "category": "layout",
  "key": "card_description",
  "disposition": "prefer",
  "value": "Place the description below the card.",
  "references": []
}
```

```powershell
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 record-feedback --file feedback.json --revision CURRENT_REVISION
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 record-feedback --file feedback.json --revision CURRENT_REVISION --apply
```

The first command previews. The second appends explicitly supplied feedback using
the expected whole-history revision, so another writer cannot silently overwrite
an unseen decision. An exact repeat against the current revision is a no-op.
After an uncertain shared acknowledgement, read history before retrying.

Categories are `visual`, `layout`, `interaction`, `writing`, `accuracy` and
`replacement`. Dispositions are `prefer`, `avoid`, `correct`, `replace` and
`retract`. Retraction has an empty value/references and restores inheritance; it
does not delete history. A preference slot consists of repository, target, category
and key. Use a separate key to retain simultaneous preferred/rejected examples.
Reference IDs are optional artwork-library record digests, not URLs to fetch.
Corrections/replacements are remembered guidance, not verified technical facts or
permission to overwrite an approved asset.

Resolution proceeds from the built-in baseline through global/all-target,
global/specific-target, project/all-target and project/specific-target preferences.
Repository matching is case-insensitive. Project feedback never leaks into another
project, and card-only feedback never changes a case-study preference.

## Freeze a future artwork brief

```powershell
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 style-brief owner/project --target card
```

Save the JSON response as `brief.json`, then pass it to the existing local artwork
generator (which uses no task-state flags):

```powershell
python -m portfolio_agent artwork-generate --library .portfolio-agent/art --key proposal --project owner/project --role hero_scene --prompt "Original project cover proposal" --style-brief brief.json
```

Version-2 artwork requests retain the complete scoped brief and memory revision.
The provider receives that data, and selecting an artwork reference explicitly
marked `avoid` in the brief fails. The brief is a frozen snapshot: later feedback
does not rewrite the request. It carries no approval authority and is not an
authenticated export of the database. Keep it as editable proposal input.

The current mock provider still produces the same illustrative placeholder pixels;
it does not interpret writing corrections, generate final detailed art or enforce
natural-language aesthetic preferences. Future real providers can consume the same
structured boundary. Version-1 requests retain their original hashes; existing
artwork and explicit replacement rules are preserved.

## Compare approved source revisions

Both analysis tasks must have completed their existing explicit report approval.
They must identify the same numeric GitHub repository and permit the chosen targets:

```powershell
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 plan-update OLD_ANALYSIS_TASK NEW_ANALYSIS_TASK --targets case_study
```

The deterministic plan includes source artifact hashes, feedback revision,
classification, changed files, affected targets and section hints. It compares
bounded file/blob inventories and grounded catalog claims, not arbitrary source
instructions. It distinguishes documentation-only edits, technical declarations,
static structure, evidence-only changes and inspection gaps. It does not infer
major features, architectural correctness, measured results or deployment from
changed filenames. In a fully inspected supported inventory, a README typo with
no evidence change does not schedule work.
Uninspected changes and changed trees with excluded/unsupported content are treated
conservatively as coverage changes, including when skip counts happen to agree.

Targets are explicit, and the result is intersected with the requested scope. A
case-study update never queues a card implicitly. Without an approved baseline,
the planner conservatively includes summary refresh for changed catalog evidence:
a previously approved provider could have selected any grounded fact into its
summary. With a baseline it inspects the actual selected summary facts, so unrelated
structure changes can leave a card alone. Changed summary citations require refresh
even when the wording is unchanged.
Use `--redesign` only for an explicitly requested redesign; routine plans preserve
visual identity. Nothing in this planner replaces layout/artwork bindings.

## Queue an update, preserving selected content

With no baseline, `enqueue-update` creates an ordinary generation job for only the
affected targets. To retain existing editorial selections in unaffected sections,
include the approved generation task based on the old analysis in **both** commands:

```powershell
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 plan-update OLD_ANALYSIS_TASK NEW_ANALYSIS_TASK --targets case_study --baseline-task OLD_GENERATION_TASK
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 enqueue-update OLD_ANALYSIS_TASK NEW_ANALYSIS_TASK --targets case_study --baseline-task OLD_GENERATION_TASK --plan-sha256 REVIEWED_PLAN_SHA256
```

The plan is independently recomputed. Changed source artifacts, feedback, generation policy, target
selection, baseline or redesign mode invalidate its digest. Feedback is checked again
inside the queue transaction. Repeating an identical
request recovers the same durable task; an empty affected scope queues nothing.
The new task remains `QUEUED` until `ready`, then requires new digest-bound content
approval and the normal per-package design/publication gates.

Section-preserving jobs use opt-in `portfolio-generation-job-v2` inside snapshot
version 3. Their immutable record pins the baseline draft, impact digest, refreshed
sections and exact fact-selection JSON. The baseline must be earlier completed
approved content for the same numeric repository and target scope. Unchanged
selections retain their text and ordering, with evidence rebound to the new report.
Changed sections use the deterministic catalog selector. Evidence/limitations and
unknowns are refreshed. The parent validates the exact selected output again.

This mode currently requires the mock/deterministic provider. It does not run an
LLM on unchanged sections or revise user-authored context. Unavailable/ambiguous
retained claims or selection-budget conflicts fail rather than silently dropping
content. Review a wider ordinary generation job when a section-preserving refresh
cannot be expressed. Without `--baseline-task`, the existing full selection behavior
for the chosen target remains available with the configured provider.

Existing version-1 jobs/artifact identities remain readable and unchanged. Use
current code to read databases containing version-2 generation jobs. Feedback adds
a separate version-1 `feedback_schema`/`feedback_entries` family; first local write
retains a SQLite backup, and shared history uses the existing conditional commits.
History is append-only and bounded to 512 records. Briefs are limited to 64 resolved
slots/16 KiB; limits fail explicitly rather than dropping remembered preferences.

## Inspect evidence quality

```powershell
python -m portfolio_agent --state .portfolio-agent/state.sqlite3 content-quality GENERATION_TASK
```

This read-only report validates the durable draft and returns its exact hash,
claim/omission counts, available/selected fact kinds and benchmark issues. Its
explicit 100-point formula assigns 60 points to grounded nonempty claims, 30 to
available fact-kind coverage and 10 to preserved unknowns. Card scope considers
only summary-eligible kinds. A score is a selection diagnostic, not visual quality,
editorial approval, complete repository coverage or production-model qualification.

Existing Chromium screenshot/interaction checks and local GPU provider options
remain available in their respective guides. New interactions and final detailed
art depend on the future main-site reference. Live end-to-end operation, hosted
quota/recovery drills and production model/editorial qualification are still
separate rollout work; automated tests use disposable state and fake GitHub sources.
