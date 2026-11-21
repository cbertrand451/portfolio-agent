# Phase 3: Issue command contract and next increments

## Implemented: Phase 3a, offline contract

`commands.py` provides deterministic parsing and allowlist authorization as library
functions. It performs no network calls, state changes, enqueueing, or publication.
The CLI and existing approval Issues retain their Phase 2 behavior. There is no
Issue event handler or Actions command workflow yet.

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

These are parsed intentions, not executed operations. None approves content,
artwork, redesign, merge, deployment, or publication. Lifecycle preconditions and
review/publication commands are not implemented in Phase 3a.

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
Existing configuration files remain valid. No dependency or database schema
changes are introduced.

`parse_authorized_command(body, verified_actor=..., config=...)` must only receive
an actor established independently by a trusted GitHub adapter. Supplying a login
to this library does not authenticate the caller. The pure parser is also exposed
for tests, but parsing alone cannot authorize an operation. No HTTP endpoint is
introduced.

## Next: Phase 3b, persistent decisions on linked approval Issues

Extend the existing Registry and scheduler rather than replacing either.

- Add a separate project lifecycle model: discovered, deferred, ready, draft,
  published, excluded. Do not reuse worker task states or treat simulated task
  completion as publication.
- Add a versioned, transactional migration for project records, processed comment
  identities, command audit, and durable requested work. Preserve Phase 1's
  snapshot and Phase 2 notification reservations. Back up existing databases;
  reject unknown versions rather than resetting data.
- Resolve the project through the registry's linked Issue number and destination,
  using stable repository IDs. Never trust a repository path or approval marker
  copied into comment text. Recheck current eligibility before initial generation.
- Validate transitions, record the decision and enqueue intent atomically. Bridge
  that intent to the scheduler with an idempotency key so interruption cannot lose
  approved work or enqueue it twice. Repeated `ready` comments must not create
  another initial task. Explicit update requests retain separate target scopes.
- Define defer/ignore behavior for queued or running work explicitly. Preserve
  published content; neither operation is an implicit deletion command.
- Provide local service/integration tests before adding remote ingress. Cover
  restart recovery, transaction rollback, duplicate deliveries/comments, competing
  processors, invalid transitions, unrelated Issues, exclusions, and target scope.

Likely files: a new lifecycle/service module and command persistence module,
`discovery.py` for registry integration, and scheduler/store changes only where
needed for the atomic enqueue boundary. Add migration and integration tests.
Existing schemas must remain readable and existing CLI behavior must pass.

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
