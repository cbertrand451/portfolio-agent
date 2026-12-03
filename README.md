# GitHub Portfolio Agent

A fully open-source orchestration foundation for an agent that will turn approved
GitHub projects into reviewed portfolio case studies. Phase 1 provides deterministic
local simulated jobs. Phase 2 adds public repository discovery, a durable local
registry, and explicit approval Issue delivery. No paid APIs, model downloads, or
inference hardware are required. Issue creation requires a GitHub token.

Building and redesigning the main portfolio website (`cbertrand451.github.io`)
remain separate work. The agent builds reviewed project packages, stages scoped
draft PRs on explicit request, and verifies authorized manual publication. Local
`analyze` produces a bounded technical inventory without executing source.
Explicit source, discovery, orchestration and publication commands contact GitHub;
deployment verification also reads the authorized Pages URL. Explicit `--shared`
operation persists state and stage artifacts to the configured private repository.

Production project pages are subpages of `https://cbertrand451.github.io/`, hosted
in `cbertrand451/cbertrand451.github.io` with the main portfolio. Gallery cards
will link to those subpages. Building the homepage in a separate coding project
does not require separate production websites for individual projects.

## Setup

Python 3.11+ on Linux, macOS, or Windows:

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install -e '.[dev]'
pytest
```

## Preview a case study (Phase 7a–7b)

Try a clearly labeled synthetic example without AI or GitHub credentials:

```bash
python -m portfolio_agent case-study-demo --output .portfolio-agent/case-study-demo-v1
python -m portfolio_agent preview-case-study .portfolio-agent/case-study-demo-v1
```

Open `http://127.0.0.1:8765/`; stop with Ctrl+C. Use a new output directory for
each build. Real project builds require a completed content-approved generation
task with case-study scope. See the [case-study guide](docs/case-studies.md) for
Windows commands, layout editing, approval requirements and GitHub CI artifacts.
Phase 7b adds declared-stack blocks, a source-file walkthrough and optional
draft-bound author context, which remains explicitly unreviewed.

Phase 7c adds optional real Chromium validation, desktop/mobile screenshots and
separate package-bound design approval/rejection. See the
[design-review guide](docs/design-review.md) for setup and GitHub test artifacts.

## Explore the pixel-art workshop (Phase 8a)

Five repository skills now support visual direction, declarative PNG/sprite
generation, accessible interactions, layered world composition and evidence-bound
refinement. See [pixel-art capabilities](docs/pixel-capabilities.md) for the free
headless workflow and [upstream evaluation](docs/pixel-tool-evaluation.md) for the
five reviewed tools. Persistent references live in `visual-library/`. Interactive
project worlds use `project-scene-demo --world FILE` or the approved-content
`build-project-scene --world FILE`; legacy scenes and approval gates remain supported.

```bash
python -m portfolio_agent scene-demo --output .portfolio-agent/workshop-v1
python -m portfolio_agent preview-scene .portfolio-agent/workshop-v1
```

Open `http://127.0.0.1:8768/`. This original scene study has shared design tokens,
a desk-lamp toggle, keyboard-accessible scene links and three bundled synthetic
case studies. It requires no AI and creates no approvals. See the
[pixel-world guide](docs/pixel-world.md) for contracts, testing and remaining work.

Phase 8b adds pixel-art hero lettering, PNG/JPEG title/scene imports, a versionable
reference library and exact-revision replacement while preserving originals.
The [artwork guide](docs/artwork.md) includes commands and the local mock-generation
boundary. Descriptions and subheaders retain normal readable fonts.

Phase 8c adds project scenes with original terminal, notebook and configuration
compositions, source-bound hotspots and a bundled case-study reader. Try
`python -m portfolio_agent project-scene-demo --output .portfolio-agent/project-v1`,
then `python -m portfolio_agent preview-project-scene .portfolio-agent/project-v1`.
See the [project-scene guide](docs/project-scenes.md) for real approved-source builds
and custom-art bindings. Designs remain proposed and unpublished.

Phase 8d adds independent scene visual review with real browser evidence and
durable local/shared decisions. Use `prepare-scene-review`, `scene-review`,
`approve-scene-design` or `reject-scene-design` with an approved-content scene.
See the [scene-review guide](docs/scene-review.md) for inspection and exact-package
approval. Design approval does not publish anything.

## Preview an independent gallery card (Phase 9a–9c)

```bash
python -m portfolio_agent card-demo --output .portfolio-agent/card-v1
python -m portfolio_agent preview-card .portfolio-agent/card-v1
```

