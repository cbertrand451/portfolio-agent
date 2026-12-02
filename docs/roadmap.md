# Milestones and review gates

The [master specification](master-specification.md) is the long-term product target.
Code and tests establish implemented behavior. Phase names below align with that
specification; existing functionality is preserved.

| Phase | Deliverable | Status |
| --- | --- | --- |
| 1 | Local scaffold, architecture, typed configuration/state, simulated scheduler, transactional store, tests, CLI, CI | Implemented for review |
| 2 | Public repository discovery (including empty repositories), durable registry, duplicate-safe approval Issues | Implemented for review |
| 3 | Deterministic Issue commands, authorized users, decisions and audit | Implemented for manual operation: REST-verified intake, persistent decisions, scoped simulated queue and recoverable responses; live validation pending |
| 4 | Shared durable queue, distributed locking, checkpoint artifacts, dispatch/reconciliation, lost-wakeup protection | 4a–4d implemented and tested offline; live activation/runner/quota drills pending |
| 5 | Deterministic bounded repository analysis, no code execution | 5a–5d implemented: inspection, static evidence, approved jobs and durable report recovery; hosted live rollout pending |
| 6 | Ollama/llama.cpp/mock provider contract, schemas, compact model benchmarks | 6a–6d implemented for manual operation: adapters, benchmarks and durable draft/review jobs; broader model/editorial qualification pending |
| 7 | Case-study pages, reusable editable components and preview builds | 7a–7c implemented for manual operation: scoped previews, factual blocks, author-context previews, Chromium validation and durable design decisions; publication and author-context approval remain separate work |
| 8 | Primary pixel-art scene architecture, art direction, assets, interactions and visual review | 8a–8d implemented for manual operation: shared style, artwork/reference preservation, approved-content project scenes, exact-draft interactions and durable scene visual review; publication remains separate |
| 9 | Separate gallery card package and independent update contract | 9a–9c implemented for manual operation: independent packages, collectible composition, reviewed source indicators, preserved artwork and durable exact-package card design review; final visual polish follows the main-site reference |
| 10 | Review branches/PRs, output contract, update conflicts and manual edit preservation | 10a–10c implemented for manual operation: scoped bundles, revision-bound draft PRs, explicit authorization/revocation, human-merge observation and static Pages verification with registry evidence; live qualification remains pending and merges stay in GitHub's protected human flow |
| 11 | Feedback/style memory, change-impact analysis, targeted regeneration and advanced refinement | 11a–11c implemented for manual operation: scoped preference history and artwork briefs, bounded impact plans, independent target jobs, deterministic section-preserving refresh and evidence-quality metrics; final reference-driven art, model qualification and live rollout remain pending |

Design 1 is a detailed interactive pixel-art world with project-specific moods.
The user's [pixel-art feedback](pixel-art-direction.md) remains authoritative;
final visual polish will follow the separately built main portfolio website.
Design 2 is the preserved
pegboard backup. Both are documented separately in sections 12 and 13 of the
master specification. Routine content updates preserve approved designs and
user-created artwork. Cards and case studies have independent update targets.
Phase 7a adds a neutral case-study reader; the portfolio scene and redesign remain
Phase 8 work. See [case-study builds and testing](case-studies.md).

Phase 4 proceeds through shared snapshot storage (4a), complete runtime integration
and fenced claims (4b), durable dispatch/reconciliation (4c), and bounded workers/
checkpoint artifacts (4d). See [the orchestration plan](orchestration.md). Remote
storage is not the runtime default and no automatic Actions workflow is deployed.

Phase 3 proceeds in small increments; see the [command contract and implementation
plan](issue-commands.md). Project lifecycle (discovered, deferred, ready, draft,
published, excluded) is separate from the existing worker task state machine.
Eligibility, content/design review, and publication require distinct decisions.
`ready` never authorizes publication.

Private repository access and sanitization remain future work. Phase 7a includes
desktop/mobile browser inspection; automated Playwright regression checks belong
with subsequent frontend validation, before Phase 11. Model/provider and asset backends must satisfy the $0 recurring-cost
constraint; availability and runner performance must be measured.

