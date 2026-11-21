# Phase 4d: supervised workers and durable checkpoints

`run` starts trusted simulated stages and approved static-analysis parsers in
spawned Python processes. The
parent owns the task lease, renews it while work and artifact I/O are in progress,
and stops the child on timeout, cancellation or an unconfirmed lease. It confirms
that the heartbeat has stopped before renewing and committing from the main thread.
Expired or replaced owners cannot renew, register results, yield or finish.

Legacy tasks remain simulated; Phase 5d jobs perform real static inspection.
No repository code or real inference runs. The child
receives a detached task, emits bounded JSON through a pipe, and has its Python
stdout/stderr suppressed. Known token/secret environment variables are removed
before the stage executes. This is not a security sandbox for untrusted code;
process startup inherits the environment, native output is not redirected, and
arbitrary descendant processes are not supervised. Future execution adapters need
their own isolation and resource controls.

## Bounds and continuation

The optional `execution` object in JSON configuration has these defaults:

```json
{
  "execution": {
    "stage_timeout_seconds": 300,
    "heartbeat_seconds": 30,
    "stop_grace_seconds": 2,
    "commit_reserve_seconds": 30
  }
}
```

The heartbeat interval is capped at one third of `lease_seconds`. Renewals use
confirmed shared commits; a conflict, failed save or uncertain response stops the
runner without automatic replay. A renewal still in flight after the stop grace
also prevents finalization or release. Its daemon thread may finish later; lease
expiry and reconciliation remain the recovery path.

Stage timeout counts process startup and produces `stage_timeout` with normal
capped retries. Invalid child results produce `invalid_worker_result`. Neither
advances the checkpoint. Child shutdown uses terminate, then kill, with a bounded
join after each. A failure to confirm shutdown stops finalization.

The job budget defaults to 5,400 seconds. The runner reserves the smaller of
`commit_reserve_seconds` and one tenth of the job budget, stops claiming near the
deadline, and interrupts stages that reach that boundary. It yields a live task
back to READY without consuming a retry. The same applies to cancellation during
supervised work; Ctrl+C returns exit code 130 after attempting release. Hard runner
loss is recovered by lease expiry, which does consume a retry. No wait is added
for approval or retry eligibility. Priority/FIFO selection is unchanged.

This bounds stage execution, not every external storage operation or total process
wall time. GitHub calls retain their existing socket timeouts; artifact upload and
checkpoint commits may use the reserve or exceed it under slow storage. Keep an
Actions timeout margin beyond the configured budget. Interruptions during a final
storage commit can leave an uncertain save or live claim for inspection/recovery.
The default heartbeat also consumes GitHub API requests and snapshot history;
measure quotas before enabling hosted operation.

## Durable result protocol

Successful stage results use a version-1 JSON contract containing task/repository,
stage index/name, an input hash and the typed result. Documents are at most 256 KiB;
simulation IPC is at most 128 KiB and output is limited to 65,536 characters.
Real-analysis IPC allows up to 1 MiB for an encoded report; durable report wrappers
remain capped at 256 KiB and task outputs contain only compact references.

1. Validate the result against the claimed stage. Failure results are not artifacts.
2. Persist an immutable SHA-256-addressed document. Local mode uses
   `STATE_DIRECTORY/artifacts/HASH.json` with an exclusive hard-link publication.
   Shared mode uses `artifacts/HASH.json` on the configured private state branch.
   GitHub writes omit a previous SHA, preventing overwrite. Reads verify path,
   declared size, Git blob SHA and content SHA-256. A lost upload response is
   accepted only after the exact stored content is verified; no upload is retried.
3. Stop the heartbeat and confirm a fresh live owner. Register the prepared
   reference and its audit event in one conditional database transaction.
4. Finish the stage under another authoritative owner/lease check. Snapshot
   checkpoint, existing small simulated output and queue wakeup commit atomically.

