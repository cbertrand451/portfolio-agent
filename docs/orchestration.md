# Phase 4: reliable shared orchestration

## Status and implementation sequence

Phases 4a and 4b implement shared snapshot storage and an opt-in whole-database
runtime. Independent clients and mocked transport exercise discovery, decisions,
replies and simulated worker claims against the same remote image. Local SQLite
remains the default; `--shared` selects shared runtime explicitly. No repository,
branch, token or Actions dispatcher is provisioned. Bootstrap/import is an explicit
previewed operation and never replaces existing remote state. See
[shared runtime testing and setup](shared-runtime.md).

| Increment | Deliverable | Status |
| --- | --- | --- |
| 4a | Bounded, versioned shared snapshots; conditional saves; ambiguous-write handling | Implemented; remote deployment untested |
| 4b | Remote unit of work for all SQLite tables; verified materialization; fenced claims and command/reply integration | Implemented opt-in; live deployment untested |
| 4c | Atomic dispatch outbox, generation-aware wakeups, retries and scheduled reconciliation | Implemented with inactive Actions templates; live activation untested |
| 4d | Lease renewal, bounded worker execution, immutable checkpoint artifacts and recovery drills | Implemented offline; live activation drills pending |

## Storage decision

Use an explicitly configured private GitHub repository and dedicated existing
branch to store `state/snapshot.json`. The file contains a versioned JSON envelope,
fresh operation ID, SHA-256 checksum, and base64 SQLite image. This keeps task,
project, discovery, notification, command and reply tables together in one atomic
version. An ephemeral runner's downloaded database will be a disposable work copy,
not the authoritative state.

