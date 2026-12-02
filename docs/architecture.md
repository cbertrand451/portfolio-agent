# Architecture and decisions

For the Phase 10a publishing boundary, see [publication planning](publishing.md).
Approved packages feed a read-only destination planner with independent card and
case-study ownership. Immutable bundles hold preconditions and proposed operations;
authoritative rechecks reconstruct them before future publishing actions. This
boundary performs no website, Git, PR or deployment write.

## Scope and boundaries

The system separates deterministic orchestration from execution. Phase 1 proves
policy with a simulated worker; the same scheduler accepts a transactional
`StateStore` contract without depending on SQLite queries. It does not pretend
that a local database survives ephemeral GitHub-hosted runners.

```mermaid
flowchart LR
    CLI[Trusted local CLI] --> Scheduler
    Scheduler --> Models[Validated models and transitions]
    Scheduler --> Store[StateStore transaction contract]
    Store --> SQLite[Local SQLite snapshot]
    Scheduler --> Worker[Pure simulated worker]
    Scheduler --> Events[Committed JSON events]
```

1. The CLI validates configuration and submits explicit user decisions.
2. The scheduler atomically claims a task and returns a detached task copy.
3. Execution occurs outside the storage transaction.
4. The scheduler checks ownership and atomically commits output, checkpoint,
   transition, and audit. It releases the claim after every stage.
5. The run loop immediately checks for another eligible task. Approval never
   holds the worker; a later approval only marks the task ready.

## Decisions and tradeoffs

- **Python 3.11+, Pydantic 2, JSON:** small dependency surface, typed schemas,
  rejection of unknown fields. JSON avoids YAML parser ambiguity. No framework
  or orchestration service is needed for the prototype.
- **SQLite snapshot:** a single versioned JSON document keeps the persistence
  adapter understandable. `BEGIN IMMEDIATE` serializes read/modify/write across
  processes on one machine. Task data and audit commit together; failed
  transactions roll back. The whole snapshot is rewritten per transaction, so
  this is intentionally unsuitable for large histories or distributed workers.
- **Single logical claim:** at most one RUNNING task in the database. Unique
  ownership tokens fence stale results; leases allow restart recovery. Tokens
  protect commits, not arbitrary external side effects. Exactly-once external
  execution is not claimed.
- **Stage checkpoints:** the checkpoint is the next stage index; simulated output
  is keyed by stage index and name. Approval stages advance the index when the
  request is checkpointed, then block until an explicit decision. No generated
  output or approved asset exists yet.
- **Deterministic ordering:** highest integer priority first, original enqueue
  sequence breaks ties. This favors finishing older tasks; sustained high
  priority work may starve lower priorities. Aging/fairness is a Phase 4 decision.
- **Bounded retry:** exponential backoff, configured cap, no jitter for repeatable
  simulation. The retry allowance is per task across stages and recoveries.
  Exhausted tasks terminate FAILED. Manual `/portfolio retry` is planned, not
  implemented; a new explicit idempotency key can start a separate local task.
- **Audit before telemetry:** database events commit atomically with state.
  stderr events emit after commit and may be missing if the process crashes in
  that gap; the audit remains the source of truth.

## Persistence evolution

`StateStore.transaction()` must provide isolation, atomic commit, rollback, and
schema validation. Backends must reject unsupported versions rather than reset
state. Phase 1 has no migrations; back up the database before future schema changes.
The adapter is synchronous, with a bounded 30-second SQLite lock timeout. Disk
failure or corruption fails closed and requires operator investigation.

Phase 4 must choose genuinely shared persistence accessible from separate runners,
with conditional writes, ownership fencing, artifact storage, and an atomic outbox
or equivalent wakeup mechanism. Actions concurrency alone is not a queue. Runner
artifacts and caches alone are not an authoritative task database. The local
snapshot protocol may need refinement to express remote compare-and-swap safely.

Future generation stages should write immutable, task-specific artifacts and
commit references after validation. A bounded worker needs stage deadlines,
heartbeat/lease renewal, checkpoint compatibility checks, and continuation dispatch.
Phase 4d now bounds trusted simulated stage processes and renews ownership from
the parent. Real inference still needs separate isolation and resource controls.

## Future boundaries

Discovery and Issue adapters will call the application layer after authentication
and authorization. Repository analysis will read bounded data without executing
source. LLM providers (Ollama, llama.cpp, mock) will return schema-validated,
untrusted data through a separate execution interface. Publishing will consume
approved artifacts and create reviewable PRs under an explicit output contract.
Case study and gallery card tasks have independent persisted target scopes in
Phase 3b; execution remains simulated. No website code is generated.

## Phase 2 discovery boundary

The CLI now exposes a separate discovery application service and a bounded GitHub
REST adapter. `discover` records public repository metadata; `notify` previews
Issue requests; `notify --apply` delivers them. Registry, notification, and discovery
audit tables share the local SQLite file but do not alter the Phase 1 task snapshot
or authorize any scheduler task. Stable GitHub repository IDs survive renames.

