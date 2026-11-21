# Phase 5d: approved analysis jobs

`enqueue-analysis` freezes public repository ID, commit/tree, analyzer contracts,
exact parser runtime, inspection limits and target scope. Registration reads only
metadata/commit; trees/blobs are downloaded after `ready` approval. Existing
`enqueue` and Issue-created tasks keep their simulated behavior until explicitly
bound. No work is automatically converted by a configuration change.

## Windows walkthrough

From the repository root, choose an isolated state path and idempotency key:

```powershell
$state = ".portfolio-agent/analysis-job-demo/state.sqlite3"
$job = .\.venv\Scripts\python.exe -m portfolio_agent --config examples/analysis-github.json --state $state enqueue-analysis cbertrand451/portfolio-agent --key real-analysis-v1 --ref develop --targets case_study | ConvertFrom-Json
$job.analysis_job
.\.venv\Scripts\python.exe -m portfolio_agent --state $state ready $job.id
.\.venv\Scripts\python.exe -m portfolio_agent --state $state run
$saved = .\.venv\Scripts\python.exe -m portfolio_agent --state $state analysis-report $job.id | ConvertFrom-Json
$saved.job
$saved.report.dependencies
$saved.report.structure.facts
$saved.report.structure.issues
$saved.report.skipped
$saved.report.structure.skipped
```

Expect QUEUED before approval and WAITING_FOR_USER after `run`. Inspect limitations,
skipped findings and parser issues before approving. Public source credentials are
optional, but anonymous GitHub quotas can be exhausted. Use `PORTFOLIO_SOURCE_TOKEN`
for read-only source access, with `GITHUB_TOKEN` fallback; never put tokens in config.

After reviewing the report:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state $state approve $job.id
.\.venv\Scripts\python.exe -m portfolio_agent --state $state run
.\.venv\Scripts\python.exe -m portfolio_agent --state $state status
.\.venv\Scripts\python.exe -m portfolio_agent --state $state checkpoints --audit
```

The real pipeline is `analyze → approval wait → approved completion`. COMPLETED
means reviewed analysis, not generated pages/cards or publication. Target scope
is preserved for later generation. `run --max-steps 1` stops after analysis so
the report can be read before recording the review wait. A key cannot be reused
with different source, policy or task kind.

`analysis-report` returns a wrapper with task ID, frozen `job` and version-2
`report`. Task outputs hold only `analysis:SHA256:SIZE`. Reading verifies immutable
bytes, identity, evidence and fingerprints without running work or initializing
state. Artifacts are capped at 256 KiB; use a new job with smaller limits if needed.

## Bind an existing Issue/project task

Use the original project configuration and a full commit SHA from GitHub or
`analyze-github`:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --config discovery.local.json bind-analysis TASK_ID --commit FULL_40_CHARACTER_SHA
.\.venv\Scripts\python.exe -m portfolio_agent --config discovery.local.json bind-analysis TASK_ID --commit FULL_40_CHARACTER_SHA --apply
```

Preview reads proposed source identity without changing state or creating backups.
`--apply` is the trusted operator's explicit authorization to opt into real analysis
at that commit. QUEUED tasks still require `ready`; READY tasks retain their prior
approval plus this additional source authorization. READY binding atomically emits
a new dispatch generation, preserving continuation against an old acknowledgement.

Only QUEUED/READY tasks with checkpoint zero, no outputs/retries/failure flags and
no prepared receipts can bind. Running, waiting, completed or previously executed
tasks cannot be repurposed. Repeating identical binding is a no-op; a bound job's
source/policy is immutable. Create new work for changed inputs.

Project tasks inherit their existing target row and numeric repository ID. Binding
does not accept wider CLI targets. Registry eligibility and live public identity
are rechecked; state/scope is reloaded inside the commit transaction. A concurrent
claim or scope change stops binding. Shared validation checks task/project scope
consistency. Project DRAFT denotes work in progress, not proof that pages exist.

