# Phase 6: AI content generation

Phases 6a–6c implement a provider interface, versioned structured schemas,
mock/local inference previews and repeatable evidence-selection benchmarks.
The mock selects evidence IDs deterministically; the agent
renders fixed technical sentences, a case-study outline and clarification
questions. It is a scaffold, not real model-written narrative. No inference
service, API key, model download or GitHub token is needed for mock file previews.
Configured local providers contact only the selected loopback server.

Phase 6c adds readable `narrative` paragraphs whose `fact_ids` refer back to the
validated claims. Each paragraph joins the exact grounded claim text; it adds no
unverified explanations of purpose, architecture, decisions or impact. Those
subjects remain clarification questions for human review.

## Try it on Windows

Run from the repository root with the existing development environment. In this
checkout, the outer `portfolio_agent` folder contains the inner `portfolio-agent`
Git repository; the virtual environment is inside the inner folder. If your
terminal is in the outer folder, run `Set-Location .\portfolio-agent` first.
Verify `Test-Path .\.venv\Scripts\python.exe` prints `True` before proceeding:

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
The decoding schema also fixes the exact request digest and enumerates available
fact IDs. Independent parent checks still apply when a backend ignores schema
features. Every unknown field is required exactly once.
Decoding fixes the inventory summary and clarification list, uses ordered
sections with disjoint category catalogs, and caps each section so their combined
claims fit the configured budget. The model selects evidence within those bounded
sections. This avoids long repeated fact lists while retaining independent
duplicate, relevance, scope and claim-count checks.
When a section's complete catalog fits its allocated budget, decoding requires
that full count; larger catalogs remain selective. Benchmark reports record the
decoder contract and actual response-schema hash so decoding changes are visible.

New requests use `portfolio-draft-request-v2`; new preview output uses
`portfolio-content-draft-v2`, schema version 2, with required narrative paragraphs.
The provider's selected-ID response keeps its version-1 shape. Existing standalone
preview files are not rewritten, and task snapshots, analysis artifacts and legacy
stage checkpoint contracts are unchanged. Update consumers of standalone JSON to
recognize the new preview version before adopting it.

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

`mock` remains the default; `ollama` and `llama_cpp` require an explicit model.
Facts are truncated in stable order until the
request fits; `omitted_facts` reports that truncation. Responses and final drafts
have independent byte caps. The deadline is checked around the synchronous
provider call. Local HTTP adapters additionally apply socket timeouts and a
watchdog that interrupts the socket at the absolute request deadline, including
slow headers or body chunks. The preflight health/model check and inference share
one deadline. Closing a client connection does not guarantee that a server stops
computation. Supervised durable generation jobs remain Phase 6d work.

## Local inference setup (6b)

The adapters let a local model select fact IDs under the same strict schema.
Parent-rendered sentences and approval restrictions remain unchanged. Richer
narrative generation and model recommendations belong to 6c. Model tags/aliases
may change, and a seed/zero temperature does not prove reproducibility or quality.
A development smoke check found an existing local `llama3.1:latest` installation:
availability passed, but a tiny preview request reached its 120-second deadline
without returning content. This confirms the timeout path, not successful model
generation. No real model has been benchmarked or validated for regular use.

The agent installs nothing, starts no service and downloads no model. Choose one
of the following backends; you do not need both. No paid API key is used.

### Ollama on Windows