Open `http://127.0.0.1:8770/`. Real `build-card TASK_ID --output PATH` builds require
a completed, content-approved generation task with card scope. Card packages have
their own manifest, editable layout and verification; they do not rebuild case
studies. Styles remain provisional pending the separate main-website design.
See [gallery-card packages](docs/cards.md) for scope, previews and remaining work.
The current collectible layout centers the title and supports descriptions at
the bottom or below the card, preserved artwork and reviewed source indicators.
`validate-card` saves Chromium screenshots; [card design review](docs/card-review.md)
records independent, exact-package approval/rejection without publishing.

## Prepare a website update for review (Phase 10a)

`prepare-publication --destination SITE_CHECKOUT --card APPROVED_CARD --output NEW_BUNDLE`
prepares a local change bundle without modifying the website. Add `--reader` or
`--scene` for the independently approved case-study target. Manual edits, unowned
collisions and missing managed files produce conflicts. `check-publication-plan`
revalidates the exact source approvals, payloads and destination preconditions.
See [publication planning](docs/publishing.md) for the output contract and commands.
Phase 10b adds `prepare-publication-pr`, read-only `open-publication-pr` previews
and explicit `open-publication-pr --apply` for a create-only review branch and
draft PR. It rechecks the base revision and uses a durable PR reservation for
recovery. See [draft PR preparation](docs/publication-prs.md).
Phase 10c adds [final authorization and publication evidence](docs/publication-releases.md):
exact-commit CI-bound approval/revocation, protected human-merge observation and
static Pages byte/navigation checks. Live qualification remains pending.

## Remember feedback and refine selected content (Phase 11)

`feedback-history`, `record-feedback` and `style-brief` preserve explicit scoped
preferences. The built-in baseline carries the user's detailed pixel-art/card
direction. Artwork requests can freeze a brief with `--style-brief`; the current
mock remains a placeholder renderer.

`plan-update` compares approved analysis revisions for explicitly selected targets.
`enqueue-update --plan-sha256 DIGEST` queues only affected targets. Adding
`--baseline-task` preserves unaffected content selections while refreshing their
evidence. New jobs still need execution, content, design and publication decisions.
`content-quality` reports transparent evidence-selection metrics. See
[feedback and targeted updates](docs/feedback-and-updates.md) for commands and limits,
and the [rollout checklist](docs/qualification.md) for remaining live qualification.

