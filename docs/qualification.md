# Qualification and completion checklist

The manual implementation covers discovery, scoped jobs, bounded source analysis,
draft/content review, independent project/card packages, artwork/design review,
publication staging/authorization/evidence and feedback-driven updates. Passing
offline tests establishes those contracts; it does not establish live production
operation or final visual quality. The [roadmap](roadmap.md) records that distinction.

## Checks available now

Run from the repository root with the development dependencies installed:

```powershell
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\ruff.exe format --check .
.\.venv\Scripts\python.exe -m pytest -q
```

The ordinary suite uses disposable local/shared state, fake GitHub/HTTPS sources
and spawned workers. Real Chromium tests are opt-in; see
[design review](design-review.md) for setup and the `PORTFOLIO_BROWSER_TESTS=1`
invocation. The Tests workflow also runs Python 3.11–3.13 and uploads synthetic
desktop/mobile preview evidence. Test results never approve the user's artwork.

## Live qualification still needed

| Area | Exercise | Evidence to retain |
| --- | --- | --- |
| Shared orchestration | Opt-in disposable private state, concurrent claims, an interrupted worker, an uncertain save and lost-wakeup recovery | Exact code/config revision, state history, audit/checkpoint receipts and run IDs |
| Intake/discovery | A deliberately selected public repository and configured authorized actor, with Issue delivery/intake exercised explicitly | Repository/actor numeric IDs, Issue/comment IDs and durable receipt reconciliation |
| Production text provider | Repeated full hosted benchmark plus human review of a representative actual project | Pinned model/archive identities, per-trial quality/latency/resource results and editorial decision |
| Actual project pipeline | Source analysis, content review, independent case-study/card builds and desktop/mobile design review | Immutable report/draft/package hashes, screenshots and distinct review receipts |
| Publication | Scoped PR against a disposable Pages test destination, explicit authorization, protected manual merge and deployment verification | Plan/request/authorization digests, exact merged tree, deployment/status IDs and served-file proof |
| Recovery/update | Change one dependency and one documentation-only file, preview impact, preserve sections and repeat delivery/recovery | Before/after source hashes, impact digest, baseline draft, new review and independent target metadata |
| Final art | Representative original covers/cards reviewed against the completed main-site design at desktop/mobile sizes | Approved original assets, reference provenance, pixel/shading/title/readability review and exact packages |

Use [orchestration](orchestration.md), [hosted inference](hosted-inference.md),
[generation jobs](generation-jobs.md), [publication PRs](publication-prs.md),
[publication releases](publication-releases.md) and
[targeted updates](feedback-and-updates.md) for the existing bounded commands.
Use a disposable website destination for rollout drills; building/redesigning the
user's main website remains a separate project. Record actual outcomes rather
than checking off a row because its offline analogue passed.

## Refinement limits

The image backend is a deterministic placeholder. Structured preference memory
and reference provenance are implemented, while interpretation of aesthetics by a
qualified real image provider remains future work. Writing/accuracy feedback is
retained guidance and cannot establish technical facts by itself. Section-preserving
refresh uses deterministic evidence selection; local-model section refinement is
not enabled. Existing local GPU options require suitable hardware and provider
qualification; GPU inference is optional.

Publication finalization observes a human merge and verifies exact static bytes.
It does not automate merges, continuously monitor availability or verify a full
live homepage in a browser. Custom domains and build pipelines that transform
generated files require separate integration. Final visual polish is intentionally
deferred until the separately refined main portfolio becomes the design reference.

The project is ready for these controlled qualification exercises when its checks
pass. Declare production readiness only after retaining live evidence for the
chosen configuration and reviewing the actual generated work.