Issue creation uses a committed local reservation and remote marker reconciliation.
Ambiguous requests remain blocked from automatic re-creation. This is a conservative
single-machine delivery protocol, not a distributed queue or exactly-once remote
transaction. Read [discovery](discovery.md) for operational limits and recovery.

## Phase 3 local command boundary

`ProjectCommands` authenticates no remote event. Its trusted local CLI takes an
explicit actor, applies the allowlist, resolves the linked Issue in the registry,
and validates lifecycle decisions. Comment identity, project state, task enqueue
and initial approval, scope metadata and audits commit in one SQLite transaction.
Scheduler snapshot composition reuses existing validation and transition rules.
No external dispatch or outbox is needed for this local atomic operation. Phase 4
must still solve durable remote state and wakeups.

Separate versioned project tables preserve Phase 1 and Phase 2 schemas. A SQLite
backup precedes first migration of an existing database. Project status/commands
observe simulation progress and record a draft; completion cannot publish anything.
See [Issue commands](issue-commands.md) for replay and cancellation semantics.

## Phase 3 REST boundary

The manually invoked ingress adapter refetches GitHub comments, authors and Issue
metadata before calling the local service. Lookup IDs carry no authority. Preview
only reads; apply commits the decision and response intent in the same SQLite
transaction, using a savepoint to isolate a rejected decision. Remote HTTP occurs
after releasing the transaction. A separate versioned receipt store reserves each
reply before POST and conservatively reconciles ambiguous outcomes by exact body,
Issue URL and responder numeric ID. Delivery-only recovery does not repeat decisions.

This runtime consumes no webhook payload and dispatches no Actions workflow. It uses
one durable local database. Automated transport, remote ownership and reliable wakeups
remain Phase 4 work; the local transaction is not a distributed queue.

## Phase 4a shared storage contract

The first Phase 4 increment implements a bounded, private GitHub-backed snapshot
store with explicit version preconditions. The complete SQLite image is enveloped
with a fresh operation ID and SHA-256 checksum; the Git file blob SHA is the save
precondition. Competing writers conflict instead of overwriting decisions. An
ambiguous write is reread once and remains uncertain unless the exact candidate
can be proven current. The store never reruns application transactions itself.

The adapter is now integrated through Phase 4b's opt-in whole-database boundary.
The [orchestration plan](orchestration.md) tracks the remaining durable dispatch,
lost-wakeup protection and checkpoint artifacts required before Actions deployment.

## Phase 4b application transactions and ownership

Registry, SQLiteStateStore, project decisions, comment inspection and reply delivery
accept the same `Database` boundary. LocalDatabase retains local transactions;
SharedDatabase loads a fresh shared revision into an isolated work file, validates
the SQLite/application format, applies one deterministic transaction and confirms
its conditional remote save before success/telemetry. Read-only work and unchanged
constructor initialization avoid remote commits. A conflict discards the work copy;
there is no implicit callback replay or local fallback.

Shared worker claims commit before execution, are checked for expiry after commit,
and fence result commits with the authoritative owner token/lease. Notification and
reply reservations likewise commit to shared storage before HTTP. Bootstrap/import
is explicit and refuses established remote state. All existing schema versions are
preserved; shared migrations retain prior Git revisions and local mode keeps its
SQLite backups. See [shared runtime](shared-runtime.md) for cutover and recovery.

## Phase 4c wakeup transaction and dispatch boundary

Task snapshot writes now create a dispatch generation in the same transaction
when work becomes READY or enters a changed retry state. The independent version-1
outbox family stores one coalesced queue row and immutable attempt audit rows.
Dispatch leases and attempts commit to shared storage before HTTP; acknowledgements
are fenced and limited to the generation actually sent. A concurrent producer's
new generation survives either an older acknowledgement or an idle-save conflict.

Periodic reconciliation inspects authoritative eligibility, due retries and expired
worker claims. It repairs absent wakeups and accepted dispatches without worker
starts after a grace interval. Retries are bounded/backed off per pending generation;
explicit reset is required after exhaustion. Ambiguous workflow dispatch may repeat,
while actual execution remains fenced by shared task ownership. Notification/reply
POSTs retain their stricter conservative delivery behavior.

Inactive examples cover worker continuation, hourly sweeps and created-comment
intake. A narrow Actions entry point validates trusted repository/ref and event
context; lookup IDs are refetched through REST and grant no authority. Separate
state, dispatch and Issue credentials can keep repository permissions isolated.
No template is copied to active workflows or enabled automatically. See
[dispatch](dispatch.md) for activation boundaries and the uncommitted-event limitation.

## Phase 4d execution and Phase 5a analysis boundaries

CLI `run` supervises stage processes with parent renewal, cancellation and timeout
handling. Immutable result artifacts receive owner-fenced prepared references
before final checkpoints; a new owner can reuse matching prepared results after a
crash. Direct scheduler helpers remain synchronous policy-test tools. See
[execution](execution.md).

