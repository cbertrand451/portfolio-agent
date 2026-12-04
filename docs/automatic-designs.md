# Automatic project design drafts

Implementation status: the validation branch has completed a real hosted-model
run, but its artwork failed visual review. See the [retained trial](model-qualification/qwen-design-v1/README.md).
The scheduled workflow has not been installed on `main`; unattended discovery is
not active. Mechanical success is not a claim that the model matches the pilot.
The [stronger-model component trial](model-qualification/components-v1/README.md)
also remains visually unqualified; it did not change the production model profile.

The saved human-reviewed target is
[`pilot-previews/illini-basketball-final-v1/`](pilot-previews/illini-basketball-final-v1/).
Its bytes and recipes are retained. This is a craft reference, not a universal
basketball template. Pixelify Sans is bundled with its OFL license for every new
design draft. Source colors take precedence over invented palettes.

## Model and renderer

`python -m portfolio_agent.design_workflow` is a separate draft-only path. It uses
the existing loopback Ollama/llama.cpp provider interface. A director call chooses
the actual subject, metaphor, palette, layout and evidence-linked chapters. Bounded
artist calls return declarative pixel shapes, never executable HTML or programs.
The renderer builds dimensional title art, a framed project card, semantic reading
content, local font assets and a hash-authorized authored interaction runtime.
Trusted code enforces the source accent and readable body contrast, and strips
unverified heading fragments only when the underlying source file is verified.
Every such adjustment is recorded in the draft; unknown source paths are rejected.

Layouts include alternating chapters, an exhibit, field notes, a timeline and a
trail. The model chooses; there is no compulsory basketball player or court path.
Shapes have integer canvas bounds and a fixed palette; models cannot choose image
URLs, scripts, fonts, executable actions or publication destinations. All prose
and artwork remain unreviewed. Evidence links show source material, not proof that
every generated interpretation is correct.

Public source is pinned to a commit and its tree/blob hashes are checked. Readme
and palette excerpts are bounded and treated as data. The original repository is
never checked out, executed or changed. Known palette files omitted by the capped
technical inventory are fetched separately by their verified tree blob IDs.

## Discovery and durable bookkeeping

`.github/workflows/design-preview.yml` polls every six hours on the default
`main` branch. GitHub schedules may be delayed; they do not fire instantly on
repository creation. See [GitHub's event documentation](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
`examples/design-automation.json` specifies the account, exclusions, author and
pinned model profile. One new repository is processed per run, with a 45-minute
job limit; no model setup occurs when there is nothing to generate.

The first successful scan establishes a baseline of existing public repositories
and creates no designs. Later scans select newly observed nonempty public repos.
Private repos, forks, archived repos, this agent, the live portfolio and the saved
basketball pilot are excluded. Empty new repositories wait until they have content.

After generation, canonical package verification and browser checks run. Successful
previews and their screenshots are uploaded as a GitHub Actions artifact. Only then
does a conditional write record the repository ID and artifact run ID in
`design-discovery.json` on this agent repository's dedicated
`portfolio-design-state` branch. A failed generation/upload never advances this
ledger. Concurrency and a SHA precondition prevent silent lost updates. This ledger
is discovery bookkeeping, not an approval queue; exactly-once external execution is
not claimed. A failed state acknowledgement can cause another draft on a later run.

No Issue/comment, PR, source-repository change or website deployment is created by
this workflow. Artifacts expire after 14 days; this does not approve or publish a
design. The live site still needs a separately reviewed, approved publication path.

## Qualification and local development

Use a fresh output directory for every package and every browser check:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent.design_workflow demo --output .portfolio-agent/garden-demo --work .portfolio-agent/design-work
.\.venv\Scripts\python.exe -m portfolio_agent.design_workflow verify .portfolio-agent/garden-demo
.\.venv\Scripts\python.exe -m portfolio_agent.design_workflow check .portfolio-agent/garden-demo --output .portfolio-agent/garden-checks
.\.venv\Scripts\python.exe -m portfolio_agent.design_workflow serve .portfolio-agent/garden-demo
```

`demo` is explicitly synthetic, with no model call or quality claim. `qualify`
instead calls the configured model on a synthetic garden project and saves the
real output for human comparison. The pinned hosted Ollama/Qwen helper can run on
an ephemeral GitHub runner with `qualify --hosted`; it downloads neither runner nor
model on the user's laptop. The named validation branch triggers this lane via
push before the workflow is installed on `main`. Manual dispatch also supports
qualification. There is no fallback from a failed real model to mock artwork.

Schema correctness, canonical hashes, contrast, source colors, keyboard/touch
operation, pause, reduced motion and mobile layout are automated checks. They do
not qualify artistic taste or promise the smaller CPU model can reproduce the
hand-refined pilot's craft. Inspect actual model screenshots before treating the
provider as visually qualified. Failure reports use bounded codes and schema
diagnostics. Only the synthetic qualification lane retains a bounded model response
for diagnosis; real repository failures never emit source prompts or raw responses.

The generated `project-design-preview-v1` package is deliberately a draft contract.
It cannot impersonate an approved legacy case study or silently pass the existing
publication planner. Source/content and design decisions remain separate from
publication authorization.
