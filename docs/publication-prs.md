# Phase 10b: revision-bound review branches and draft PRs

This increment takes a [reviewable publication plan](publishing.md), verifies its
planned files against an exact public website Git revision and creates a dedicated
review branch plus draft PR only on explicit `--apply`. It never moves the base
branch, force-pushes, enables auto-merge, marks a PR ready, merges or deploys.
The separately built main website and existing pixel-art direction remain intact.

## Prerequisites and credentials

Keep the existing plan bundle, source packages, destination folder and the same
authoritative local/shared state available. The plan must still be
`ready_for_review`, with exact content/design approvals and no author-context gap.
The destination repository must be public and unarchived.

Set `PORTFOLIO_PUBLISH_TOKEN` in the environment, never configuration or a file
under version control. Use a narrowly scoped fine-grained token for the website
repository with Contents read/write and Pull requests read/write. Binding also
verifies the authenticated user's numeric ID; subsequent calls must use that same
identity. State and publishing tokens remain separate when using `--shared`.

The implementation follows GitHub's official
[Git tree](https://docs.github.com/en/rest/git/trees),
[commit](https://docs.github.com/en/rest/git/commits),
[reference](https://docs.github.com/en/rest/git/refs) and
[pull-request](https://docs.github.com/en/rest/pulls/pulls) API contracts. No model
service, clone, checkout, repository script or Git hook is executed.

## Bind the plan to a remote revision

Run from the inner agent repository folder:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 prepare-publication-pr .portfolio-agent/publication-v1 --repository cbertrand451/cbertrand451.github.io --base main
```

This performs remote reads and saves a durable request; it makes no remote write.
It freezes repository ID, base branch/commit/tree, expected result tree, plan and
review identities, authenticated user ID and commit timestamp. Copy the returned
`request_sha256` for subsequent commands. Repeating the same binding returns the
existing request and its original timestamp rather than creating a new attempt.

Only the planned namespace paths and ownership index must match the frozen remote
revision. The local folder need not be a clean clone, and unrelated local edits
are not included in the PR. Existing remote blobs are decoded and hash-verified;
nonrecursive trees are checked against their Git object IDs. Symlinks, submodules,
wrong modes or case aliases on edited paths fail closed. Unchanged remote files,
including workflows and unrelated assets, retain their original objects/modes.

Requests are bounded to 512 API operations, 5,000 entries per fetched tree,
20,000 total fetched entries and 20 MiB of downloaded file data. A 180-second
command deadline is checked around calls, each of which retains the transport's
30-second socket timeout. Large tree writes are also capped at 2 MiB. Exceeding a
budget stops the command rather than broadening access or continuing indefinitely.

## Preview the exact draft, then apply explicitly

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 open-publication-pr REQUEST_SHA256
```

The default is a read-only preview of the exact PR title/body, branch and commit.
It rechecks the plan, approvals, repository/token identity, base revision and
planned remote files. Local paths are omitted from the PR body. The body includes
the plan digest, changed-file summary, package/review identities and the fact that
final publication remains unauthorized.

After reviewing that concrete result, the trusted operator can explicitly run:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 open-publication-pr REQUEST_SHA256 --apply
```

This uploads the verified blobs, complete changed directory trees and a
deterministic commit. It creates `codex/portfolio-REQUEST_PREFIX` pointing directly
to that commit, then opens a draft PR against the frozen base branch. Tree
construction retains every unchanged entry at each rewritten directory; omitting
an entry is permitted only for a deletion already verified by the plan. The writer
has no ref-update or merge operation. Existing GitHub workflows may run for the
new review branch or PR according to the website repository's settings.

Do not activate this against the unfinished main website merely to test the agent.
The automated tests use fake GitHub repositories and disposable folders. A live
qualification run against a separately authorized test repository is still pending.

## Recovery and concurrency

Request state is `prepared → pr_reserved → opened`. The PR reservation commits
before the notification-producing POST. No database transaction stays open across
HTTP. A conflicting or uncertain shared-state save stops subsequent side effects.

- Blob/tree uploads are content-addressed and can be safely retried after a crash.
  A partially completed upload may leave unreachable objects.
- Commits have frozen contents, parent, author/committer and timestamp. The expected
  Git object ID is computed locally; an uncertain commit write is independently
  read and checked. Hash construction is tested against `git hash-object`.
- Review branch creation is create-only. An existing branch is reused only if its
  commit matches exactly; another branch head is never overwritten or adopted.
- An uncertain PR creation is reconciled by listing the exact head across all
  states. Only one open draft with matching numeric author/repository IDs, exact
  refs/SHAs, title and body can be recorded as opened. Changed or closed PRs,
  duplicate matches and unreserved existing PRs stop processing.
- If a reserved POST has no provable matching PR, the command reports
  `uncertain_no_matching_pr`. It does not send that POST again. Investigate on
  GitHub; there is no blind-reset/repost option. After deliberate manual resolution,
  rerunning `--apply` can reconcile an exact matching draft under the same identity.
- A moved base branch invalidates the request. Prepare a fresh local plan against
  the current destination and bind it again; no automatic rebase or force-push occurs.

The same durable database is required across invocations. First binding creates
version-1 `publication_schema`, `publication_requests` and `publication_audit` tables.
Local migration first creates a SQLite backup; shared mode preserves prior
revisions. Schema validation checks source approvals and exact audit/state history.

## Inspect recorded progress

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 publication-pr-status REQUEST_SHA256
```

Status reads the durable local/shared receipt and needs no publishing token. It
records creation history, not live merge/deployment status. `publication_authorized`
always stays false for this staging receipt. No Issue command or scheduled workflow
can invoke this path automatically. [Phase 10c](publication-releases.md) adds a
separate final authorization and manual-merge/static-deployment verification ledger.