1. Install Ollama using its [official Windows guide](https://docs.ollama.com/windows).
2. Disable cloud features in the runner and restart it. Ollama documents
   `OLLAMA_NO_CLOUD=1` or `disable_ollama_cloud` in its server configuration in the
   [local FAQ](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features).
   The server controls model execution; a loopback URL alone cannot prove that
   a service performs all computation locally.
3. Explicitly select and download a local model appropriate for your machine
   using `ollama pull MODEL_NAME`. Review its license and disk requirements.
   No particular model is selected by this project yet.
4. Start the local service if it is not running. Copy the example to an ignored
   local configuration and replace `REPLACE_WITH_INSTALLED_MODEL` with its exact
   installed name:

```powershell
Copy-Item examples/generation-ollama.json generation.local.json
notepad generation.local.json
.\.venv\Scripts\python.exe -m portfolio_agent --config generation.local.json provider-health
.\.venv\Scripts\python.exe -m portfolio_agent --config generation.local.json draft-preview --analysis-file .portfolio-agent/phase6-analysis.json
```

The health check reads `/api/tags` and requires the configured model to be
available. Entries marked as remote are rejected, as are `-cloud` model names.
Inference uses `/api/generate`, nonstreaming schema output, bounded context/output
settings, seed zero and temperature zero. It requests unloading afterward.
The transport never calls a pull endpoint. See the official
[generation](https://docs.ollama.com/api/generate) and
[model-list](https://docs.ollama.com/api/tags) contracts.

### llama.cpp server alternative

Obtain a suitable licensed GGUF model and `llama-server` separately. Start the
server bound to loopback, using an explicit model file and a stable alias:

```powershell
llama-server -m "C:\path\to\selected-model.gguf" --alias portfolio-local --host 127.0.0.1 --port 8080 -c 16384
```

In another terminal at the repository root:

```powershell
Copy-Item examples/generation-llama-cpp.json generation.local.json
.\.venv\Scripts\python.exe -m portfolio_agent --config generation.local.json provider-health
.\.venv\Scripts\python.exe -m portfolio_agent --config generation.local.json draft-preview --analysis-file .portfolio-agent/phase6-analysis.json
```

The model setting must match a `/v1/models` ID (the example uses the configured
alias). The adapter requires `/health` to report ready, then calls
`/v1/chat/completions` with JSON schema output, no tools and no streaming.
`max_output_tokens` controls the request's output budget. For llama.cpp, configure
the context capacity on the server with `-c`; the `context_tokens` client setting
controls Ollama's context option. See the
[official server documentation](https://github.com/ggml-org/llama.cpp/tree/master/tools/server).

### Limits and diagnostics

Only explicit HTTP loopback addresses are accepted: `127.0.0.1`, `localhost`
(normalized to `127.0.0.1` without DNS lookup), or `[::1]`, with a port. Paths,
credentials, queries and fragments are rejected. Defaults are ports 11434 for
Ollama and 8080 for llama.cpp. HTTP proxies and environment credentials are not
used. Redirects, compression, malformed/duplicate-key JSON, excessive envelopes,
incomplete output and tool calls are rejected. There are no automatic retries or
fallbacks to mock. The provider identity and model are recorded in each preview.

`provider-health` writes no task state. Mock health is offline. Local health
confirms server/model availability, not factual quality or inference speed.
Use a larger `generation.timeout_seconds` than the five-second mock default for
actual inference; the examples allow 120 seconds (maximum 600). Safe error codes:

| Code | Next action |
| --- | --- |
| `provider_connection_failed` | Start the runner and check its loopback port |
| `provider_model_not_available` | Check the exact installed model name or server alias |
| `provider_unavailable` | Wait for server/model loading and rerun explicitly |
| `provider_deadline_exceeded` | Inspect runner capacity; raise the configured timeout if appropriate |
| `provider_model_or_endpoint_not_found` | Check model name and server API compatibility |
| `provider_incomplete_or_mismatched_result` | Check the model/output budget and backend compatibility |
| `generation_invalid_*` / `generation_request_mismatch` | The model failed schema/evidence checks; review model suitability |

Invalid output produces no partial preview. Never interpret a successful preview
as permission to publish. Tests use simulated loopback servers rather than real
models; hardware, model quality and hosted-runner feasibility are still unverified.

## Repeatable benchmarks and quality checks (6c)

Run the offline reference suite first from the inner repository folder:

```powershell
New-Item -ItemType Directory -Force .portfolio-agent | Out-Null
.\.venv\Scripts\python.exe -m portfolio_agent benchmark-provider --repetitions 2 | Set-Content -Encoding utf8 .portfolio-agent/mock-benchmark.json
Get-Content .portfolio-agent/mock-benchmark.json | ConvertFrom-Json | Select-Object status,summary | ConvertTo-Json -Depth 5
```

The version-1 benchmark report records fixed synthetic Python CLI, Node/Docker
service, and injection/notebook cases. Fixture and analysis fingerprints, parser
runtime, generation policy, backend identity and client environment are retained.
The benchmark never reads your project sources, executes fixture code, contacts
GitHub, creates task state, starts runners or downloads models. Explicit local
provider configurations contact only their configured loopback server.

Use your edited local provider configuration to run the same cases on a model:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --config generation.local.json benchmark-provider --cases python_cli --budget-seconds 90 | Set-Content -Encoding utf8 .portfolio-agent/model-benchmark.json
```

`--cases` accepts one or more of `python_cli`, `node_service`, and
`injection_notebook`. `--repetitions` is 1–3 (default 1); the suite has at most nine
trials. `--budget-seconds` is 0.05–600 (default 60) for the whole command, including
metadata preflight. Individual request timeouts are reduced to the remaining
budget. Fixture/preparation work and between-trial budget checks are cooperative;
local HTTP I/O uses the existing absolute deadline/watchdog. Exhausted or unavailable
trials are explicitly `not_attempted`; they never count as success. There are no
automatic retries, warmup generations or fallbacks.

Exit 0 means every trial passed the bounded suite. Exit 1 means a failed,
quality-failed or unattempted trial; the report is still printed. Invalid options
exit 2. Keep reports in an ignored folder and inspect the JSON even after exit 1.

Interpret these fields separately:

| Field | Meaning |
| --- | --- |
| `schema_valid` | Generation passed strict IDs, source scope, request digest, evidence and unknown-field validation |
| `quality.issues` | Useful evidence categories, supported claims, narrative consistency, unknowns and injection/output suppression checks |
| `quality.selected_fact_coverage` | Selected unique facts divided by the retained catalog; omitted facts are reported separately |
| `elapsed_seconds` | High-resolution client-observed latency, including preflight and validation |
| `backend_metrics` | Allowlisted Ollama duration counters in nanoseconds and token counts; unavailable metrics remain absent |
| `backend.model_digest` / `backend_version` | Backend-reported model digest/version; unsupported or unavailable identity remains unverified |
| `summary.repeatability` | Whether at least two valid trials selected identical ordered facts; a single valid trial is inconclusive |

Valid empty JSON selections fail the usefulness checks. Claim evidence and exact
paragraph text are checked independently of the provider. Synthetic tests assess
bounded evidence selection; passing them does not establish factual completeness,
editorial quality, deployed behavior or production readiness. Unsupported story
details remain human questions. Model weight digests are backend-reported and are
not a local rehash of model files. A digest change during the run fails quality.

For comparisons, match `suite_sha256`, cases, generation policy, runtime,
repetitions and machine conditions. Compare successful-trial latency separately
from timeouts; a fast failure is not a faster usable model. The summary's attempt
latency includes failures, so use individual trial statuses when comparing.
Reports do not measure peak RAM, actual GPU use, model license suitability or
hosted-runner quota feasibility. Runner warm/cold state is not guaranteed; Ollama
continues to receive `keep_alive: 0` after each request. No production model is
automatically selected and mock remains the default.

### CPU fallback diagnostics

Ollama supports per-request GPU layer control through `num_gpu` in its
[official options type](https://github.com/ollama/ollama/blob/main/api/types.go).
Set `generation.ollama_gpu_layers` to 0 to test CPU-only inference, or leave it
unset for the runner default. The option is accepted only for Ollama and is
included in benchmark policy and request fingerprints. It does not change the
runner's global configuration. llama.cpp GPU/context configuration remains a
server startup concern.

For small-case CPU diagnostics, copy `examples/generation-ollama-cpu.json` to
`generation.local.json`, replace the model placeholder, then run the single-case
benchmark above. The example's 4096-token context is intended for small synthetic
cases; assess context capacity before using it on larger repository previews.

Development observations on the existing `llama3.1:latest` installation: model
availability passed, but the default offloaded structured request timed out, as
did a one-token request without a schema. A CPU-only one-token diagnostic returned
in approximately 10 seconds. This implicates the offloaded execution path under
the tested conditions, but does not identify a specific driver or hardware fault.
The complete Python CLI benchmark still exceeded a 90-second CPU-only budget;
the model is not validated for regular portfolio generation. Local reports retain
the exact model digest/version, policy, elapsed time and failure code. These are
single-machine observations, not a controlled comparison or hosted-runner result.
The committed code changes no server settings and downloads no model.

## Next increments and manual AI setup

| Step | Deliverable | Status |
| --- | --- | --- |
| 6a | Provider protocol, schemas, evidence-selected mock previews, offline CLI tests | Implemented |
| 6b | Local Ollama/llama.cpp adapters, explicit model configuration, bounded requests and health checks | Implemented; real-model validation pending |
| 6c | Reproducible model benchmarks, factuality/quality checks and grounded narrative paragraphs | Implemented; production model selection and editorial review remain open |
| 6d | Durable generation jobs, draft artifacts, approval/review and recovery integration | Implemented for local/shared manual operation; hosted/model qualification remains open |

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
permit multiprocessing pipes for the analysis-task fixtures. Run
`pytest tests/test_local_providers.py -v` for adapter payloads, model availability,
real loopback HTTP previews, proxy/credential isolation, malformed envelopes,
response limits and slow-header deadlines. No model downloads are part of tests.
`pytest tests/test_benchmarks.py -v` checks fixed fixture identities, deterministic
mock results, quality failures, budget exhaustion, safe partial reports, model
digest changes, narrative grounding and offline CLI behavior.

Phase 6d connects approved real analysis to separate durable generation/review
tasks. See the [saved draft and content-review walkthrough](generation-jobs.md)
for `enqueue-generation`, `generation-draft`, `approve-content`, snapshot version
3, supervised workers and recovery. Standalone previews still grant no task or
publication authority. Broader model qualification/editorial quality remains open.

GitHub Actions is the primary runtime target. Use the
[hosted CPU benchmark](hosted-inference.md) to measure the pinned candidate on an
actual runner. Local performance observations do not establish hosted feasibility;
the laptop remains optional. The existing worker template now supports explicit
runner-local Ollama provisioning without activating shared automation.
