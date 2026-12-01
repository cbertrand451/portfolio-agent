# Phase 4c: durable dispatch and reconciliation

Phase 4c adds an atomic task-wakeup outbox, leased workflow dispatch, bounded
retries and generation-aware reconciliation. The implementation and inactive
Actions templates are tested locally; no live workflow, schedule, secret or
repository setting is enabled by this increment. Workers remain simulated.

## Test without credentials

From the actual repository directory:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_dispatch.py tests/test_actions.py tests/test_github.py -v
```

Tests cover concurrent producers/dispatchers, stale acknowledgements, interrupted
reservations, uncertain saves, API timeouts, retry exhaustion, missed starts,
future task retries, worker lease expiry, approval waits and trusted Actions context.
They create no real workflow runs or GitHub comments.

## Configure the trusted target

Add an optional top-level entry to the shared runtime config:

```json
"dispatch": {
  "repository": "YOUR-ACCOUNT/portfolio-agent",
  "workflow": "portfolio-worker.yml",
  "ref": "develop",
  "max_attempts": 5,
  "retry_base_seconds": 30,
  "retry_cap_seconds": 3600,
  "lease_seconds": 180,
  "redispatch_seconds": 600
}
```

Select an actual trusted branch, not a PR head. Repository, workflow filename and
ref come only from validated operator configuration; no comment or event body
can choose them. All instances must use the same target/settings for one shared
installation. Credentials stay outside configuration. Prefer `PORTFOLIO_STATE_TOKEN`
with Contents read/write only on the private state repository and
`PORTFOLIO_DISPATCH_TOKEN` with Actions write on the workflow repository. The Issue
adapter uses `GITHUB_TOKEN` with destination Issues permissions. State/dispatch
clients fall back to `GITHUB_TOKEN` for existing installations; separate tokens
avoid granting one token broad permissions across selected repositories.
The adapter supports both no-content and verified run-identity dispatch responses.
See GitHub's [workflow dispatch API](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event).

Without dispatch configuration, existing commands remain usable and record durable
wakeups, but nothing posts workflow dispatches. No paid service or model is added.

## Preview and apply

Use the same shared argument list and initialized remote database as Phase 4b:

```powershell
$python = ".\.venv\Scripts\python.exe"
$sharedArgs = @("-m", "portfolio_agent", "--config", "shared.local.json", "--shared")
& $python @sharedArgs dispatch-status
& $python @sharedArgs dispatch-status --audit
& $python @sharedArgs dispatch
```

`dispatch` without `--apply` only reads and reports eligibility, generation,
acknowledgement, attempts, lease, next action time and trusted target. `reconcile`
is an alias. Neither preview creates schemas or contacts the Actions API.

After reviewing the target and deliberately installing the worker workflow:

```powershell
& $python @sharedArgs dispatch --apply
# Equivalent periodic reconciliation operation:
& $python @sharedArgs reconcile --apply
```

An apply invocation sends at most one dispatch and never sleeps waiting for work,
backoff, an approval or a lease. Actual Actions writes require `--shared`; local
state can be inspected but cannot dispatch workers against independent databases.

Reports distinguish `idle`, `waiting_retry`, `worker_active`, `in_flight`,
`dispatch_ready`, `retry_pending`, `awaiting_worker`, `reconciliation_needed`,
`exhausted`, `dispatched`, `lease_expired` and `superseded`.

If attempts are exhausted, fix access/configuration first, then explicitly request
a fresh wakeup generation:

```powershell
& $python @sharedArgs reconcile --apply --retry-exhausted
```

This is accepted only for an exhausted pending generation without an active
dispatch lease. It does not reset task failures, bypass approvals, or publish anything.

## Atomic wakeups and recovery

`SQLiteStateStore.snapshot_in` records a new queue generation in the same database
transaction as a task becoming READY or entering a changed RETRY_PENDING state.
Composed project decisions therefore persist eligibility, queue work, audit and
wakeup together. Initial QUEUED tasks and approval waits do not request execution.
Pure reads and replayed decisions do not create new wakeup generations.

The additive `dispatch_schema` version 1 family contains `dispatch_queue` and
`dispatch_audit`; task snapshots remain version 1. Existing local databases get
a SQLite backup named `STATE.before-dispatch-IDENTIFIER.sqlite3` before first
migration. Shared migrations preserve their previous Git revision. Unknown,
incomplete or inconsistent outboxes fail closed rather than reset counters.

A dispatcher first commits an owner token, lease, attempt number and retry time to
shared storage. It posts only after that commit is confirmed and the lease is still
live. A failed/uncertain reservation save stops HTTP. A crash before POST leaves a
leased attempt that can be recovered after expiry. Backoff is exponential and capped;
attempts are bounded for each pending generation.

The acknowledgement is limited to the captured generation and fenced by the
dispatch token/lease. If a producer creates generation 8 while generation 7 is
being sent, acknowledging 7 leaves 8 pending. Failed older attempts cannot postpone
that newer work. Worker activity suppresses unnecessary dispatch, while due retries
and expired worker claims are eligible for a recovery wakeup.

If GitHub accepted a dispatch but no worker starts, work remains authoritative in
the database. After the configured redispatch grace, a sweep records a new wakeup
generation and tries again. Existing eligible work without a wakeup is repaired
similarly, covering old imports and a crash before dispatch. An idle decision can
clear only the generation observed in its atomic transaction; a concurrent producer
must commit a newer version or conflict, so its wakeup cannot be silently erased.

Dispatch is **at least once**: a timeout may lead to another workflow start. Shared
task ownership prevents competing workers from claiming the same logical slot.
This differs from approval-Issue and reply POSTs, whose uncertain reservations
continue to block blind repetition. A lost acknowledgement after dispatch is
recovered by lease expiry and bounded retry, not by assuming the POST failed.

## Inactive Actions templates

Three examples live under `examples/workflows/`, outside the active workflow folder:

- `portfolio-worker.yml`: a manually dispatched worker, followed by a
  reconciliation attempt even if the worker command fails.
- `portfolio-reconcile.yml`: manual/hourly fallback reconciliation for missed task
  wakeups, due retries and workers lost after claiming.
- `portfolio-comment.yml`: created Issue comments supply lookup IDs to REST-verified
  intake, followed by reconciliation after successful intake.

The entry point `python -m portfolio_agent.actions MODE` validates the repository,
trusted branch/ref, event type, bounded generation/IDs and configuration before
calling shared commands. It reads event JSON as data and never inserts comment
text into a shell command, prompt or configuration. Actual author/body verification
still occurs through the existing GitHub REST ingress. PR comments and edits are
rejected. A generation input is a hint, never permission to execute unapproved work.

To prepare an activation for review:

1. Finish shared bootstrap and manual dispatch testing. Choose a trusted default
   branch available in the agent repository and approval destination. These examples
   require the same trusted branch name on both; adapt/review before any different layout.
2. Add non-secret repository variables `PORTFOLIO_AGENT_REPOSITORY`,
   `PORTFOLIO_TRUSTED_BRANCH`, and `PORTFOLIO_CONFIG_JSON` with the combined validated
   configuration. Keep the dispatch ref equal to that trusted branch. Consider an
   80-minute `job_budget_seconds` value (4800) inside the worker's 90-minute hard cap.
3. Provide separate secrets `PORTFOLIO_STATE_TOKEN` (state Contents read/write),
   `PORTFOLIO_DISPATCH_TOKEN` (workflow Actions write), and `PORTFOLIO_ISSUE_TOKEN`
   (destination Issues read/write, used by the comment template). The latter is
   exposed only to the intake job as `GITHUB_TOKEN`. Its reply adapter uses `/user`,
   so use a supported user/PAT token there, not an installation token. Worker/sweep
   jobs receive no Issue token. Default workflow permissions remain Contents read.
4. Review and copy worker/reconcile examples into `.github/workflows` on the agent
   repository's trusted/default branch. Install the comment example only on the
   configured approval destination, with matching trusted variables.
5. Keep `PORTFOLIO_AUTOMATION_ENABLED` unset until manual tests, runtime limits and
   the account's Actions budget are reviewed. The jobs require its value to be
   exactly `true`. Copying the templates alone does not enable their jobs.

Worker/reconcile concurrency groups use `cancel-in-progress: false` as an extra
throttle. They are not the queue or the authoritative lock. GitHub can replace a
pending run; the durable outbox and periodic sweep must preserve the work. Scheduled
runs can be delayed and run from the default branch, so they are a fallback rather
than a precise timer. See [workflow concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
and [scheduled events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).

The sweep recovers **committed tasks/wakeups**, not a comment that failed before its
decision committed. Failed/uncommitted intake may require rerunning that intake or
posting a new explicit comment. Historical command/response identities still prevent
duplicate accepted work. No durable inbox for every GitHub event is claimed.

Phase 4d now adds worker renewal/cancellation and immutable result artifacts; see
[execution and checkpoint testing](execution.md). Real inference, publication,
live workflow activation and deployment verification remain separate work.

The worker template now delegates to `portfolio_agent.hosted worker`: mock skips
provisioning, while the explicit pinned CPU profile starts runner-local Ollama
before the existing shared drain/reconciliation. It is still inactive. Follow
[hosted inference validation](hosted-inference.md) before enabling that profile.