Phase 5 proceeds through local inspection (5a), public sources pinned to an immutable
commit (5b), richer deterministic evidence (5c), and approved worker/artifact
integration (5d). See [analysis and local testing](analysis.md). The local folder
label is not verified GitHub identity. Standalone inspection does not advance tasks;
explicit [analysis jobs](analysis-jobs.md) provide the approved execution path.

Before Phase 2, review the local state semantics and CLI behavior. Confirm the
account and destination repository for discovery, repository exclusions (including
self-generation policy), and intended Issue notification/mention behavior before
performing external writes. No such decisions block this offline milestone.

Before real inference, benchmark free models on standard hosted runner CPU/RAM,
quality, validity, and download/runtime budgets. Zero subscription cost does not
guarantee practical model latency or unlimited free runner minutes. Choose model
licenses explicitly and avoid unnecessary downloads. No model is selected or
installed in Phase 1.

Phase 6 proceeds through the provider/schema/mock preview boundary (6a), local
inference adapters (6b), benchmarks and narrative quality (6c), and durable
generation/review jobs (6d). See [generation and manual setup](generation.md).
The 6a mock requires no AI installation; it does not produce LLM-written prose.
The [6d generation/review workflow](generation-jobs.md) requires a separate
digest-bound content approval and introduces opt-in snapshot version 3. It does
not publish pages or qualify a production model.

Phase 7 proceeds incrementally: the versioned static reader and scoped preview
builder (7a), richer project-specific blocks supported by evidence/human context
(7b), and durable design-review/frontend validation integration (7c). Content
approval permits building a preview, not approving its design or publishing it.

The [Phase 7c design-review guide](design-review.md) covers opt-in browser setup,
exact-package approval/rejection, local/shared receipts and CI screenshots.

Phase 8 begins with [the pixel-world foundation](pixel-world.md): shared style
contracts, original layered geometry and a standalone synthetic workshop (8a).
Custom assets/reference management and a mock generation interface are implemented
in [8b](artwork.md). [8c project scenes](project-scenes.md) bind visual proposals
and interactions to reviewed source content. [8d scene visual review](scene-review.md)
adds independent exact-package decisions with browser evidence in local/shared storage.

Phase 9a adds [independent gallery-card packages](cards.md). Card and case-study
builders consume only their approved target scopes and never rebuild each other's
outputs. Final styles remain provisional pending the user's main-site reference.
Phase 9b adds centered collectible titles, bottom/below descriptions and preserved
artwork selections. [Phase 9c](card-review.md) adds real browser evidence and
independent durable card approval/rejection. Publishing remains Phase 10.

Phase 10a adds [publication planning](publishing.md) without writing to the website.
Cards and case studies have separate owned output scopes. Existing edits, unowned
collisions and missing managed files block plans; staged bytes and approvals are
independently rechecked before future remote publishing steps.
Phase 10b adds [revision-bound draft PR delivery](publication-prs.md), with separate
publishing credentials, create-only review branches and durable reservation before
PR creation. Automated tests use fake repositories; live qualification is pending.
Phase 10c adds [final authorization and publication evidence](publication-releases.md).
It pins CI producers and the exact commit/tree, observes the manual protected merge,
verifies a Pages deployment and served static output, and records per-target metadata.
Live browser/full-homepage checks and unattended rollout remain separate qualification.

Phase 11a adds [feedback/style memory](feedback-and-updates.md), with an explicit
append-only local/shared history, scoped inheritance, preserved user direction and
frozen artwork briefs. Phase 11b compares approved source reports and binds queued
targeted updates to an exact plan. Phase 11c optionally preserves approved content
selections outside affected sections while refreshing citations, then requires new
review. Evidence-selection quality metrics expose their formula and scope. Existing
browser screenshots/interactions and optional local GPU configuration remain in
place. Aesthetic interpretation by a real image provider and model-based section
refinement are not implemented by the deterministic mock.

The [qualification checklist](qualification.md) separates tested implementation
from live operation and final artwork approval; the master specification remains
the broader product target.
Installed-wheel qualification also exercises packaged resources and the feedback/
refinement path in an isolated application target, with desktop/mobile Chromium
evidence. CI runs this alongside source-tree frontend checks. It grants no live
publication or final-design approval.