The [installed-wheel qualification](docs/qualification.md#qualify-an-installed-distribution)
checks packaged CLI/modules/resources, feedback, deterministic refinement and optional
desktop/mobile Chromium behavior independently of the editable source checkout.

## Simulate a workflow

Run commands from the repository root. Each invocation reopens the same database.
Copy the `id` printed by `enqueue` into the subsequent commands:

```bash
portfolio-agent enqueue cbertrand451/example --key initial-v1
portfolio-agent status
portfolio-agent ready TASK_ID
portfolio-agent run
portfolio-agent status
portfolio-agent approve TASK_ID
portfolio-agent run
portfolio-agent audit
```

The flow is `QUEUED → READY → analyze → approval wait → READY → render → COMPLETED`.
An approval wait consumes no worker. Enqueue another repository and mark it ready
to see it progress while the first waits. `ready` approves initial execution;
`approve` approves a pending stage. Neither command executes work directly.
`reject TASK_ID` cancels a non-running, non-terminal task. Invalid or repeated
decisions fail with exit code 2 without changing state.

```bash
portfolio-agent enqueue cbertrand451/another --key demo-v1 --priority 5 --fail-once
portfolio-agent ready TASK_ID
portfolio-agent run --max-steps 1
portfolio-agent status
# After available_at (Unix timestamp), invoke run again to process the retry.
portfolio-agent run
```

`run` drains eligible work until idle, a step limit (default 100), or its configured
time budget. It never sleeps waiting for a retry or approval. Run it again after
an approval or when a retry becomes due. The CLI is a local trusted-user tool,
not a GitHub command handler or a background service. `python -m portfolio_agent`
is an equivalent entry point.

Configuration is optional:

```bash
portfolio-agent --config examples/config.json --state .portfolio-agent/demo.sqlite3 status
```

All relative paths resolve from the current working directory. Unknown configuration
keys and out-of-range values fail validation. Do not put credentials in configuration.
JSON output goes to stdout; structured event logs go to stderr. The SQLite audit
is authoritative and survives restarts. State is local and ignored by Git.

## Structure

```text
src/portfolio_agent/
  config.py       Pydantic configuration and JSON loading
  models.py       Task, audit, snapshot, and transition rules
  store.py        StateStore protocol and SQLite transactions
  scheduler.py    Queue, ownership, decisions, retry, and recovery policy
  worker.py       Pure simulated stage execution
  execution.py    Bounded child processes, parent heartbeats and graceful yield
  artifacts.py    Validated immutable local/private-GitHub result storage
  checkpoints.py  Owner-fenced prepared result references and recovery
  logging.py      Allowlisted JSON events
  cli.py          Local command interface
  github.py       Bounded public GitHub REST adapter
  discovery.py    Repository registry and duplicate-safe approval Issues
  commands.py     Strict command parsing and explicit user allowlist
  projects.py     Project lifecycle and atomic local command decisions
  demo.py         Isolated offline registry/Issue fixture
  ingress.py      REST-verified comment intake and durable response delivery
  shared.py       Conditional private GitHub snapshot storage
  database.py     Local/shared whole-database transactions and validated bootstrap
  outbox.py       Atomic generation-aware task wakeups
  dispatch.py     Leased Actions dispatch and missed-wakeup reconciliation
  actions.py      Trusted-context entry point for inactive workflow examples
  analysis.py     Bounded local inventory and evidence-backed manifest declarations
  source.py       Public commit-pinned GitHub trees/blobs with integrity checks
  evidence.py     Shared typed evidence and duplicate-key JSON checks
  structure.py    Static Python/import, notebook and Dockerfile findings
  job_models.py   Frozen source, target, runtime and policy identities
  jobs.py         Approved analysis jobs and durable report wrappers/references
examples/         Non-secret example configuration
tests/            Deterministic unit and local integration tests
docs/             Architecture, state machine, security, and roadmap
.github/workflows/tests.yml
```

## Discover public repositories (Phase 2)

Copy `examples/discovery.json` to `discovery.local.json` and set your account,
Issue destination, agent source repository, exclusions, and optional mentions.

```bash
portfolio-agent --config discovery.local.json discover
portfolio-agent --config discovery.local.json registry
portfolio-agent --config discovery.local.json notify
```

Review the preview before providing `GITHUB_TOKEN` and explicitly running
`notify --apply`. Creating Issues may notify repository subscribers. The source
and destination repositories are excluded, and mentions are disabled by default.
Issues do not approve generation or accept commands yet. See the
[discovery guide](docs/discovery.md) for permissions, Windows usage, failure
recovery, and the requirement to share one durable local database.

## Implemented and planned

The [master specification](docs/master-specification.md) defines the complete
product target, including primary pixel-art Design 1 and preserved pegboard
Design 2. It describes future capabilities as well as completed foundations;
the implementation status below and the roadmap distinguish the two.

Implemented: typed models, explicit transitions, initial and stage approvals,
priority/FIFO selection, repository-scoped idempotency, single local worker claim,
checkpoint persistence, bounded retries, expired-claim recovery, atomic audit,
JSON logging, CLI simulation, and test CI on Python 3.11–3.13.
Phase 2 adds paginated public discovery (including empty repositories), explicit
exclusions, stable-ID registry persistence, previewed Issue requests, durable
notification reservations, reconciliation after ambiguous failures, and mocked
GitHub adapter/integration tests.

Phase 3 now includes the command parser, explicit user allowlist, persistent project
decisions, replay protection, scoped simulated tasks, and atomic decision/enqueue/audit
commits. Try the [Windows testing walkthrough](docs/local-testing.md) for automated
checks and an isolated interactive demo. Phase 3c adds REST-verified GitHub comments,
read-only intake previews, durable confirmation/error responses, and conservative
reconciliation after uncertain writes. Follow [GitHub command testing](docs/github-commands.md).
Intake uses the selected database. Explicit operation remains the default; optional
inactive Actions templates are available for reviewed activation. See the
[command contract](docs/issue-commands.md).

Phase 4a adds a bounded private GitHub snapshot backend with conditional writes,
checksums and conservative recovery after ambiguous saves. `shared-status` is an
explicit read-only inspection command. Phase 4b connects all application tables to
an opt-in `--shared` runtime, with validated `shared-init` bootstrap, no local
fallback, conditional commits and fenced worker claims. Local SQLite remains the
default; no state is automatically uploaded. Follow [shared runtime setup and
testing](docs/shared-runtime.md) and the [Phase 4 plan](docs/orchestration.md).

Phase 4c adds atomic dispatch generations, leased bounded dispatch, periodic
reconciliation and inactive worker/comment/sweep templates. No live workflow or
schedule is enabled. See [dispatch testing and activation](docs/dispatch.md).

Phase 4d adds supervised stage processes, owner-fenced heartbeats, budget/cancellation
continuation and immutable durable stage results with crash recovery. Follow
[worker execution and Windows testing](docs/execution.md); live activation remains pending.

Phase 5a adds local file/language inventory, Python/Node dependency declarations,
hashed evidence and explicit unknown fields. Try:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent analyze cbertrand451/portfolio-agent --source .
```

See [repository analysis and testing](docs/analysis.md). Queued workers remain
simulated for legacy tasks; explicit Phase 5d jobs use real approved analysis.

Phase 5b adds explicit `analyze-github OWNER/REPO --ref BRANCH_OR_SHA`, with public
identity checks, pinned commit/tree/blob verification and capped read-only requests.
Use `--config examples/analysis-github.json` for a smaller selection. See the
[GitHub source walkthrough](docs/analysis.md#public-github-source-inspection-5b).

Phase 5c adds version-2 reports with static Python imports/definitions and candidate
local-module links, notebook summaries and basic Dockerfile declarations. Inspect
the `structure` field; [structural evidence](docs/analysis.md#structural-evidence-5c)
explains parser limits and the distinction between declarations and runtime behavior.

Phase 5d adds `enqueue-analysis`, scoped `bind-analysis --apply` for unstarted tasks,
and `analysis-report`. Approved jobs run real pinned inspection, persist compact
report references and pause for report review. See the
[Windows analysis-job walkthrough](docs/analysis-jobs.md). Snapshot version 2 is
opt-in with backups; legacy tasks and stage artifacts remain compatible.

Phase 6a adds `draft-preview --analysis-file PATH` or `draft-preview --task TASK_ID`,
with an offline mock provider, evidence-linked summaries/outlines and explicit
clarification questions. No AI setup is needed yet. See
[generation testing and later model setup](docs/generation.md).

Phase 6b adds explicit loopback Ollama/llama.cpp adapters and `provider-health`.
Mock remains the default. Local inference requires a manually installed runner
and selected model; the agent performs no downloads. Follow the
[local inference setup](docs/generation.md#local-inference-setup-6b).

Phase 6c adds `benchmark-provider` with fixed synthetic projects, bounded repeated
trials, latency/identity records and separate schema/usefulness checks. Version-2
previews include evidence-linked narrative paragraphs. An explicit Ollama CPU
option supports fallback diagnostics. See [benchmarking and quality](docs/generation.md#repeatable-benchmarks-and-quality-checks-6c).

Phase 6d adds separate `enqueue-generation` jobs from approved real analysis,
immutable saved drafts, supervised workers and digest-bound `approve-content`.
Read drafts with `generation-draft`. Snapshot version 3 is explicit with local
backups/shared history; content approval never publishes. Follow the
[durable generation and review walkthrough](docs/generation-jobs.md).

A bounded [GitHub-hosted inference benchmark](docs/hosted-inference.md) provisions
pinned Ollama/Qwen weights on an ephemeral CPU runner, saves a small report and
requires no laptop service. The inactive worker template supports the same opt-in
profile. Shared workflow activation and model qualification remain separate checks.

Planned: live end-to-end publication qualification, broader model/editorial
validation, feedback/targeted refinement, private repositories and advanced tooling (11).

Read [architecture](docs/architecture.md), [scheduler and state machine](docs/scheduler.md),
[development and testing](docs/development.md), [security](docs/security.md), and
[roadmap](docs/roadmap.md). Phase 2 is implemented for review; live discovery and
notification settings must be confirmed before creating approval Issues.

## License

[MIT](LICENSE). Free to run locally. Future GitHub Actions usage must fit the
account's free allowances; hosted runner capacity and model performance are not
guaranteed. No paid service will be a required dependency.

## Automatic design drafts

The [automatic design workflow](docs/automatic-designs.md) connects pinned public
repository inspection, the hosted model, source palettes, saved pixel preferences,
original drawing recipes and browser-checked preview artifacts. New designs keep
Pixelify Sans while choosing project-specific layouts. The final basketball design
is preserved in [its archive](docs/pilot-previews/illini-basketball-final-v1/).
Model quality qualification and human review remain separate from publication.