A crash between steps 3 and 4 leaves a prepared receipt. A later valid owner can
load and validate that artifact and finish without executing the stage again.
The input hash includes the simulated-stage contract, task identity, repository,
pipeline, checkpoint, prior outputs and simulation failure flags. It excludes
lease/owner/retry counters so lease recovery alone does not invalidate a result.
Real analysis additionally binds its immutable source, policy, target scope,
contracts and parser runtime into this hash.
Changed inputs or corrupt/missing documents fail closed; there is no blind fallback
to execution. Unreferenced blobs from crashes before step 3 are ignored. They may
remain as orphans; retention/garbage collection is not implemented.

The checkpoint tables remain a separate version-1 family. Phase 5d explicitly
upgrades snapshots to version 2 for real jobs, backing up existing local state
as `*.before-analysis-jobs-*.sqlite3` while preserving legacy stage bytes/hashes.
The checkpoint first-use migration backs up an existing database
as `*.before-checkpoints-*.sqlite3`; shared migrations preserve Git history.
Back up both the local database and its artifact directory. Shared artifacts live
in the private state repository, not an ephemeral Actions cache or upload.

The direct `Scheduler.tick/run` library helpers remain deterministic synchronous
simulation tools for policy tests. CLI `run` and the inactive Actions worker use
`BoundedRunner` and the durable artifact protocol.
The [analysis-job guide](analysis-jobs.md) covers real tasks and source acquisition.

## Test on Windows

From the repository root, run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_execution.py tests/test_checkpoints.py -v
```

Tests use temporary SQLite databases, real spawned child processes and fake
GitHub storage. They cover live renewal, stale owners, timeout/kill, cancellation,
job-budget continuation, failed/uncertain/in-flight heartbeats, artifact corruption,
immutable writes, lost upload responses, input changes, crash-after-prepare recovery
and local/shared CLI approval lifecycles. The existing suite covers retry exhaustion,
worker loss, competing claims and delayed/missed dispatch. No live GitHub writes or
model downloads occur. A restricted Windows sandbox may block multiprocessing pipes;
run these checks from a normal terminal in that case.

For an isolated interactive check, preserve the returned task ID:

```powershell
$state = ".portfolio-agent/phase4d-demo/state.sqlite3"
$task = .\.venv\Scripts\python.exe -m portfolio_agent --state $state enqueue demo/project --key phase4d | ConvertFrom-Json
.\.venv\Scripts\python.exe -m portfolio_agent --state $state ready $task.id
.\.venv\Scripts\python.exe -m portfolio_agent --state $state run --max-steps 1
.\.venv\Scripts\python.exe -m portfolio_agent --state $state checkpoints
.\.venv\Scripts\python.exe -m portfolio_agent --state $state run
.\.venv\Scripts\python.exe -m portfolio_agent --state $state approve $task.id
.\.venv\Scripts\python.exe -m portfolio_agent --state $state run
.\.venv\Scripts\python.exe -m portfolio_agent --state $state checkpoints --audit
.\.venv\Scripts\python.exe -m portfolio_agent --state $state status
```

Expect one prepared analyze reference after the first run, approval wait after the
second, then three references and COMPLETED after approval. `checkpoints` and
`checkpoints --audit` read metadata only, never fetch artifact bodies or initialize
a missing database. Add `--shared` with the reviewed shared configuration for
explicit remote operation; local mode remains the default.

Live private-repository quota, permissions, runner interruption and scheduled
reconciliation drills remain a separate activation gate. The templates stay
inactive. Phase 5 is bounded deterministic repository analysis; real inference
belongs to Phase 6.

Implementation references: [Python process termination](https://docs.python.org/3.11/library/multiprocessing.html#multiprocessing.Process.terminate),
[exclusive hard links](https://docs.python.org/3.11/library/os.html#os.link),
and [GitHub repository contents](https://docs.github.com/en/rest/repos/contents).
