# Security and permissions

## Phase 10b publishing boundary

The [draft-PR publisher](publication-prs.md) requires a separate environment-only
`PORTFOLIO_PUBLISH_TOKEN`. Remote writes require explicit `--apply`; preparation
and previews perform remote reads only. Destination numeric ID, authenticated user
ID, approved packages and base revision are rechecked. The writer uploads only the
verified plan payloads, creates a dedicated review branch and opens a draft PR.
It provides no ref-update, force-push, auto-merge or deployment operation. PR POSTs
have durable reservations and conservative identity-bound reconciliation. Tests
mock all remote publishing writes; no live publisher workflow is activated.

## Phase 10c finalization boundary

Phase 10c's [final authorization](publication-releases.md) is a separate exact-commit
decision with named CI/App identities. Merge remains human-controlled; the agent
observes it and records only matching results. Public Pages verification sends no
API token or cookies, follows no redirects and accepts only the authorized
`OWNER.github.io` host/path. It records exact static-output evidence, not continuous
availability or full-site browser approval. No finalization command writes to GitHub.

## Local foundation

Phase 1 requires no GitHub tokens, secrets, API calls, repository clones, or
LLM inference. Simulated jobs never execute repository code, subprocesses,
HTML, or JavaScript. Repository identifiers are validated as `owner/name`.
Configuration rejects unknown fields. Treat the state database as trusted local
application data, keep it outside version control, and protect its directory
with operating-system permissions. It is neither encrypted nor tamper-evident.
Backups and SQLite journal files need the same access controls.

The local CLI is a trusted operator interface; do not expose it as a remote endpoint.
An actor field alone is not authorization. Phase 3c refetches comments and authors
through GitHub's fixed-host HTTPS REST API and applies a narrow configured allowlist.
Any future webhook transport must establish provenance or independently refetch
GitHub data; it must not trust an actor or body supplied in a payload.
Reject untrusted Issue content as instructions to execution tools.

CI uses `contents: read`, disables checkout credential persistence, runs on
standard Ubuntu runners, and never requests secrets. It does not use
`pull_request_target`, create Issues, push branches, or deploy. Future scheduled
jobs must keep discovery permissions separate from generation and publishing.
A GitHub App with narrow repository permissions is planned for private content;
its exact permission matrix must be designed with those adapters.

Future safeguards: bounded repository reads; secret and binary exclusion;
structured, schema-validated LLM outputs; sandboxed output validation; explicit
asset and publishing approvals; public-content sanitization for private source;
manual-edit hash/conflict detection; and PR-only publication. These are design
requirements, not features implemented in Phase 1. The self-generation operation
must require explicit approval and filter its own generated commits/events to
prevent recursive triggers.

## Phase 2 network boundary

Public discovery reads metadata from `api.github.com`; it never clones, reads source
files, executes repository code, or includes descriptions/README content in Issues.
Only `notify --apply` creates Issues. The destination must be public, unarchived,
and Issue-enabled. The agent source and Issue destination are always excluded from
generation candidates. Optional mentions are validated usernames and disabled by
default. Issue comments are untrusted and cannot authorize execution in Phase 2.

The token is read only from `GITHUB_TOKEN`; grant metadata read and Issues read/write
on the destination. Do not store it in configuration or logs. Requests use a fixed
HTTPS host, existing proxy/CA trust, explicit API version, bounded response size,
and a socket timeout. Redirects are disabled to avoid forwarding credentials.
Failures emit fixed safe codes. Listing and Issue delivery use no automatic retries.
CI continues to use mocks with no Issue permission, secrets, or live remote writes.

Keep one durable local database and its backups protected. Notifications reserve
their identity before posting; uncertain outcomes require reconciliation. Never
erase a reservation/database just to retry a POST. Independent databases cannot
provide cross-machine duplicate prevention. Private repositories, automatic
dispatch and self-generation remain out of scope. Remote command processing requires
an explicit operator invocation against this same database.

## Phase 3 trusted local decisions

The command service now requires an explicit user allowlist and binds decisions to
a persisted linked approval Issue. It rechecks current repository eligibility,
rejects comment identity conflicts, and commits state, queue and audits atomically.
The local `command --actor` flag is trusted operator input, not authentication.
Do not expose this CLI as a remote endpoint or accept actor values from unverified
payloads. For remote commands use `ingest-comment`, which accepts lookup IDs only
and verifies the author, Issue association, and unedited body through GitHub.

No Phase 3 command authorizes publication. Defer/ignore preserve outputs and cannot
interrupt running work. Phase 3 migration backups contain local state; protect
them along with the live database. The offline demo uses synthetic metadata and
never contacts GitHub or modifies real notification reservations.

