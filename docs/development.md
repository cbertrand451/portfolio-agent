# Development and testing

Install the editable package and development dependencies as shown in the README.
No external credentials, services, network access, or model downloads are used
by tests. Dependency installation requires package-index access once.

```bash
ruff check .
ruff format --check .
pytest --cov=portfolio_agent --cov-report=term-missing
```

The suite injects a fake clock instead of sleeping. Temporary SQLite databases
exercise real persistence, rollback, restart recovery, idempotency, and competing
scheduler instances. Pure simulated workers provide deterministic outputs and
failures. CLI tests cover a complete approval lifecycle. GitHub adapter tests mock
HTTP responses and transport errors. Discovery tests use a fake API and real
temporary SQLite databases to cover filtering, empty repositories, renames,
restarts, competing notifiers, and ambiguous POST recovery. No test creates a real
GitHub Issue or requires a token.

Tests cover initial gating, priority and FIFO ties, global ownership, approval
waits, non-interruption, completion, bounded/capped retries, expired ownership,
checkpoint recovery, invalid decisions, unsupported schema rejection, safe
exceptions, configuration, audit, step limits, and between-stage budgets.

CI runs formatting, lint, and tests on Python 3.11, 3.12, and 3.13. Local execution
only verifies the interpreter available in the workspace; the CI matrix verifies
the other versions when GitHub runs the workflow. Dependency ranges are bounded
but not locked; a reproducible lockfile and pinned action SHAs can be introduced
with dependency maintenance policy before production deployment.

State schema version 1 has no migration tooling. Do not delete a state database
to fix a schema error without preserving a backup. For a disposable demo only,
choose a new `--state` path to start fresh. Structured stderr logs supplement the
transactional database audit. Inspect `status` and `audit` for normal debugging;
the CLI suppresses raw validation/exception text to avoid echoing sensitive input.

Phase 3's separate project tables use an additive versioned migration with an
automatic SQLite backup before first migration of an existing database. The task
snapshot and discovery versions remain unchanged. Project command tests exercise
atomic decisions/enqueue/audit, concurrent processors, rollback, replay conflicts,
backup preservation and the trusted local CLI. Follow [local testing](local-testing.md)
for the isolated PowerShell demo. REST-verified comment intake can now be invoked
explicitly; [GitHub testing](github-commands.md) covers that separate live workflow.

Ingress tests use the real SQLite store and a fake API. They cover preview safety,
verified author/Issue binding, edited and bot comments, current source eligibility,
atomic decision/response intent, competing delivery reservations, ambiguous POSTs,
crash recovery and response-author verification. HTTP adapter tests mock all I/O.
There are no live credentials or GitHub writes in CI. No automatic listener or
Actions command workflow is deployed in Phase 3.

Phase 4a adds a separate `SharedSnapshotStore` protocol and private GitHub adapter.
No local database schema changes or dependency additions are required. Its tests
use real SQLite images and an atomic fake remote file shared by independent client
instances, plus mocked HTTP transport. They cover conditional create/update races,
privacy, scope/revision checks, bounded envelopes, corruption, and uncertain/superseded
writes. The runtime defaults to local SQLite; Phase 4b adds explicit shared selection. See
[orchestration](orchestration.md) for the incremental integration plan and limits.

`test_database.py` exercises the whole-database boundary with isolated runtime
instances, real SQLite images, conditional fake GitHub storage, worker claim races,
stale finish attempts, unknown/corrupt schemas, WAL import, and remote reply/Issue
reservations. It verifies no local fallback, no needless read commits, and no
success telemetry or HTTP POST after failed/uncertain shared saves. Run the
[shared runtime walkthrough](shared-runtime.md) for explicit previewed bootstrap
and manual operation; no live deployment is included in the test suite.

Phase 4c tests cover atomic task/outbox writes, two dispatchers, producers racing
acknowledgements and idle saves, timeouts, failed/uncertain reservations, capped
backoff, exhaustion/reset, missed worker starts, legacy outbox migration, approval
waits and task recovery eligibility. Actions context tests reject PR refs, unrelated
repositories, edits and malformed IDs before any API work. HTTP tests cover empty
204 and verified 200 dispatch responses. YAML templates are inactive examples;
their live activation/permissions remain a separate validation step. See
[dispatch testing](dispatch.md).

