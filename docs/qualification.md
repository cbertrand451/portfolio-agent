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

## Qualify an installed distribution

`scripts/qualify_wheel.py` installs a locally built trusted wheel into a **new**
output directory with `--no-index --no-deps`, then launches an isolated Python
probe from that directory. It verifies the console entry point, MIT license metadata
and packaged license, feedback CLI, frozen artwork brief, six mock benchmark trials,
section-preserving refresh and all three preview package types. Every loaded
application module and its distribution metadata must resolve inside the installed
target; an editable source checkout cannot silently satisfy the check.

Development dependencies, Pillow and optional frontend dependencies/Chromium must
already be installed in the invoking environment. Dependency packages are reused;
this is application-install/resource isolation, not a clean dependency environment.
Use the normal isolated wheel build so pip provisions the declared build backend:

```powershell
.\.venv\Scripts\python.exe -m pip wheel . --no-deps --wheel-dir .portfolio-agent/distribution/wheels
$wheel = Get-ChildItem .portfolio-agent/distribution/wheels/github_portfolio_agent-*.whl | Select-Object -First 1
.\.venv\Scripts\python.exe scripts/qualify_wheel.py --wheel $wheel.FullName --output .portfolio-agent/distribution/probe-v1 --browser
```

The `--browser` option adds real Chromium checks and screenshots at 390 and 1280 px
for the reader, card and scene. Omit it only for a non-browser probe; the JSON records
whether it was requested. An optional `--source-revision FULL_SHA` is a caller-supplied
label; the wheel SHA-256 is the exact archive identity. Never label a dirty build as
an exact committed tree. Existing output directories are refused. Runtime failures
produce a failed report with a stage, while successful reports retain file/package
hashes, browser versions and screenshot hashes in `qualification.json`.

The probe uses only synthetic analysis-file drafts and empty disposable task state.
It contacts no GitHub API, downloads no model, records no content/design/publication
approval and does not modify the main website. Its subprocess environment omits
token/secret/password/API-key and Python path override variables. Wheel build may
download build tools; installing the resulting wheel for the probe uses no index.

The declared backend minimum is setuptools 77.0.3, matching the SPDX license syntax
already used by this project; see the official
[Python packaging guide](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/#license-and-license-files).
The frontend CI job builds and probes the installed wheel with Chromium and uploads
the wheel, report and screenshot evidence alongside the existing source checks.

## Observed automated qualification: December 2, 2026

The [Phase 11 GitHub run](https://github.com/cbertrand451/portfolio-agent/actions/runs/46828479344)
passed at `d31587d320080962aa02f20088f6f1151939d50a`: all Python 3.11/3.12/3.13 jobs
and the real Chromium job succeeded. The Python 3.11 log records 935 passed and
22 skipped; the dedicated browser log records 20 passed. Synthetic preview evidence
also built/uploaded successfully. That run predates the added wheel-probe CI step.

The [retained Windows wheel report](qualification-results/wheel-windows-2026-12-02.json)
records a passing Python 3.11.9 installed-wheel probe: 64 application modules resolved
inside the target, all six mock trials passed, section preservation passed, and
reader/card/scene desktop/mobile checks passed. The exact wheel hash is retained;
no exact Git-tree label is asserted for that local build. Representative card/mobile
and scene/desktop screenshots were inspected for rendering. These are provisional
synthetic designs and grant no aesthetic approval.

The earlier [hosted CPU benchmark](hosted-inference.md#observed-github-validation-december-1-2026)
already passed six repeated synthetic trials at its documented revision. That
evidence is preserved and should not be mistaken for qualification of an actual
project's narrative or of every later application revision.

### Read-only actual-project intake

A public-source pilot candidate was inspected on December 2, 2026:
`cbertrand451/Illini-Basketball-Dashboard` at
`57ac4bf8d470699b46ad964e75baedcd0519608c`. The
[retained intake](qualification-results/dashboard-intake-2026-12-02.json) binds the
numeric source/destination repository identities, source commit, local analysis/draft
hashes and inspection limits. Anonymous read-only GitHub requests verified the
selected commit/tree/blob data; no source code was executed.

The bounded pass inspected 24 files using 35 requests. It reported six files beyond
the file-selection limit, one excluded entry and one unsupported type; the mock
request omitted 123 catalog facts. Manifest declarations include Streamlit, pandas
and Plotly, which establish declared dependencies rather than verified runtime use.
The saved analysis was loaded and its unreviewed mock draft independently replayed
successfully. Complete local analysis/draft files remain runtime artifacts.

This is candidate intake, not an eligibility decision, approved analysis task,
content approval or production model qualification. No jobs, Issues, PRs or site
files were created. `/projects/illini-basketball-dashboard/` is a proposed subpage of
`https://cbertrand451.github.io/`; route mapping and final homepage integration are
still pending. Selecting a pilot and completing its normal analysis/content/design
review are required before this candidate can enter the publication workflow.

## Live qualification still needed

| Area | Exercise | Evidence to retain |
| --- | --- | --- |
| Shared orchestration | Opt-in disposable private state, concurrent claims, an interrupted worker, an uncertain save and lost-wakeup recovery | Exact code/config revision, state history, audit/checkpoint receipts and run IDs |
| Intake/discovery | A deliberately selected public repository and configured authorized actor, with Issue delivery/intake exercised explicitly | Repository/actor numeric IDs, Issue/comment IDs and durable receipt reconciliation |
| Production text provider | Human review of a representative actual project; retain/repeat the full hosted benchmark for the selected release profile | Pinned model/archive identities, per-trial quality/latency/resource results and editorial decision |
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

Production uses one website: `https://cbertrand451.github.io/`, from the
`cbertrand451/cbertrand451.github.io` repository. Individual project pages are
subpages there, reached from the main gallery cards. Any disposable Pages test
destination in this checklist is a sandbox; it does not imply separate production
websites for each project.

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
