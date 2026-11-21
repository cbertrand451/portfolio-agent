# Phase 3: Issue command contract and next increments

## Implemented: Phase 3a, offline contract

`commands.py` provides deterministic parsing and allowlist authorization as library
functions. The parser itself performs no network calls or state changes. Phase 3b
adds a local command service described below. Existing approval Issues retain
their explicit notification behavior. Phase 3c adds manually invoked REST-verified
comment intake; there is no automatic listener or Actions command workflow yet.

One comment must contain exactly one lowercase command. Leading/trailing ASCII
spaces, tabs and line endings are allowed; the separator is spaces or tabs. No
arguments, extra prose, or multiple commands are accepted. Quoted commands and
Markdown code fences are ordinary comments and do not request work. A malformed
comment starting with `/portfolio` is rejected with a fixed safe error code.
Bodies are bounded to 4,096 characters. Raw comments and author names are not
included in errors.

| Command | Intended operation | Generation target |
| --- | --- | --- |
| `/portfolio ready` | Approve eligibility and request initial generation | Case study and card |
| `/portfolio defer` | Postpone consideration | None |
| `/portfolio ignore` | Exclude the project | None |
| `/portfolio update` | Request a case-study refresh | Case study only |
| `/portfolio update-card` | Request a card refresh | Card only |
| `/portfolio update-all` | Request both refreshes | Case study and card |
| `/portfolio status` | Report progress and pending decisions | None |

The local service executes these intentions against simulated work. None approves
content, artwork, redesign, merge, deployment, or publication. Review/publication
commands are not implemented. The existing local `approve TASK_ID` advances the
simulated approval stage; it is not a publication command.

Optional non-secret configuration:

```json
{
  "issue_commands": {
    "authorized_users": ["YOUR-ACCOUNT"]
  }
}
```

The allowlist defaults to empty. Comparisons are case-insensitive. Repository
ownership, reviewer mentions, and discovery configuration grant no authority.
Existing configuration files remain valid. No dependencies are added. Phase 3a
required no database changes; Phase 3b adds independent, versioned tables.

`parse_authorized_command(body, verified_actor=..., config=...)` must only receive
an actor established independently by a trusted GitHub adapter. Supplying a login
to this library does not authenticate the caller. The pure parser is also exposed
for tests, but parsing alone cannot authorize an operation. No HTTP endpoint is
introduced.

## Implemented: Phase 3b, local persistent decisions

`projects.py` adds a separate validated project lifecycle and local command service.
The service resolves a stable repository ID through exactly one persisted linked
Issue number and destination. A comment cannot select a repository by name or marker.
Current eligibility is checked before generation requests.

Project state, command identity/result, scoped tasks, and audits commit in one
SQLite transaction. The existing scheduler accepts an enclosing snapshot transaction,
so there is no intermediate enqueue intent to dispatch locally. Failed operations
roll back together. The authoritative audits are in SQLite; composed scheduler
operations do not emit premature stderr events before the enclosing commit.

The additive `project_schema` version 1 migration creates `projects`,
`project_tasks`, `project_commands`, and `project_audit`. Existing task snapshot and
discovery schemas remain version 1. Before first migration of an existing database,
SQLite's backup API creates a unique sibling file named
`STATE.before-commands-IDENTIFIER.sqlite3`. Unknown project schema versions fail
closed. Backups contain the same trusted local data and need the same protection.

Delivery identity is destination plus comment ID. Identical replays return the
original result with `replayed: true`; changed issue, actor, or body under the same
identity is rejected. Use a new comment ID for a new intentional request. A replay
returns historical status; use a fresh `status` command or `projects` for current status.

- `ready` creates and initially approves simulated work. Repeating it reuses the
  initial task. A new ready request after cancellation/failure may create a new
  attempt; an identical replay never does.
- Project state becomes `draft` when `projects` or a fresh command observes initial
  worker progress. This refresh is persisted and audited. Completion stays draft.
- Updates require a draft or published project and no active project work. Target
  scope is persisted separately from the unchanged Phase 1 task schema. The worker
  still simulates stages; it does not generate real cards or pages yet.
- `defer` and `ignore` cancel pending/approval-wait/retry tasks atomically. Running
  tasks reject the decision without mutation. Neither command deletes outputs.
- A fresh `ready` explicitly restores a deferred/excluded project, subject to
  current eligibility. If the initial task already completed, its draft is reused.
- `status` reports state, task states, scopes, checkpoints and pending approvals.
  Readiness and simulated stage approval never authorize publication.

The trusted local CLI exposes `command`, `projects`, and `project-audit`.
`demo-init` creates a synthetic registry and linked Issue in a fresh demo database.
Follow the [Windows testing walkthrough](local-testing.md). No GitHub write is
performed by these commands. `--actor` is a local test input, not authentication.

Integration tests cover persistence, rollback after enqueue, replay conflicts,
competing processors, current exclusions, unrelated/ambiguous Issues, renames,
independent scopes, cancellation, backup/migration compatibility, and the CLI.

## Implemented: Phase 3c, explicit REST-verified intake and responses

`ingress.py` accepts Issue/comment lookup IDs, then refetches both through the
fixed-host GitHub adapter. No caller-supplied actor, body or event payload is trusted.
The CLI offers `ingest-comment` as a read-only preview; `--apply` explicitly records
the decision and posts its response. The adapter rejects edited comments, PRs,
closed/locked Issues and unrelated/unlinked requests, ignores bots/ordinary prose,
and verifies the configured allowlist. Generation requests recheck live source
identity and eligibility. New approval Issues explain the commands and manual trigger.

`ProjectCommands.process_in_snapshot` composes decisions with a durable response
intent in the same transaction. A savepoint rolls back rejected decisions without
losing their fixed error response. Local receipt identity includes destination,
comment ID, author numeric ID/login, Issue number and body fingerprint. Successes
and authorized rejections replay their historical outcome; none authorizes publishing.

Separate `comment_schema` version 1 tables store receipts and delivery audits, with
a SQLite backup before first migration. Response POSTs reserve `uncertain` state
before HTTP, then save the returned comment identity. Retries reconcile exact stored
content and the verified responder's numeric ID; they do not repeat uncertain POSTs.
`deliver-comment` recovers only an already committed response, even if the original
comment later changes. `comment-deliveries` exposes intentions and audit locally.

Follow [GitHub command testing](github-commands.md) for token permissions, preview,
apply and recovery. The implementation is covered by mocked HTTP and local integration
tests; live delivery remains an operator test. Automatic event transport and Actions
dispatch are deferred to Phase 4's shared durable storage design. No webhook HTTP
endpoint or generic event-file command is exposed in this phase.

Acceptance for manual Phase 3: an authorized decision on a linked approval Issue
updates the project and creates the intended simulated work once, survives restart,
returns useful status, rejects unauthorized/invalid requests without state changes,
and never implies publication approval. Phases 1 and 2 must continue to pass.
