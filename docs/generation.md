# Phase 6: AI content generation

Phase 6a implements a provider interface, versioned structured schemas and an
offline mock preview. The mock selects evidence IDs deterministically; the agent
renders fixed technical sentences, a case-study outline and clarification
questions. It is a scaffold, not real model-written narrative. No inference
service, API key, model download or GitHub token is needed for file previews.

## Try it on Windows

Run from the repository root with the existing development environment:

```powershell
New-Item -ItemType Directory -Force .portfolio-agent | Out-Null
.\.venv\Scripts\python.exe -m portfolio_agent analyze cbertrand451/portfolio-agent --source . | Set-Content -Encoding utf8 .portfolio-agent/phase6-analysis.json
.\.venv\Scripts\python.exe -m portfolio_agent draft-preview --analysis-file .portfolio-agent/phase6-analysis.json
.\.venv\Scripts\python.exe -m portfolio_agent draft-preview --analysis-file .portfolio-agent/phase6-analysis.json --targets card
```

The ignored `.portfolio-agent` folder is excluded from analysis. UTF-8 reports
with or without a BOM are accepted. Inspect `summary`, `sections`, file evidence,
`clarification_questions`, `omitted_facts` and `limitations`. A card-only preview
has no case-study sections. These commands execute no inspected code, contact no
network service and create no task database. Output is JSON on stdout; redirect
it to another ignored file if you want to save it.

A file preview accepts an unapproved local report. Schema, evidence references
and inventory fingerprints are checked for consistency, but they do not prove
who produced the file or authenticate its claims against source. Do not use a
file preview as approval or publication authority.

For an existing real analysis task, finish the
[analysis review workflow](analysis-jobs.md), then run:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent draft-preview --task TASK_ID
```

Use the same global `--state PATH`, or explicit `--config CONFIG --shared`, as the
analysis workflow. This reads the immutable report from a completed approved
analysis task. It rejects simulated, unfinished or unapproved tasks and cannot
widen their `card`/`case_study` targets. Shared previews require existing private
state access and perform remote reads. Previews do not change task state, store
new artifacts, approve content, render pages or publish anything. Analysis
approval and content approval remain separate decisions.

## Provider contract and limits

`ContentProvider.generate_structured(request, schema)` returns bounded UTF-8 JSON.
The supplied schema permits catalog fact IDs, section keys and unknown-field IDs;
it permits no free-form provider prose or executable tools. The parent checks
the request digest, schema, duplicate/unknown IDs, claim count, section relevance,
target scope and all clarification fields before rendering canonical claims.
Invalid output fails with fixed codes and no partial draft or raw diagnostics.

The request digest includes source identity, provider identity, instructions,
selected facts and generation policy. Every selected claim retains its analysis
locator and applicable hashed file evidence. Inventory language counts refer to
the report's bounded inventory rather than a source line or runtime observation.
Raw source, README prose, docstrings, notebook outputs and script commands are not
included in the fact catalog. Repository metadata remains untrusted data.

Optional configuration under `generation` defaults to:

```json
{
  "generation": {
    "provider": "mock",
    "max_facts": 100,
    "max_claims": 20,
    "max_context_bytes": 32768,
    "max_response_bytes": 32768,
    "max_draft_bytes": 131072,
    "timeout_seconds": 5.0
  }
}
```

Only `mock` is currently supported. Facts are truncated in stable order until the
request fits; `omitted_facts` reports that truncation. Responses and final drafts
have independent byte caps. The deadline is checked around the synchronous
provider call: it detects overruns after return but cannot interrupt a blocked
provider. This increment is not an inference process sandbox. Real adapters need
transport deadlines and supervised execution before use in durable worker jobs.

## Next increments and manual AI setup

| Step | Deliverable | Status |
| --- | --- | --- |
| 6a | Provider protocol, schemas, evidence-selected mock previews, offline CLI tests | Implemented |
| 6b | Local Ollama/llama.cpp adapters, explicit model configuration, bounded requests and health checks | Next |
| 6c | Reproducible model benchmarks, factuality/quality checks and richer narrative content | Planned |
| 6d | Durable generation jobs, draft artifacts, approval/review and recovery integration | Planned |

There is nothing to install manually for 6a. For actual inference in 6b, you will
need to install a supported local runner, download an explicitly selected model,
and start its service. Model choice should follow hardware, license, quality and
runtime benchmarks; no model is selected or automatically downloaded now. Ollama
offers a native Windows installer and local API; see its
[official Windows guide](https://docs.ollama.com/windows). Local use does not
require a paid API subscription. Hosted runner setup and resource limits will
need separate validation; availability of a local model does not establish that
it runs acceptably on a hosted CPU runner.

Run `pytest tests/test_generation.py -v` to exercise offline previews, strict
responses, evidence/source identity, scope and approval gates, byte/deadline
limits, safe failures and local/shared read-only task integration. Windows must
permit multiprocessing pipes for the analysis-task fixtures.
