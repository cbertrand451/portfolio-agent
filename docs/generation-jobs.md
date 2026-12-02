# Phase 6d: durable generation and content review

Generation is an explicit new task linked to a completed, approved real analysis.
It does not extend or modify that analysis task. The new pipeline is
`QUEUED → ready → generate → approval wait → approve-content → approved completion`.
Saved drafts are immutable evidence-linked JSON, not portfolio pages. Content
approval does not authorize publishing, creating PRs or changing either portfolio.

Mock remains the default and produces grounded template paragraphs. Existing
Ollama performance observations do not qualify a model for regular use; see
[benchmarks and model setup](generation.md). Real local inference is opt-in.

## Windows walkthrough

Run from the inner `portfolio-agent` repository folder where
`Test-Path .\.venv\Scripts\python.exe` returns `True`. Use a completed analysis
task from the [analysis-job walkthrough](analysis-jobs.md), with the same state
path/configuration. A standalone `analyze` report or `draft-preview` file is not
an approved analysis task and cannot be promoted to a durable generation job.

```powershell
$generationState = ".portfolio-agent/analysis-job-demo/state.sqlite3"
$analysisTaskId = "COMPLETED_ANALYSIS_TASK_ID"

$generationTask = .\.venv\Scripts\python.exe -m portfolio_agent --state $generationState enqueue-generation $analysisTaskId --key content-v1 | ConvertFrom-Json
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState ready $generationTask.id
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState run

$draftReview = .\.venv\Scripts\python.exe -m portfolio_agent --state $generationState generation-draft $generationTask.id | ConvertFrom-Json
$draftReview.draft.narrative | Select-Object key,text
$draftReview.draft.clarification_questions
$draftReview.draft_sha256
```

Inspect the complete draft's facts/evidence, limitations, unknowns and target
scope before deciding. The task should be `WAITING_FOR_USER`, and the report's
`review_state` should be `awaiting_content_review`. Then explicitly approve that
exact draft, or reject it:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState approve-content $generationTask.id --draft-sha256 $draftReview.draft_sha256
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState run
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState generation-draft $generationTask.id

# Alternative, before approving/completing:
# .\.venv\Scripts\python.exe -m portfolio_agent --state $generationState reject $generationTask.id
```

`approve-content` records a digest-bound approval receipt and READY continuation;
the next `run` completes the task after revalidating its saved draft. The ordinary
`approve` command deliberately rejects generation tasks. A wrong digest, an
unreached review stage, a repeated approval or a cancelled task fails without
changing review state. A generation task cannot reach completion without a
receipt matching its current draft pointer. Completed generation means reviewed
content, not rendered pages or publication.

`generation-draft` is read-only. It returns the validated artifact, its hash, and
a task-derived `review_state`: `awaiting_content_review`, `approved`, or `rejected`.
The immutable draft's own `status` stays `unreviewed_preview`; the separately
stored task receipt carries the approval. No JSON blob is rewritten to make it
look approved. The draft can be inspected after rejection. To revise/regenerate,
create another explicit generation job with a new idempotency key; in-place draft
editing, narrative feedback and revision automation remain future work.

## Identity, scope and configuration

`enqueue-generation ANALYSIS_TASK_ID --key KEY` defaults to the approved analysis
targets. Optional `--targets card` or `--targets case_study` may narrow that scope;
they cannot widen it. `--priority` uses the existing queue policy. Reusing a key
with the same source, scope, priority and generation policy returns the existing
task. Reusing it with different options fails. Creating a task does not approve
execution; `ready` remains required.

The frozen descriptor includes the parent analysis task/ref, source identity and
analysis policy, selected targets, generation policy and current content/request
contracts. Later configuration changes do not silently replace a queued task's
model, prompt budget or output scope. An observed model digest is captured when
the local provider exposes one. A changed observable digest fails generation;
aliases/backends without digests remain unverified. This is backend-reported
identity, not independent verification of model weights or a model-quality gate.

To opt into a local model, supply the edited local configuration when enqueuing:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --config generation.local.json --state $generationState enqueue-generation $analysisTaskId --key local-content-v1
```