## Execution and recovery protocol

1. Persist an owned claim and start parent lease renewal. Check the frozen analyzer
   contracts/runtime before source reads or prepared-result reuse.
2. The parent captures bounded, verified public trees/blobs by pinned repository
   ID and commit/root tree. A replacement repository or changed tree stops early.
   API objects and credentials stay in the parent.
3. A supervised child receives only captured bytes/metadata and runs static parsing.
   No source, notebook or container executes. Analysis IPC allows 1 MiB for a
   256-KiB report plus JSON escaping. Simulation retains its 128-KiB IPC cap and
   65,536-character output limit. Child token stripping is defense in depth, not
   an OS credential-isolation guarantee.
4. The parent validates report contracts, pin/policy/runtime, captured content
   hashes, evidence and fingerprints. A version-1 report wrapper with frozen job
   identity is stored immutably locally or in the private shared artifact directory.
5. A small stage artifact references that report. Its owner-fenced prepared receipt
   commits before the task checkpoint. Report bodies never enter task outputs or
   project/Issue response records.

After a crash or uncertain prepared save, a new valid owner can validate receipt
and report and finish without source fetching or parsing again. Orphan blobs without
a prepared receipt grant no progress; recovery may recompute them. Immutable puts
are idempotent. Garbage collection is not implemented.

Missing/corrupt/wrong-task/mismatched reports stop instead of silently reexecuting
prepared work. Reports are checked before review/final completion too. Changed
source, scopes, contracts or runtime cannot reuse stale receipts. Storage
conflict/uncertainty keeps existing fail-closed semantics. Source failures use
bounded worker retries; budget/cancel yield during capture consumes no retry,
while stage timeouts do. `status` distinguishes `source_rate_limited` from other
`source_read_failure` attempts; check retry eligibility before invoking `run` again.
Acquisition checks deadlines/ownership between HTTP calls;
socket timeouts remain cooperative and can exceed a stage's nominal wall-time budget.

Approved source/inspection policy is frozen in the job; later config changes do
not alter it. Lease, stage timeout and job-budget settings remain operator controls.

## Compatibility and hosted execution

Simulation snapshot version 1 remains supported. First explicit real-job creation
or binding upgrades that snapshot to version 2. Existing local databases are backed
up as `*.before-analysis-jobs-*.sqlite3`; shared conditional saves preserve the prior
Git revision. Reads do not migrate. Unsupported future versions fail closed.
Preserve backups/artifact directories rather than resetting state to bypass errors.

Legacy tasks omit the optional new field when serialized. Their input hashes and
canonical version-1 stage-artifact bytes remain unchanged, so old prepared receipts
can resume. SQL family versions are unchanged. Releases supporting only snapshot
version 1 cannot run upgraded databases: update every participating runner first.

Jobs pin `python-MAJOR.MINOR.PATCH`. Registration and execution need matching
interpreters. The inactive worker template accepts trusted
`PORTFOLIO_PYTHON_VERSION`; set it to the job's exact version without the `python-`
prefix, and maintain matching development/hosted runtimes. A floating setup-python
version may change patches and intentionally fail compatibility checks. New runtime
or contracts require a newly approved job. Reports remain historically readable
while their report schema is supported.

Distributed operation uses reviewed `--shared` setup. The inactive worker now
accepts optional `PORTFOLIO_SOURCE_TOKEN` and a 100-minute timeout margin for the
default 90-minute budget; review margins for custom budgets. Nothing is activated
automatically and no inference/model service is installed.

## Offline tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_analysis_jobs.py tests/test_execution.py tests/test_checkpoints.py -v
```

Tests use fake GitHub APIs and real child parsers for approval/review, pinned branch
changes, local/shared state, project scope, legacy compatibility, backups,
crash/uncertain-save recovery, orphan/corrupt results, cancellation and large IPC.
Next is Phase 6's provider interface and mock-backed generation, followed by
free/local-model benchmarking before real inference.