## Phase 3c REST intake and responses

The remote adapter rejects unrelated/unlinked Issues, pull request comments,
closed or locked Issues, edited comments, and unauthorized users. Bot comments
and ordinary discussion are ignored. Generation requests also recheck live source
metadata for stable identity, public visibility, exclusions, fork/archive policy,
and account ownership. An inaccessible or renamed source fails closed.

Decision and response intent commit together. Only configured, authorized requests
receive responses; unauthorized requests are rejected locally without reply spam.
Response markers are accepted for reconciliation only alongside the exact stored
body, correct Issue URL, and verified responder's numeric GitHub ID. A reservation
commits before POST; uncertain delivery is never blindly repeated. Token identity
changes cannot adopt another sender's response. Delivered comments are never
automatically recreated after deletion or manual editing.

This increment supports personal access tokens and GitHub App user access tokens
that can resolve the authenticated user through `/user`. GitHub App installation
tokens and Actions `GITHUB_TOKEN` automation are not configured here. Credentials
remain in `GITHUB_TOKEN`, never in JSON or command-line arguments. Preview performs
remote reads only; `ingest-comment --apply` and `deliver-comment` can post replies.
See [GitHub testing](github-commands.md) for permissions and recovery.

## Phase 4a shared storage boundary

The optional snapshot adapter only targets an explicitly configured private,
unarchived, non-fork repository and existing dedicated branch. Public state
repositories are rejected; no repository or visibility is changed automatically.
The file path is fixed, branch names are restricted, and the existing fixed-host
HTTPS adapter retains its redirect, timeout and response-size controls.

Database bytes are bounded and checked against their SHA-256 and Git blob identity.
The storage layer treats them as opaque; Phase 4b's materialization layer validates
SQLite integrity and application schema versions before executing policy. Checksums detect corruption;
they are not a substitute for repository access controls. Treat backups and Git
history as trusted application data and never include credentials in state.

The read-only `shared-status` command does not upload local data or switch runtime
storage. The conditional-write library uses an explicit previous blob SHA, stops
on stale versions, and does not retry uncertain saves. Tokens need Contents write
only on the chosen state repository; existing Issue permissions do not grant that
scope. Automatic Actions runs and dispatch are not enabled by this storage adapter.

## Phase 4b validated shared runtime

Shared mode requires explicit `--shared`; no shared read/save failure falls back to
local state. Every unit of work uses a fresh temporary database, rejects unsupported
table/column/key inventories, views, triggers, virtual tables, custom indexes,
foreign keys and defaults, checks complete schema families and versions, runs
SQLite integrity checks and validates core ownership/registry/project/receipt data.
Trusted schema is disabled on connections. Source import uses a read-only SQLite
backup and never changes the original database.

Claims and side-effect reservations are published conditionally before execution
or HTTP, and an expired claim cannot start a worker after a slow commit. Finish
rechecks authoritative ownership and lease. A failed/uncertain save stops execution,
does not emit success telemetry, and is not automatically replayed. Shared bootstrap
refuses overwriting existing remote state. Local migration backups remain local;
shared migrations preserve their preceding Git revision. The configured state
repository and its history remain trusted confidential application data.

Phase 4d adds worker heartbeat/cancellation and durable result artifacts. Workers
stay simulated; no publication or Actions workflow is enabled.

## Phase 4c dispatch and Actions context

Wakeup generations commit atomically with eligibility. Workflow dispatch requires
shared mode and explicit apply, a confirmed live dispatch lease and a fixed trusted
repository/workflow/ref from validated configuration. Expired or replaced owners
cannot acknowledge another attempt. Retry/backoff and grace bounds prevent tight
retry loops; exhausted pending generations need explicit operator reset. Duplicate
workflow starts are possible after uncertain HTTP, but cannot bypass task approval
or the shared ownership claim.

Inactive templates use Contents-read workflow permissions, trusted-ref checkout,
no checkout credential persistence and an explicit activation variable. The Actions
entry point validates event/repository/ref context before API calls; raw comment
text and actor claims are never shell inputs. Worker/sweep jobs get state and
dispatch credentials separately; only intake gets an Issue user token. Custom
state/dispatch token variables have a legacy GITHUB_TOKEN fallback for manual use.
There is no publishing credential or untrusted PR code execution in these templates.

The outbox is a separate version-1 schema; local migration backs up existing state
before adding it, and shared snapshots preserve previous Git revisions. Incomplete
or invalid outbox state fails closed. Sweeps repair committed work, not missing or
failed uncommitted intake events. See [dispatch](dispatch.md).

