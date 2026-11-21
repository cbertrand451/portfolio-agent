# Phase 3: Issue command contract and next increments

## Implemented: Phase 3a, offline contract

`commands.py` provides deterministic parsing and allowlist authorization as library
functions. The parser itself performs no network calls or state changes. Phase 3b
adds a local command service described below. Existing approval Issues retain
their Phase 2 behavior: there is no Issue event handler or Actions command workflow yet.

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

## Then: Phase 3c, GitHub ingress and responses

- Add an adapter for authenticated GitHub Issue-comment events. Establish event
  provenance and author identity before calling the command service. Reject pull
  request comments, unrelated destinations, unsupported event actions, and bot
  feedback loops. Define edited-comment behavior explicitly.
- Deduplicate using stable destination/comment identity; workflow delivery IDs
  alone do not cover repeat dispatches or edited events.
- Persist response intentions and reconcile ambiguous GitHub writes to avoid
  duplicate confirmations. Use fixed safe messages and post only useful status.
- Extend `github.py` with mocked comment reads/writes, then expose the reviewed
  service through the CLI/adapter and update approval Issue instructions.
- Gate Actions deployment on Phase 4's shared durability and recovery design.
  Do not copy local SQLite to independent runners and claim a shared queue.

Acceptance for complete Phase 3: an authorized decision on a linked approval Issue
updates the project and creates the intended simulated work once, survives restart,
returns useful status, rejects unauthorized/invalid requests without state changes,
and never implies publication approval. Phases 1 and 2 must continue to pass.