Phase 4d adds real spawned-process tests for renewal, timeout, cancellation and
budget yield, plus local/shared prepared-result recovery and artifact integrity
tests. Run `pytest tests/test_execution.py tests/test_checkpoints.py -v`; Windows
must permit multiprocessing named pipes. Tests remain offline. See
[execution and recovery testing](execution.md) for an isolated interactive demo,
process/storage limits and remaining live activation drills.

Phase 5a's `test_analysis.py` uses temporary folders to verify deterministic
inventories/evidence, source-change rejection, read/entry/dependency limits,
malformed and duplicate-key manifests, exclusions, reparse/symlink handling and
a CLI with no state or network access. Symlink tests may skip when Windows denies
creation. Run `pytest tests/test_analysis.py -v`; see [local analysis](analysis.md).

Phase 5b's `test_source.py` uses in-memory GitHub trees/blobs to exercise commit
pinning, object integrity, path/mode safety, source identity, privacy changes,
bounded acquisition and CLI isolation. Its hash vectors include an independently
generated `git hash-object` tree value. The shared inventory engine preserves the
local inventory semantics. Tests are offline; see [public source testing](analysis.md#public-github-source-inspection-5b).

Phase 5c's `test_structure.py` verifies syntax-only Python findings, scopes, relative
and ambiguous imports, parser/fact limits, notebook output suppression, conservative
Docker handling, safe parse issues and versioned fingerprints. Fixtures use exact
bytes across Windows/Linux so evidence hashes are consistent. Both source adapters
exercise the same parser. See [structural testing](analysis.md#structural-evidence-5c).

Phase 5d's `test_analysis_jobs.py` exercises real spawned analysis with fake source
and private artifact APIs, local/shared state, approval/review, scope binding,
snapshot backups, legacy bytes, cancellation, large report IPC and recovery across
crash/uncertain saves. Orphan artifacts do not grant progress. Serialization tests
check policy/hash stability across JSON round trips. See [analysis-job testing](analysis-jobs.md).

Phase 6a's `test_generation.py` covers evidence-selected deterministic output,
unknown questions, schema/digest/ID checks, malformed provider responses,
byte/count/deadline caps and state-free file previews. Local/shared analysis-task
fixtures verify approval and scope gates without changing snapshots. No model or
inference service is required; see [the generation walkthrough](generation.md).

Phase 6b's `test_local_providers.py` uses fake envelopes and real loopback HTTP
servers for both adapters. It checks constrained payloads, availability preflight,
provider identity, end-to-end validated previews, credential/proxy isolation,
strict envelopes/limits and deadlines against slow headers. Models are never
downloaded or run in these tests. Real-model quality/performance remains Phase 6c.

Phase 6c adds `test_benchmarks.py` for deterministic fixture hashes, repeated mock
selections, narrative/evidence consistency, empty-output quality failures, safe
diagnostics, shared-budget exhaustion and model digest changes. Local-provider
tests additionally verify the request-specific decoding schema, CPU-only option,
metadata and metric filtering. Benchmark reports distinguish measurements from
unverified hardware, license and broader editorial quality. Real model results
are observed manually; offline CI never starts or downloads a model.

Phase 6d's `test_generation_jobs.py` covers separate generation/content approval,
digest receipts, local/shared state, snapshot backups, source/scope/policy identity,
idempotency and uncertain saves. It tests independent draft revalidation,
registered prepared recovery without inference, orphan/corrupt artifacts, failed
or invalid children and process timeouts. The existing analysis/checkpoint suites
guard legacy bytes and hashes. See [generation-job testing](generation-jobs.md).

`test_hosted.py` validates explicit GitHub Ubuntu setup, pinned archive/model
integrity, bounded subprocesses, credential isolation, cleanup, safe reports and
worker preflight using fakes. The manual/named-validation-branch workflow supplies
the separate live CPU-inference check; see [hosted inference](hosted-inference.md).