## Phase 4d worker results

The CLI supervises trusted simulated stages in child processes, with parent-only
storage access, bounded JSON results, owner-fenced renewal and termination on lost
or uncertain ownership. Known credential environment variables are stripped before
stage execution; this is defense in depth, not an OS sandbox. No untrusted code
or descendant-process isolation is provided. See [execution limits](execution.md).

Immutable results live beside local state or in the configured private state
repository. Hash/size/schema and stage-input validation precede owner-fenced
prepared reference commits. Only a registered matching result can be reused after
a crash; stale blobs grant no progress. Shared migrations preserve history and
local migrations create backups. No artifact content or raw exception text is
logged. Local state and artifact directories, private repository history and its
credentials remain trusted confidential data.

## Phase 5a local inspection

`analyze` reads an explicit local folder with bounded traversal and file reads.
It never executes source, scripts, tests, Git hooks or subprocesses, installs
dependencies or follows dependency URLs. Links/reparse points and special files
are skipped; containment and file identity/size/time checks reject observed changes.
Known secret/cache/state paths are excluded before content reads. No raw source,
dependency values/URLs or parser errors enter the report. This is a fixed exclusion
policy, not a complete secret scanner or hostile-filesystem sandbox.

Local analysis bypasses task storage and GitHub clients and rejects `--shared` and
`--state`. The operator's repository label does not verify source ownership or
public visibility. Hashes cover reported inputs, not an atomic Git revision.
Review reports before sharing. Scheduled stages remain simulated; see
[analysis boundaries](analysis.md) for limits and the integration plan.

## Phase 5b public source reads

`analyze-github` is an explicit read-only command. Ref resolution happens once;
tree/blob requests use validated SHA-1 object IDs on the fixed GitHub API host.
Visited trees and downloaded blobs are checked against Git's object format. Commit
binding is trusted to GitHub HTTPS, not independently authenticated by signatures.
The adapter rejects private/mismatched sources and rechecks public visibility and
numeric repository identity after acquisition. It does not extract files or follow
symlink, submodule, dependency or LFS URLs. Source data remains in bounded memory.

Source credentials use `PORTFOLIO_SOURCE_TOKEN`, with the manual `GITHUB_TOKEN`
fallback; no credential is required for public resources. Keep permissions to read
access. The command has request/deadline and existing file/byte/entry caps, emits
safe failures without partial reports, and makes no task-state writes or uploads.
Exclusions remain conservative rather than complete secret sanitization. Future
worker integration must bind source/contract identity to prepared checkpoints.

## Phase 5c static parsers

The structural collector parses bounded text using Python AST/JSON and a narrow
Dockerfile declaration reader. It never imports a target module, evaluates source,
executes a cell or builds/runs a container. Literal source strings, notebook
outputs, Docker commands/environment values and private image names are not copied
into findings. Every fact carries hashed file evidence; candidate imports are not
trusted runtime resolution. Ambiguity and unsupported syntax are explicit.

File/byte limits, fact/node caps and cooperative deadlines apply. AST/JSON allocation
precedes node-count validation, so the standalone in-process parser is not an OS
resource sandbox. Parse errors emit safe codes without source diagnostics. Analysis
contracts advance to version 2 and bind parser runtime; existing task checkpoints
retain their legacy hashes. Phase 5d introduces an explicit new analysis-job identity.

## Phase 5d approved analysis

Only explicitly opted-in tasks use real source inspection. Public source is pinned
before execution approval. Issue/project tasks require trusted explicit binding,
preserving existing target scopes and repository identity. Binding rechecks current
task eligibility/receipts/scope and atomically signals READY continuation. Snapshots
upgrade explicitly to version 2 with backups/history; older agents must be updated.

Source credentials/API objects remain in the parent. The child receives bounded
captured bytes and metadata, with existing token stripping and stage supervision.
The parent validates report source/policy/runtime, captured hashes, evidence and
fingerprints before storing a wrapper. Queue outputs contain only its immutable
reference. Corrupt/incompatible prepared results stop instead of triggering a
silent rerun; unregistered orphan blobs are ignored. No page, model or publication
executes. See [analysis-job boundaries](analysis-jobs.md).

## Phase 6a provider boundary

Only an offline mock is configurable. Provider output is untrusted structured JSON
selecting bounded, known evidence IDs; arbitrary prose, extra fields, duplicate
keys, invalid identifiers and widened task targets are rejected. Rendered claims
come from the parent catalog. Raw repository bodies and script commands do not
enter that catalog. All unknown fields remain clarification questions. Safe error
codes omit raw provider/input diagnostics. Byte/count caps and a cooperative
deadline apply; synchronous calls are not forcibly interruptible in this increment.

