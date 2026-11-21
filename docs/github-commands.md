# Testing GitHub Issue commands

Phase 3 supports explicit command intake from GitHub against one durable local
database. It does not install a webhook server, poll in the background, or dispatch
Actions workers. All generation remains simulated. No command publishes content.

For an entirely offline test, use [local testing](local-testing.md). The automated
suite covers GitHub intake with fake HTTP/API responses and creates no real comments:

```powershell
cd C:\Users\12248\OneDrive\Desktop\DataScienceProjects\portfolio_agent\portfolio-agent
$python = ".\.venv\Scripts\python.exe"
& $python -m pytest tests/test_ingress.py tests/test_github.py -v
```

## Configure a deliberate live test

Use the same real configuration and state database used for `discover` and `notify`.
The synthetic offline demo's Issue does not exist on GitHub and cannot be ingested.
If starting fresh, follow [discovery](discovery.md) to scan, preview, and explicitly
create approval Issues. Issue creation can notify subscribers.

Add this top-level entry alongside `discovery` in your existing local JSON config,
replacing the example with the GitHub login allowed to give approval:

```json
"issue_commands": {
  "authorized_users": ["YOUR-ACCOUNT"]
}
```

The default is an empty allowlist. Reviewer mentions and repository ownership do
not grant access. Keep credentials out of JSON, source, logs, and command arguments.

Provide `GITHUB_TOKEN` through your session's secret mechanism. This increment uses
a personal access token (fine-grained preferred) or GitHub App user access token.
It verifies the responder identity using `GET /user`; GitHub App installation tokens
and Actions automation are future work. Give the token metadata read and Issues
read/write on the public approval destination. No Contents write or Actions write
is required. Source repositories remain public and are read for metadata only.

See the official [comment API](https://docs.github.com/en/rest/issues/comments) and
[authenticated-user API](https://docs.github.com/en/rest/users/users#get-the-authenticated-user)
for supported token types and permissions. The existing adapter retains its pinned
API-version header, timeout/size/page limits, fixed host, and redirect prohibition.

Set your shared command arguments from the repository folder:

```powershell
$githubArgs = @("-m", "portfolio_agent", "--config", "discovery.local.json")
& $python @githubArgs registry
```

Choose a notification with status `linked` and its Issue number. Source repositories
must still be eligible in the latest successful scan. The agent and destination
repositories themselves remain excluded from generation.

## Post a new comment, then preview intake

Open the linked approval Issue on GitHub and post one standalone command, such as:

```text
/portfolio ready
```

Use the comment's menu to copy its link. The number after `#issuecomment-` is the
comment ID; the Issue number is the number in the Issue URL. Use a new comment
instead of editing an existing one. Edited comments are not accepted in this phase.

For example, replace the following IDs with the actual values:

```powershell
$issueNumber = 7
$commentId = 123456789
& $python @githubArgs ingest-comment --issue $issueNumber --comment-id $commentId
```

This preview reads GitHub and existing local state, but changes neither project
state nor schemas and posts nothing. It reports the verified author, parsed command,
source ID, and any syntax/live-eligibility error. State-dependent validation occurs
when applying the decision. There is no `--actor` or `--body` on this command.

The agent checks the linked Issue/destination, public destination availability,
open/unlocked Issue, absence of a pull-request association, comment's actual Issue
URL, author allowlist, and unchanged creation/update timestamps. Generation requests
also refetch source metadata to verify stable identity and current eligibility.
Ordinary discussion and bot comments are ignored.

## Apply and inspect the result

After reviewing the preview:

```powershell
& $python @githubArgs ingest-comment --issue $issueNumber --comment-id $commentId --apply
& $python @githubArgs projects
& $python @githubArgs comment-deliveries
& $python @githubArgs comment-deliveries --audit
```

`--apply` commits the accepted decision and response intent atomically, then posts
one confirmation on the Issue. An authorized invalid command receives a fixed safe
error response with no project/task changes. Unauthorized users receive no remote
response. API/verification failures stop with a safe error instead of executing work.

Replaying the same command returns its recorded result without another task or
response. Reusing the same comment ID with a changed author/body/Issue is rejected.
Rejected decisions are durable too; a rejected update is not silently reconsidered
if the project later becomes eligible. Post a new comment to make a new request.

`/portfolio ready` marks the simulated task ready; it does not run the worker.
Invoke `run` explicitly, then inspect `projects`. The simulated approval wait still
uses the trusted local `approve TASK_ID` command. `/portfolio status` creates a
fresh status response, while a repeated intake returns its historical result.
Card-only and case-study-only requests retain separate scopes and cannot overlap
active work for that project. No publication command is introduced.

## Recover a missing confirmation

A local decision may already be committed even if its remote confirmation fails.
Inspect `comment-deliveries`; do not issue a new command merely to retry delivery.

```powershell
& $python @githubArgs deliver-comment --issue $issueNumber --comment-id $commentId
```

This command uses the stored response intent only. It never re-executes the decision
and does not require the original comment to remain unedited or undeleted. It may
post a previously pending reply on a closed, unlocked Issue. A locked Issue blocks
new posts, but existing responses can still be reconciled.

Delivery states:

- `pending`: no POST has been reserved. Fix read/authentication/access errors, then
  invoke delivery again; it can safely reserve the first POST.
- `uncertain`: a reservation committed before a POST or before a crash. The agent
  searches for its exact response body by the reserved sender ID and Issue URL.
  It never automatically repeats the POST if no response is visible.
- `delivered`: the response ID is saved. Deletion/editing of that remote response
  never triggers automatic recreation.

If uncertainty persists, wait for any outstanding invocation, inspect the Issue,
then retry reconciliation. If a response definitely does not exist, an operator
using the originally reserved sender account may manually post the exact stored
`response_body` from `comment-deliveries`, including its marker, and reconcile
again. Copied markers from another author or changed bodies are not trusted.
Do not delete reservations or the database to force another POST.

The additive comment schema is version 1 and uses `comment_receipts` and
`comment_audit`. A SQLite backup named `STATE.before-comments-IDENTIFIER.sqlite3`
precedes its first migration. Earlier project, task, discovery and notification
schemas/data are preserved; unsupported versions fail closed.

## Next infrastructure step

Phase 4 must establish shared durable state, safe cross-runner ownership, worker
dispatch and reconciliation before enabling automatic Actions events. Independent
runner-local SQLite files cannot coordinate command identity or response delivery.
Keep one local installation/database for all manual commands until then.