Standalone `analyze` inventories a bounded local folder and extracts Python/Node
declarations into typed JSON evidence. It has no task-state, network or execution
dependency and does not alter simulated worker stages. The fingerprint covers
captured inputs, not a verified Git revision. Public source pinning is implemented
in 5b and structural evidence in 5c; worker artifact integration follows separately.
See [analysis](analysis.md).

## Phase 5b source acquisition

`GitHubAnalyzer` resolves a public ref once and traverses nonrecursive Git trees by
object ID. It verifies canonical tree hashes, applies the shared exclusions and
budgets, validates selected blob hashes, and rechecks public repository identity.
Verified bytes feed the same in-memory inventory engine used by local inspection.
No checkout, extraction, task database or code execution is involved. A separate
report contract records repository/commit/tree identity and per-path blob references;
both source kinds share the same inventory engine. Structural enrichment is now 5c;
approved-job artifact integration is implemented in 5d.

## Phase 5c static evidence

Shared typed evidence primitives feed a bounded structural collector during the
existing verified-byte pass. Python AST syntax, notebook cell summaries and a narrow
Dockerfile subset yield safe facts and per-file issues. Candidate import links use
only retained facts and uniquely matching parsed paths; they do not claim runtime
resolution. Local/GitHub analysis reports advance to version 2, binding structural
findings and parser runtime in their fingerprints. Task snapshot/checkpoint versions
remain unchanged in that increment. Standalone inspection executes no source and
advances no task.

## Phase 5d approved analysis jobs

An immutable task descriptor pins source ID/commit/tree, scope, contracts, parser
runtime and policy. Explicit creation/binding upgrades the task snapshot to version
2 with local backup/shared history. Legacy task serialization and prepared-stage
hashes remain compatible. Binding composes scope checks, snapshot update, audit and
READY wakeup in one transaction; it cannot adopt previously executed work.

The parent captures verified source under its lease, then passes only bytes/metadata
to a supervised parser child. The validated report is stored as a separate immutable
wrapper, followed by a small prepared stage receipt and final checkpoint. Restart
uses only a matching registered receipt/report; orphan blobs grant no progress.
Review approval completes analysis without rendering or publication. See
[analysis jobs](analysis-jobs.md) for limits, compatibility and hosted runtime setup.

## Phase 6a structured previews

A separate content provider protocol consumes a bounded catalog projected from an
analysis report. Its strict response selects fact IDs; parent-side validation
renders canonical evidence-linked claims and unknown-field questions. Request
digests bind source, policy, instructions, catalog and provider identity. The mock
is deterministic and entirely offline. File input is unapproved; task input reads
only a completed approved real analysis and preserves its target scope. Previews
write no task state or artifacts, introduce no snapshot/stage migration and grant
no review/publication authority. See [generation](generation.md) for limitations
and the remaining local-inference and durable-generation increments.

## Phase 6b local inference adapters

Explicit configuration selects Ollama or llama.cpp with a required model name.
A factory preserves mock defaults. Local providers check model/server availability
then request nonstreaming schema-constrained fact selections. Preflight and
inference share an absolute deadline. A direct loopback HTTP transport bypasses
proxies, caps request/envelope sizes and uses socket timeouts plus a shutdown
watchdog. No model runner is started or downloaded. Validated output uses the
existing parent renderer; state, checkpoints and publication semantics do not
change. `provider-health` is an independent state-free check. Backend computation
after client cancellation, model quality and hardware budgets need later validation.

## Phase 6c benchmarks and grounded paragraphs

A fixed in-memory synthetic suite runs the ordinary analysis/catalog/provider/
validation pipeline. Case/analysis fingerprints and policy/runtime metadata make
report inputs inspectable. Trials share a command budget, record safe partial
failures, and separate structurally valid responses from useful evidence coverage.
Repeated selection hashes assess exact selection repeatability without treating a
single trial as proof. Backend model digests/versions and token/duration counters
are recorded when available; they are self-reported, not independent telemetry.

Request/preview contracts advance to version 2. Decoding fixes the request digest
and enumerates known fact IDs. Parent validation remains authoritative. Narrative
paragraphs join exact validated claim text with fact-ID references. This adds no
free-form model claims or publication authority. Analysis/task/checkpoint formats
remain unchanged. An explicit Ollama GPU-layer setting permits CPU-only diagnostics
without changing server configuration. Durable generation/review is still 6d.

## Phase 6d durable generation/review

A new immutable generation descriptor references a completed approved analysis
and freezes selected scope, generation policy and content contracts. Explicit
enqueue upgrades snapshots to version 3 with local backup/shared history. Source
tasks remain unchanged; older task/stage serialization and hashes are preserved.

The renewing parent validates and supplies only the analysis report to a spawned
worker. Parent-side selected-ID replay independently validates the returned draft
without inference. Immutable draft wrappers and existing prepared receipts precede
checkpoint progress; restart reuses only registered, matching artifacts. Queue
outputs remain compact references. Separate digest-bound content approval stores
a receipt and signals READY continuation; snapshots require that receipt before
completion. No page render, PR or publication occurs. See [generation jobs](generation-jobs.md).
