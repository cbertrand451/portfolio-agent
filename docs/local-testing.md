# Testing locally on Windows

Run from the actual repository folder, one level inside the Codex workspace:

```powershell
cd C:\Users\12248\OneDrive\Desktop\DataScienceProjects\portfolio_agent\portfolio-agent
$python = ".\.venv\Scripts\python.exe"
```

Calling the existing virtual environment's interpreter directly does not require
activation. For a new checkout, run `python -m venv .venv`, then
`& $python -m pip install -e '.[dev]'` once (requires network access).

## Automated checks

```powershell
& $python -m pytest -q
& $python -m ruff check .
& $python -m ruff format --check .
```

To focus on the new behavior:

```powershell
& $python -m pytest tests/test_commands.py tests/test_projects.py -v
```

For coverage use `& $python -m pytest --cov=portfolio_agent --cov-report=term-missing`.
Tests use temporary databases and simulated workers. They need no token, create
no GitHub Issues, download no models, and publish nothing.

## Interactive offline demo

Keep this PowerShell window open to reuse the variables. The demo configuration
uses a separate database and test allowlist, not your real discovery configuration.

```powershell
$demoArgs = @("-m", "portfolio_agent", "--config", "examples/commands-demo.json")
& $python @demoArgs demo-init
& $python @demoArgs projects
```

Expect repository ID `1`, state `discovered`, and no tasks. The synthetic registry
links `demo/project` to approval Issue `1`; no Issue exists on GitHub. `demo-init`
refuses an existing database or a non-demo configuration.

Simulate eligibility approval and retain the task ID:

```powershell
$decision = & $python @demoArgs command --issue 1 --comment-id 101 --actor demo-owner --body "/portfolio ready" | ConvertFrom-Json
$taskId = $decision.task_id
$decision
& $python @demoArgs projects
```

Expect state `ready`, one READY task, and targets `case_study` and `card`.
Replay the same comment to test duplicate protection:

```powershell
& $python @demoArgs command --issue 1 --comment-id 101 --actor demo-owner --body "/portfolio ready"
```

Expect `replayed: true`, the same task ID, and no additional task. Reusing comment
ID `101` with changed contents is rejected. New intentional requests need new IDs.

Run until the simulated approval wait:

```powershell
& $python @demoArgs run
& $python @demoArgs projects
```

Expect project state `draft` and task state `WAITING_FOR_USER`. Running `run` again
now reports zero steps. Approve the simulated stage and complete it:

```powershell
& $python @demoArgs approve $taskId
& $python @demoArgs run
& $python @demoArgs projects
```

Expect task state `COMPLETED`; the project remains `draft`. No real card, page,
PR, or deployment has been generated, and no publication has been authorized.

Request a card-only update and inspect the audit:

```powershell
& $python @demoArgs command --issue 1 --comment-id 102 --actor demo-owner --body "/portfolio update-card"
& $python @demoArgs projects
& $python @demoArgs project-audit
```

Expect an additional READY task whose targets contain only `card`. The original
task and outputs remain. `/portfolio update` requests only the case study;
complete or cancel pending work before requesting another update.

Try an unauthorized actor:

```powershell
& $python @demoArgs command --issue 1 --comment-id 103 --actor stranger --body "/portfolio ignore"
```

Expect exit code `2` and `unauthorized_actor`, with no project or task changes.
The actor flag is a trusted local simulation input, not remote authentication.

An authorized `/portfolio defer` or `/portfolio ignore`, with a fresh comment ID,
cancels queued/waiting/retry work. Running tasks reject that decision. Neither
command deletes outputs. `/portfolio status` reports current progress; replayed
comments return their original historical result.

## Repeat with a fresh database

Preserve the previous database and set a new shared path for all demo commands:

```powershell
$demoArgs = @("-m", "portfolio_agent", "--config", "examples/commands-demo.json", "--state", ".portfolio-agent/commands-demo-2.sqlite3")
& $python @demoArgs demo-init
```

Do not delete real state to retry notifications. The command service makes a
SQLite backup before its first migration of an existing database, preserving
task snapshots and discovery reservations.

## GitHub testing

Discovery and approval-Issue delivery retain Phase 2 behavior. `notify` previews;
`notify --apply` writes Issues. Read [discovery](discovery.md) before using the
latter with real configuration.

GitHub comments can now be ingested explicitly, verified against the REST API, and
answered through the CLI. See [GitHub command testing](github-commands.md). Posting
a comment alone does not launch a worker; automatic Actions dispatch still needs
Phase 4's shared-state design. This offline demo validates local decisions and queueing.

## Phase 4a storage tests

The shared snapshot contract and HTTP adapter can be tested without credentials:

```powershell
& $python -m pytest tests/test_shared.py tests/test_github.py -v
```

Tests simulate independent writers, stale revisions, timeout recovery and corrupted
state. They do not create a remote state repository or upload your local database.
See [Phase 4 orchestration](orchestration.md) for the read-only `shared-status`
command and the remaining dispatch work.

## Phase 4b shared runtime tests

```powershell
& $python -m pytest tests/test_database.py tests/test_shared.py -v
```

These add complete cross-runner database and worker-ownership tests without
credentials or live GitHub writes. Follow [shared runtime setup](shared-runtime.md)
for explicit import/bootstrap and `--shared` operations. Existing local demo
commands remain local and unchanged; `demo-init` cannot run in shared mode.

## Phase 4c dispatch tests

```powershell
& $python -m pytest tests/test_dispatch.py tests/test_actions.py tests/test_github.py -v
```

These simulate dispatch and recovery without starting Actions runs. In configured
shared mode, `dispatch` and `dispatch-status` preview the durable queue; only
`dispatch --apply` or `reconcile --apply` may send workflow requests. See
[dispatch testing and activation](dispatch.md). Workflow examples are outside the
active workflow directory and require explicit opt-in.