This is a bounded prototype, not an indexed high-volume database. GitHub Free
supports private repositories; this approach introduces no paid database service.
Actions compute allowances and repository/API usage limits still apply. See
[GitHub plans](https://docs.github.com/en/get-started/learning-about-github/githubs-plans).

The storage repository must be private, unarchived, non-fork, and match the configured
name. Do not use the public agent/portfolio repository to store drafts and audits.
The adapter rechecks repository and branch availability before reads and writes.
It does not create repositories/branches or change visibility, permissions or rules.
Only this state service should write the dedicated state file; administrative
resets, force pushes, or deletion can destroy history and invalidate recovery.

The Contents API supports full inline-content operations for files up to 1 MB.
Phase 4a caps the unencoded SQLite image at **512 KiB** and envelope at **750 KiB**,
leaving room for JSON/base64 within the existing HTTP response bound. Larger state
is rejected, never truncated. Audit compaction or a different storage strategy is
required before the prototype exceeds that bound. Future generated artifacts
belong in separate immutable objects, not large inline snapshot fields. See the
[Contents API](https://docs.github.com/en/rest/repos/contents).

## Conditional-write contract

`SharedSnapshotStore.load()` returns an immutable `StoredSnapshot` containing the
storage scope, Git file blob SHA revision, opaque SQLite bytes, and operation ID.
A missing file is represented explicitly with no revision or database; no empty
application state is invented. An inaccessible repository, missing branch,
corrupt payload, wrong checksum, unexpected file type/path or unsupported envelope
version fails closed. The adapter verifies the Git blob SHA as well as the database
checksum. The storage adapter treats bytes as opaque; Phase 4b validates SQLite
and application schemas before materializing them for policy execution.

`compare_and_swap(previous, database)` includes the previous blob SHA when updating
the Contents file. Creation omits that field; it does not mean force-overwrite.
Two writers starting from one version cannot both replace it. A fresh operation
ID changes the file revision even if the database bytes repeat, preventing managed
writers from accidentally reusing an older revision. The snapshot's scope prevents
using a revision from another repository/branch as an update token.

The adapter attempts each write once. It never invokes a user transaction callback
again and never silently merges divergent databases.

- **Confirmed:** a valid write response identifies the exact candidate blob, or
  a reconciliation read contains its exact operation ID and database bytes.
- **Conflict:** GitHub definitively rejected the write and a reread finds a
  different current revision. The caller must discard its stale work copy and
  reevaluate the operation against fresh state.
- **Rejected:** authentication/access/rate-limit errors, or a definitive rejection
  without evidence of a different revision. No implicit retry is made.
- **Uncertain:** transport failure, malformed reply, or failed reconciliation
  leaves acceptance unproven. A later writer might already have superseded a
  successful commit. Stop external work and reconcile through durable command,
  task, operation and dispatch identities; never assume timeout means rollback.

`SnapshotCommitUncertain.operation_id` retains the candidate ID for recovery. Its
error text is a fixed safe code. A successful shared claim commit must be confirmed
before starting an expensive worker or any side effect. This backend does not
claim exactly-once HTTP effects or long-term database scalability.

## Configure and inspect without selecting shared runtime

Existing configuration remains valid. The optional non-secret setting is:

```json
"shared_state": {
  "repository": "YOUR-ACCOUNT/PRIVATE-STATE-REPOSITORY",
  "branch": "portfolio-agent-state"
}
```

The dedicated branch must already exist. Simple branch names containing letters,
digits, underscores and hyphens are supported. Credentials remain in `GITHUB_TOKEN`.
Read-only inspection needs repository metadata and Contents read permission on the
private state repository; the adapter's future write integration needs Contents
write there. Keep this credential separate from Issue-delivery permissions where
practical. No workflow permission is needed for this storage-only increment.

After deliberately selecting an existing private repository and branch:

```powershell
cd C:\Users\12248\OneDrive\Desktop\DataScienceProjects\portfolio_agent\portfolio-agent
.\.venv\Scripts\python.exe -m portfolio_agent --config shared.local.json shared-status
```

This makes remote reads only. It returns existence, revision, operation ID and
database byte count, never database contents. `runtime_backend: local_sqlite`
reports the default mode. Setting `shared_state` alone does not switch commands;
select `--shared` for runtime operations. Phase 4b adds explicit `shared-init`
bootstrap/import with preview and `--apply`, which refuses to replace existing
remote state. Follow [shared runtime setup](shared-runtime.md) before cutover.

Test the backend entirely offline:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_shared.py tests/test_github.py -v
```

Tests exercise competing creates/updates, stale versions, repeated bytes,
timeouts before/after commit, superseded writes, inaccessible state, privacy
checks, corruption/size bounds, safe errors and the read-only CLI.

## Phase 4b: compose the whole application transaction (implemented)

The injectable `Database` boundary is used by Registry and SQLiteStateStore,
including constructors and migrations. `LocalDatabase` retains local operation;
`SharedDatabase` provides isolated work copies and conditional remote commits:

1. Load one shared revision and materialize its image into a fresh isolated work
   file. Validate SQLite integrity, trusted schema inventory, and all supported
   application versions before applying migrations or executing policy.
2. Run deterministic state changes locally. Decision, queue, audit, receipt and
   future dispatch changes must stay in the same application unit of work.
3. Publish the complete committed SQLite image conditionally. Return success and
   emit telemetry only after the remote commit is confirmed. Discard stale work
   copies on conflict; never replace the user's original database with a stale copy.
4. Persist shared worker claims before execution. On finishing, reload current
   state and recheck the task owner token/lease before committing outputs. An old
   runner cannot publish results after another runner recovers the lease.
5. Preserve existing schemas and build an explicit, reviewed bootstrap/import path
   that refuses replacing established remote state. Keep portable backups and
   durable idempotency records. An absent remote file must not trigger reset.

Pure command transitions can be reconsidered after a confirmed conflict. GitHub
POSTs, worker/model execution and uncertain transactions must not be replayed
automatically. Existing notification/reply reservations must themselves commit to
shared storage before their remote HTTP operations. Constructor migrations and
read-only operations must not produce needless remote commits.

Acceptance is exercised by tests: two isolated runtime instances share all Phase 1–3 state; one wins a
worker claim, stale finish results are fenced, and interrupted decisions/replies
recover without lost or duplicate work. Tests must cover rollback, schema upgrades,
corruption and conflicts across application and remote commit boundaries.

## Phase 4c: dispatch and lost-wakeup protection (implemented)

Create dispatch intents in the same shared transaction that makes work eligible.
Use durable event IDs, next-attempt times and a monotonically advancing queue
generation. A dispatcher acknowledges only the generation it actually dispatched;
it must not erase a newer producer's wakeup while an older worker becomes idle.

Explicit dispatch plus a periodic reconciliation sweep must recover crashes after
commit/before dispatch, ambiguous dispatch responses, missed events and due retries.
Duplicate workflow dispatch is tolerable only because shared task ownership fences
actual execution. Actions concurrency groups are an additional throttle, not the
authoritative lock. Approval waits release the worker and persist everything needed
to resume after a new approved decision. Untrusted PR/event content must never choose
the workflow code or gain access to state/publishing credentials. The implementation
is described in [dispatch testing and activation](dispatch.md). Templates remain
outside the active workflow directory and require explicit variable/secret setup
and activation. Periodic sweeps repair committed work, not an uncommitted Issue
intake event; no universal durable event inbox is claimed.

## Phase 4d: bounded workers and checkpoint artifacts (implemented)

The CLI now provides owner-fenced lease renewal, bounded stage execution and graceful continuation
before the configured approximately 90-minute job budget expires. Heartbeats cannot
revive expired claims or let a stale runner finish. Validated, immutable task-specific
result artifacts have hashes/schema versions and durable prepared references. A new
owner can reuse a prepared result after a crash without executing the stage again.
See [worker execution and recovery testing](execution.md) for storage boundaries,
configuration, budget limitations and the Windows walkthrough.

Priority/FIFO behavior is preserved. Offline tests cover approval waits, worker loss,
retry limits, changed stage inputs, delayed dispatch and stale/corrupt artifacts.
Live permissions, quota, runner interruption and reconciliation drills remain required
before enabling unattended production Actions runs. Real inference remains a later phase.
