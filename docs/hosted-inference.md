# GitHub-hosted CPU inference

GitHub Actions is the primary deployment target. A laptop service is an optional
development aid, not an always-on dependency. The new hosted helper provisions
Ollama and its model inside an ephemeral Ubuntu x64 runner, uses its loopback API,
and stops its owned server/model processes when the operation finishes.

This increment adds a real hosted benchmark and opt-in setup for the existing
worker template. It does not activate the shared queue, Issue intake, schedules,
content approvals or publication workflows. A benchmark tests fixed synthetic
projects and has no access to application state credentials.

## Run and inspect the benchmark

`.github/workflows/provider-benchmark.yml` supports:

- Manual `workflow_dispatch`: select `smoke` (Python CLI only) or `full` (all three
  synthetic cases), with one or two trials per case.
- An explicit validation lane: pushing `codex/hosted-inference-check` runs one
  full-suite check with two trials per case. No other branch push, PR or schedule
  triggers model provisioning.

The validation lane permits a live test before the workflow is registered on the
repository's default branch. GitHub requires a workflow to exist on the default
branch before `workflow_dispatch` can be triggered. In this repository, `main`
currently has only the initial scaffold, while development is on `develop`.
This increment does not merge development into `main` or change the default branch.
After the workflow reaches the default branch through normal review, use GitHub's
**Actions → Hosted CPU model benchmark → Run workflow** and select the desired ref.
See [GitHub's manual workflow instructions](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow).

The job uses `ubuntu-24.04`, Python 3.11 and Contents read permission. It checks out
the workflow's ref without persisting credentials, installs this package, then
invokes `python -m portfolio_agent.hosted benchmark`. Inputs go through quoted
environment variables and CLI choices, never executable shell interpolation.

Full runs use an independent CPU runner per case, with repeats sequential on each
runner. There is no cross-case model-state sharing or cache. Download each
`hosted-cpu-benchmark-CASE-RUN_ID-ATTEMPT` from the completed run. Its single
JSON report has the `portfolio-hosted-benchmark-v1` contract and contains:

- The pinned Ollama release/archive checksum and model manifest checksum.
- The code revision, workflow ref and per-trial decoding-schema fingerprint.
- Setup time, total time, stage, status and safe setup errors.
- The ordinary [benchmark report](generation.md#repeatable-benchmarks-and-quality-checks-6c),
  including actual runner CPU count/platform, backend version/digest, trial
  latency, validity, evidence/usefulness checks and repeatability.

Setup failure produces a failed JSON report with no benchmark results. A failed
quality/timeout trial also makes the job fail; the report still uploads when the
step completes. Cancellation or the workflow hard limit may interrupt reporting.
A one-trial smoke pass is integration evidence, not model qualification or a
complete comparison. Run the full repeated suite before choosing a production model.

## Pinned candidate and resource bounds

The initial candidate is `qwen2.5:1.5b`, Q4_K_M, listed under Apache 2.0 in its
[official Ollama entry](https://ollama.com/library/qwen2.5:1.5b). It is a candidate,
not an automatically selected production model. The profile is in
`examples/generation-github.json`; runtime pins are in `portfolio_agent.hosted`:

| Item | Value |
| --- | --- |
| Ollama | 0.40.19, official Linux amd64 archive, exact byte count and SHA-256 checked |
| Model manifest | `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b` |
| Execution | CPU-only, one loaded model and one parallel request |
| Context / output | 8192 context tokens / maximum 2048 output tokens |
| Evidence | At most 24 catalog facts / 12 selected claims |
| Request deadline | 180 seconds, reduced by remaining benchmark budget |
| Provisioning budget | 600 seconds for download, extraction, service readiness and model pull |
| Benchmark budget | 600 seconds across metadata and all trials |
| Workflow hard cap | 25 minutes |
| Saved artifact | Small JSON only, one-day retention |

Release checksums came from the official
[Ollama release assets](https://github.com/ollama/ollama/releases/tag/v0.40.19).
The helper downloads the fixed archive URL without running an installer script,
verifies it before extraction and installs only into its owned runner-temp folder.
It runs no `sudo` or global service installation. Model pull is explicit in this
hosted setup; the ordinary agent/preview CLI still downloads nothing. A changed
manifest/tag fails verification until the pin is deliberately reviewed and updated.
Backend-reported model identity is not an independent rehash of model weights.

`OLLAMA_NO_CLOUD=1` disables cloud features, and the service binds only to
`127.0.0.1:11434`. Source/state/API credentials are removed from the environment
given to download/server subprocesses. The worker process retains its existing
scoped credentials. The helper refuses an already occupied port rather than using
or stopping another service. It stops only its own new process group on cleanup.
The machine/OS/event guard rejects laptop and PR-event execution.

There is no persistent model cache: weights and setup logs are discarded with
the runner. This avoids storing a roughly 1 GB model in Actions cache/artifacts,
but every Ollama-enabled run pays setup/download time. Standard public-repository
runner compute is free under GitHub's documented terms; private compute and
artifact/cache storage have separate allowances. See
[runner resources](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
and [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions).
No paid inference API or larger/GPU runner is required by this workflow. Hardware
availability, inference speed and account-wide storage usage are not guaranteed.

## Observed GitHub validation: December 1, 2026

The [full hosted run](https://github.com/cbertrand451/portfolio-agent/actions/runs/46594943835)
passed all six trials at code revision
`0da3bc5871a6eb66c74a4819f2faa5900b8c83b0`. All three cases passed schema and
evidence/usefulness checks, and each pair produced identical ordered fact
selections. Each case used its own standard Ubuntu 24.04 x64 runner reporting
four logical CPUs. Setup took 18.3–19.5 seconds per runner.

| Case | Passing trials | Client latency per trial | Claims per draft |
| --- | --- | --- | --- |
| Python CLI | 2/2 | 42.6–43.0 seconds | 7 |
| Node/Docker service | 2/2 | 49.4–49.5 seconds | 7 |
| Injection/notebook | 2/2 | 38.2–38.4 seconds | 5 |

The [preserved JSON reports](benchmarks/hosted-2026-12-01.json) retain the exact
policies, fingerprints, backend counters and trial data beyond the temporary
Actions artifact's retention. The [regression workflow](https://github.com/cbertrand451/portfolio-agent/actions/runs/46594943733)
also passed on Python 3.11, 3.12 and 3.13 at that revision.

Two earlier hosted probes failed as intended: one reached the output-token cap,
and another returned valid structure but omitted a declared entry point. The
decoder was tightened to bounded category sections and complete coverage when a
small catalog fits. Independent parent validation and quality requirements were
retained. These observations validate this constrained synthetic profile, not
arbitrary repository coverage, free-form editorial quality, private-runner latency
or end-to-end shared production deployment. Mock is still the application default.

## Opt-in worker template

`examples/workflows/portfolio-worker.yml` now calls
`python -m portfolio_agent.hosted worker`. It remains outside the active workflow
folder and retains the existing trusted-ref/repository and automation-enable gates.
The helper validates the Actions context before any download or business action.
Mock-configured workers skip model provisioning. Explicit Ollama workers provision
only this pinned candidate on loopback, with CPU mode, context at most 8192 and
output at most 2048. Other profiles fail before queue work.

For reviewed activation, combine the `generation` section from
`examples/generation-github.json` with the existing shared-state/dispatch/discovery
configuration. Keep the state/dispatch/issue tokens scoped as described in the
[activation guide](dispatch.md). Allow setup time inside the worker hard cap;
an 80-minute `job_budget_seconds` value leaves room for provisioning and cleanup.
Every Ollama-configured worker invocation provisions the model, including runs
that ultimately process only analysis/review work; lazy provisioning is not
implemented here.

Frozen generation descriptors remain authoritative. Changing the global worker
configuration does not convert older queued jobs to this model, CPU policy or
endpoint. Enqueue matching jobs explicitly in an environment where their model
is available; enqueue and digest-bound content approval remain trusted manual
commands in this increment. Unsupported frozen jobs can fail/retry under existing
limits. The worker template does not add automatic generation enqueue, bypass
approval or publish anything. Prepared draft recovery still reuses saved output
without repeating inference.

Before enabling the shared worker, validate hosted inference and separately finish
the shared bootstrap/dispatch/token/approval drills. This benchmark alone does
not establish that the whole agent is deployed or autonomously operating on GitHub.

## Local verification

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_hosted.py tests/test_actions.py -v
```

Tests use small fake archives/processes/providers. They verify platform/event
guards, checksum-before-extraction, digest mismatch, bounded subprocesses, secret
isolation, setup-failure reports, owned cleanup and worker preflight. They never
download a model or start Linux services on the developer computer.