Local enqueue checks model availability; mock enqueue contacts no model service.
The worker host must have the configured runner/model available at that loopback
endpoint. The agent installs/starts/downloads nothing. Operational lease, process,
stage and job-budget limits continue to use runtime configuration, and may stop a
request earlier than its frozen provider timeout. No backend is implicitly
changed to mock after failure.

Use explicit `--config CONFIG --shared` instead of `--state` for the shared
runtime. It reads/writes the configured private state/artifact repository using
the existing state credentials. Local SQLite/artifacts are not a shared fallback.
New generation tasks are not automatically added to project Issue mappings, and
content approval is a trusted local CLI action in this increment. Issue commands,
hosted runner activation and publication remain separate workflows.

## Persistence, supervision and recovery

The parent reads and validates the approved immutable analysis artifact. A spawned
generation worker receives only that report and frozen job policy, without GitHub
API objects or source/state credentials. The parent renews ownership while the
worker runs, and existing cancellation/time/process limits apply. A disconnected
or killed client does not guarantee that the external model server stops work.

The child returns bounded structured draft JSON. Before saving it, the parent
replays selected IDs through the trusted renderer and compares the complete draft:
source identity, scope, provider, request hash, claims/evidence, questions,
paragraphs and limitations must match. This validation invokes no model.

The validated draft is stored in a version-1 immutable wrapper with generation
task ID and frozen descriptor. The queue holds only `draft:SHA256:SIZE`, never its
body. Draft wrappers and stage receipts use existing 256 KiB artifact limits;
generation IPC uses the bounded larger result channel. A provider's standalone
draft cap does not override the wrapper/storage limit. Oversize or invalid results
do not advance the checkpoint.

A small immutable stage receipt is owner-fenced into the existing checkpoint
table before progress is committed. After a crash, a matching registered receipt
and validated draft are reused without inference. Unregistered orphan blobs grant
no progress. Missing, corrupt, incompatible or wrong-identity receipts/artifacts
stop recovery; they are never silently accepted or replaced by new model output.
Read/recovery/review validation can proceed from saved local-model output without
calling that model again. Shared conditional writes preserve the existing
uncertain-save and conflict handling.

Failed inference records `generation_failed`; invalid child drafts record
`invalid_worker_result`; supervised deadlines record `stage_timeout`. Retries
follow existing capped backoff and maximum attempts, without changing draft
scope/policy or claiming progress. Use `provider-health` and `benchmark-provider`
for local inference diagnostics. Cancellation yields or rejects work according
to the existing task-state rules. Read `status`, `audit`, and `checkpoints --audit`
using the same state/configuration.

## Snapshot compatibility and tests

Explicit generation enqueue upgrades the snapshot to version 3. Local state gets
a consistent `*.before-generation-jobs-*.sqlite3` backup before its first upgrade;
shared state retains remote revision history. Upgrade all agents sharing that
queue before opting in: older version-1/2 agents must reject version 3. No existing
task is automatically converted. Analysis tasks continue working in version-3
snapshots without downgrading them. Legacy task serialization, simulated/analysis
stage hashes and existing stage artifact bytes remain compatible.

Run the offline tests:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_generation_jobs.py -v
```

The suite uses fake public-source/private-artifact APIs and real spawned workers.
It covers local/shared lifecycle and digest approval, backups, frozen policy/scope,
idempotency, uncertain saves, parent revalidation, orphan/prepared recovery,
corrupt artifacts, invalid/failing/timed-out children and immutable source/model
identity checks. No test downloads a model, contacts live GitHub or publishes.

## Optional section-preserving updates (Phase 11c)

The [targeted update guide](feedback-and-updates.md) adds opt-in version-2 generation
descriptors with an earlier approved baseline, impact digest and exact compiled
selection. Unchanged claims keep their text/order while rebinding to the current
catalog evidence. Current code reads both descriptor versions without changing
version-1 serialization or hashes. Version-2 jobs still use snapshot version 3 and
the same execution/content/design gates; older code cannot read those new jobs.
This path currently uses the deterministic mock selector, with no model call for
unchanged sections. Ordinary generation retains configured local-model support.
