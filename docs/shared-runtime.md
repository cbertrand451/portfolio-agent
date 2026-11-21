# Phase 4b: using the shared runtime

The CLI can now run discovery, project decisions, reply reservations, audits and
simulated workers against the same private shared database. Local operation remains
the default. Shared mode must be selected explicitly with the global `--shared`
flag on every runtime command; configuration alone does not select it.

This increment does not create an Actions workflow, automatic dispatcher or real
LLM worker. It is tested offline against independent clients and fake GitHub APIs;
live deployment remains an operator validation step.

## Test without credentials

From the actual repository directory:

```powershell
cd C:\Users\12248\OneDrive\Desktop\DataScienceProjects\portfolio_agent\portfolio-agent
$python = ".\.venv\Scripts\python.exe"
& $python -m pytest tests/test_database.py tests/test_shared.py -v
```

These tests create real temporary SQLite databases and simulate competing runners,
conditional GitHub file updates, worker loss, notification/reply reservations and
recovery. They create no real repositories, Issues, comments or workflows.

## Configure a deliberate live cutover

Use an existing private, non-fork, unarchived state repository and dedicated branch
as described in [orchestration](orchestration.md). The adapter does not create or
change them. Add its `shared_state` settings alongside your existing discovery and
allowlist settings in a separate local config, such as `shared.local.json`.
Keep credentials in environment/session secrets, not configuration or command
arguments. The state client prefers `PORTFOLIO_STATE_TOKEN`, dispatch prefers
`PORTFOLIO_DISPATCH_TOKEN`, and Issue operations use `GITHUB_TOKEN`; state/dispatch
fall back to `GITHUB_TOKEN` for compatibility. Prefer separate scoped credentials.

For shared saves, the token needs metadata read and Contents read/write on the
private state repository. Discovery/reply operations still need their separate
public destination permissions. Do not grant Contents write on the portfolio just
to persist state. There is no publishing operation in this increment.

Stop old local workers before cutover. Import copies the database once; it does
not keep local and remote databases synchronized. Preserve your local database
as a backup, then use the same shared arguments consistently on every instance.
Do not run independent local and shared installations against the same approval
destination after switching authority.

## Preview and apply initial import

To preserve existing tasks, discovery, notification reservations and approvals:

```powershell
$configArgs = @("-m", "portfolio_agent", "--config", "shared.local.json")
& $python @configArgs shared-status
& $python @configArgs shared-init --source .portfolio-agent/state.sqlite3
```

The preview reads a consistent SQLite backup, including committed WAL data, and
validates its application format. It reports only table names and byte count.
Neither the source file nor remote state changes. When ready:

```powershell
& $python @configArgs shared-init --source .portfolio-agent/state.sqlite3 --apply
```

`--apply` creates the first remote snapshot only if it remains absent. Existing
remote state is never replaced, even with `--apply`. A competing initializer makes
one caller fail its version precondition. Missing/corrupt/unsupported source data
fails closed. The current 512 KiB database bound still applies; nothing is truncated.

For a genuinely new installation, use `shared-init --empty` and then add `--apply`
after preview instead of `--source`. These options are mutually exclusive and one
is required. There is no implicit reset or fallback when remote state is missing.
Do not use `--shared` on `shared-init` or `shared-status`; those explicit storage
commands operate on the configured remote store directly.

## Run against shared state

Set the shared argument list once to avoid accidentally switching authority:

```powershell
$sharedArgs = @("-m", "portfolio_agent", "--config", "shared.local.json", "--shared")
& $python @sharedArgs status
& $python @sharedArgs registry
& $python @sharedArgs projects
& $python @sharedArgs audit
```

The same argument list works with `discover`, `notify`/`notify --apply`,
`ingest-comment`, `deliver-comment`, `comment-deliveries`, `project-audit`, and the
trusted operator commands `enqueue`, `ready`, `approve`, `reject` and `command`.
Retain preview-before-apply behavior for GitHub writes; see [GitHub commands](github-commands.md).
The explicit local `command --actor` is still an operator input, not remote
authentication. Use REST-verified intake for GitHub comments.

For an already verified, approved task:

```powershell
& $python @sharedArgs run --max-steps 1
& $python @sharedArgs status
```

Another machine using the same repository/branch sees the committed checkpoint.
Approval waits release the logical worker; later `approve TASK_ID` and `run` must
also use shared arguments. Simulation completion leaves projects in draft.

`--shared` cannot be combined with `--state` or `demo-init`. It uses fresh temporary
work files and never opens/creates the configured local state path. There is no
local fallback when credentials, reads, validation or saves fail.

## Commit and recovery behavior

Each shared transaction downloads the current snapshot, validates it, and opens a
fresh temporary database with trusted schema disabled. Validation checks the table
and primary-key inventory, complete schema families and supported versions,
SQLite integrity, task ownership invariants, registry identity, project/task links
and receipt states. Unknown tables, views, triggers, virtual tables, custom indexes,
foreign keys and column defaults are unsupported. Do not delete history or rewrite
unsupported schemas to bypass validation; preserve the source and add a reviewed
migration instead.

Deterministic changes commit locally, then publish the complete image conditionally.
Success and scheduler telemetry are returned only after the shared commit is
confirmed. On conflict, the temporary image is discarded. The operation is not
silently rerun. Plain reads and repeated constructor initialization avoid needless
remote commits; first-use schema additions and an audited draft-state refresh are
actual changes. Remote migrations preserve prior Git revisions, while the local
mode retains its existing SQLite migration backups.

Worker claims commit before execution. A claim must still be unexpired after that
commit before its worker starts. Results require a fresh authoritative snapshot,
matching owner token and live lease. Stale results are rejected after another
runner recovers a task. Phase 4d adds parent heartbeats and supervised stage processes;
explicit Phase 5d jobs now run real pinned analysis. See
[analysis jobs and recovery](analysis-jobs.md).

A lost save acknowledgement may leave a durable claim or reservation. Stop rather
than execute work on an uncertain claim. Inspect shared `status`, `audit`, registry
and reply delivery records; expired claims recover through existing lease/retry
policy on a later `run`. Command/comment identities survive restarts and preserve
historical results. A save conflict while committing a stage can preserve its known
result for a later valid owner when its prepared reference committed. Unregistered
blobs are ignored; corrupt or mismatched prepared results fail closed.

Notification and reply reservations also commit remotely before HTTP. A conflict
or uncertainty at that boundary stops the POST. A committed uncertain reservation
is not automatically repeated even when no POST actually occurred; reconcile using
the existing [discovery](discovery.md) and [reply recovery](github-commands.md)
procedures against shared state. No exactly-once external HTTP guarantee is made.

## Dispatch and next increment

Phase 4c now persists task-wakeup generations atomically and adds explicit dispatch
and reconciliation. Follow [dispatch testing](dispatch.md) for preview/apply,
bounded retry and inactive Actions templates. Nothing is activated automatically.
Phase 4d now adds worker renewal/cancellation and durable result artifacts. Use
`--shared checkpoints` and `--shared checkpoints --audit` to inspect committed
references without fetching artifact bodies. Live activation remains a separate gate.