Imported reports are consistency-checked unapproved inputs, not authenticated
source. Task previews additionally require a completed approved real analysis and
its validated immutable artifact. Neither route writes state, creates generation
jobs or authorizes content publication. Model transport, process isolation and
durable draft approval remain future increments; see [generation](generation.md).

## Phase 6b local transport

Opt-in local providers require a model and explicit loopback HTTP endpoints.
`localhost` is normalized to a literal address; no proxy, environment credential,
redirect, download, tool or fallback is used. Model availability is checked before
inference. Known remote Ollama entries and `-cloud` names are rejected; operators
must also disable runner cloud features. A local URL cannot authenticate a server's
execution policy. Model identifiers/aliases are configuration, not weight hashes.

Socket timeouts and an absolute-deadline shutdown watchdog bound local HTTP I/O,
including slow headers/chunks. Response envelope and content limits apply before
the existing strict fact/schema validator. Diagnostics omit raw backend bodies.
Disconnecting does not guarantee cancellation of backend GPU/CPU work. Generation
remains an explicit unreviewed preview; durable worker supervision is pending.

## Phase 6c benchmark and narrative boundaries

Benchmark inputs are fixed synthetic bytes, including hostile README text and
stored notebook output. They run through normal bounded analysis without source
execution, task-state access or model downloads. Count/time limits bound trials;
skipped/failed attempts remain explicit in a safe JSON report. Only allowlisted
backend counters, model digest/version and fixed error codes are retained, never
raw provider replies or source bodies. Benchmark success is not publication
approval, production model selection or a complete factuality guarantee.

The decoding schema narrows model output to known IDs and the exact request hash;
independent validation handles unsupported/ignored schema features. Version-2
narrative paragraphs use exact validated claim sentences and retain fact-ID
references. They introduce no unauthenticated free-form model assertions. The
optional Ollama GPU-layer setting affects only the explicit inference request.

## Phase 6d durable content boundaries

Only completed approved real analysis may seed a generation job. Frozen scope
cannot widen the analysis targets. New snapshot-version-3 validators preserve the
parent task/report identity and require a matching reviewed-draft digest before
generation completion. The trusted local `approve-content` command validates the
exact artifact and records content approval; generic `approve` cannot bypass it.
Approval never authorizes publishing or changes the source analysis approval.

Workers inherit existing credential stripping and process/lease/deadline controls.
They receive validated analysis, not source/state API clients. Returned drafts are
untrusted until the parent independently replays IDs and compares all content and
evidence. Registered prepared receipts govern recovery; orphan blobs do not.
Model digests are checked when observable, with existing backend trust limits.
Shared saves remain conditional and uncertain commits require reconciliation.
See [generation/review recovery](generation-jobs.md) for migration and limits.

## Phase 11 feedback and refinement boundaries

Only explicitly supplied trusted-CLI feedback enters the append-only preference
history; source files, model replies and Issue text are not automatically promoted
into preferences or approvals. Whole-history revisions fence concurrent writes;
shared database validation checks entry hashes, predecessor slots, sequence and
timestamps. Preference values/reference IDs are bounded data, not commands or URLs
to execute/fetch. They grant no authority to edit an existing design or replace art.

Impact plans use validated completed analysis artifacts and numeric repository
identity. Chosen targets cannot widen either source approval. Source/feedback/
generation-policy/baseline changes invalidate the plan, and feedback is checked
again inside the enqueue transaction. Section-preserving jobs pin an earlier
approved scoped baseline and an exact selection. Their child results must match
the independently replayed selection; old approvals never transfer to a new draft.
Unsupported retained claims fail rather than being guessed. Quality scores cover
bounded evidence selection only and never grant approval or publication authority.
See [feedback and updates](feedback-and-updates.md).

## Explicit hosted provisioning

The hosted helper is opt-in for GitHub Ubuntu x64 manual runs or the explicit
benchmark validation branch, not PR events or ordinary developer CLI commands.
It provisions a fixed archive/model profile into an owned temporary folder,
checks checksums before use, disables cloud features, strips credentials from
setup/server subprocesses and cleans up only its own process group. It uses no
global installation, persistent model cache or raw-log artifact upload. Benchmark
permissions are Contents read and require no application secrets. A verified
download and successful smoke test do not qualify model output or activate shared
automation; see [hosted inference](hosted-inference.md).
