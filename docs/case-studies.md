# Phase 7a–7b: case-study preview packages

The builder turns a completed, content-approved generation task into an unpublished
HTML/CSS case-study package. It revalidates the saved draft and its digest-bound
approval receipt without calling a model or changing task state. The generation
target must include `case_study`; approving a card does not approve a case study.
The [Phase 7c design-review workflow](design-review.md) records a separate decision
for the exact preview package. Publication remains an unimplemented gate.

This increment supplies a neutral reader layout with reusable summary, declared
stack, static structure, evidence, open-question and limitation components. It is
the case-study foundation; the pixel-art portfolio scene remains Phase 8. Missing
purpose, architecture, tradeoffs, deployment and results stay visible questions.
The renderer adds no invented project narrative, relationships or measurements.

Phase 7b groups selected dependency and entry-point facts into separate blocks and
static findings into a walkthrough by cited file. Notebook, Python and service
projects expose only blocks supported by their selected facts. The walkthrough
does not claim verified architecture, runtime behavior or successful tests.

Optional author context adds purpose, intended users, maturity, architecture,
decisions, deployment or results statements to the open-question area. These
statements are always labeled **awaiting content review**, even when the underlying
source facts were approved. They do not replace the reviewed draft or its questions.

## Try it without AI or GitHub credentials

Run from the inner `portfolio-agent` repository folder, where `pyproject.toml` and
`.venv` exist. From its parent folder, first run `Set-Location .\portfolio-agent`.
If the virtual environment is missing, follow the README setup instructions.

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent case-study-demo --output .portfolio-agent/case-study-demo-v1
.\.venv\Scripts\python.exe -m portfolio_agent verify-case-study .portfolio-agent/case-study-demo-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-case-study .portfolio-agent/case-study-demo-v1
```

Open `http://127.0.0.1:8765/` in your browser. Stop the server with Ctrl+C. Use
`--port 8766` if needed. Choose a new output directory for every build; the builder
never replaces an existing directory, including a previous generated preview.

`--example node_service` and `--example injection_notebook` select other bundled
fixtures. These are explicitly labeled synthetic demos with no approval claims
or live repository links. They use deterministic mock content, no task database,
network, AI service or source-code execution. Global `--state` and `--shared` are
rejected by standalone demo, verification and preview commands.

## Build reviewed project content

Complete the [generation review workflow](generation-jobs.md), including
`approve-content` for the exact draft digest and the following `run` that completes
the task. Then use the same state/configuration and compatible analysis runtime:

```powershell
$generationState = ".portfolio-agent/analysis-job-demo/state.sqlite3"
$generationTaskId = "COMPLETED_GENERATION_TASK_ID"
.\.venv\Scripts\python.exe -m portfolio_agent --state $generationState build-case-study $generationTaskId --output .portfolio-agent/project-preview-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-case-study .portfolio-agent/project-preview-v1
```

For shared state use `--config CONFIG --shared` instead of `--state`. This reads
the configured state/artifact repository using the existing credentials; it does
not save state or fall back to local storage. Local builds read local artifacts.
Unapproved, rejected, incomplete, corrupt or incompatible drafts fail validation.
The builder preserves existing generation/analysis validation rules and snapshot
version 3; it does not migrate historical evidence to a different runtime.

Real pages link to the immutable analyzed GitHub commit and cited files/lines.
Static pages can be transferred and served without the state database, Python
runtime or model that created them. Their relative CSS link supports static
hosting, including a future GitHub Pages deployment. No deployment runs here.

## Supply author context (Phase 7b)

Start with a built package so the template is bound to that exact content:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent case-study-context-template .portfolio-agent/case-study-demo-v1 | Set-Content -Encoding utf8 .portfolio-agent/author-context.json
```

Edit `author-context.json`. Keep its repository and hash fields unchanged. Fill
the empty `text` with your answer; an empty answer deliberately fails validation.
Add notes using these supported fields:

| Field | Reader block |
| --- | --- |
| `purpose` | Problem and purpose |
| `category` | Project category |
| `intended_users` | Intended users |
| `maturity` | Current maturity |
| `architecture` | Architecture walkthrough |
| `engineering_decisions` | Decisions and tradeoffs |
| `deployment_status` | Deployment |
| `performance_metrics` | Results and evaluation |

Each note has a `field`, plain `text` (1–2,000 characters) and optional
`supporting_fact_ids` (up to ten unique IDs selected from `page.json`'s draft).
There can be one note per field, up to eight notes. Referencing a fact records
supporting context; it does not verify an interpretation or approve a result.
HTML/Markdown is displayed as escaped text; URLs in notes are not active links.

For the synthetic Python example, build another preview using the edited file:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent case-study-demo --context .portfolio-agent/author-context.json --output .portfolio-agent/case-study-context-v1
.\.venv\Scripts\python.exe -m portfolio_agent preview-case-study .portfolio-agent/case-study-context-v1
```

For real project content, create the template from that project's built package,
then pass `--context PATH` to `build-case-study` with the same generation task.
The repository, report, draft request and canonical draft-content hashes must
match. A different draft or an unknown supporting fact fails before output is
created. The input is bounded to 64 KiB and rejects duplicate JSON keys, control
characters and unknown fields. This command does not call AI or change state.

The output records a separate context digest and `author_context_review` of
`awaiting_review`. The original approved-draft digest still refers only to the
generation artifact. There is no author-context approval command yet; creating
or editing this file supplies a preview, never an approval receipt. All original
clarification questions remain visible until a future reviewed revision workflow
can resolve them explicitly.

## Editable layout and package contract

Every build writes these files, bounded to 1 MiB total:

| File | Purpose |
| --- | --- |
| `index.html` | Semantic, responsive page with native evidence disclosures |
| `assets/styles.css` | Self-contained editable reader styles |
| `page.json` | Typed content, provenance and original approved-draft digest |
| `layout.json` | Versioned component order and density settings |
| `README.txt` | Package usage and review boundary |
| `manifest.json` | Versioned preview status, provenance, sizes and SHA-256 hashes |

New builds use `case-study-page-v2`, `case-study-preview-v2` and renderer
`case-study-html-v2`. Existing Phase 7a version-1 packages remain readable and
previewable. Layout contract v1, six-file packaging and task snapshot version 3
are unchanged. Author context is embedded in `page.json`, with its review state
and digest recorded in the version-2 manifest; it is absent by default.

Copy `layout.json` outside the generated directory, change it, and pass
`--layout PATH` to `case-study-demo` or `build-case-study` when creating a new
package. For example:

```json
{
  "contract": "case-study-layout-v1",
  "order": ["summary", "technical_stack", "overview", "structure", "evidence", "questions", "limitations"],
  "density": "compact"
}
```

Every component key must appear exactly once; density is `comfortable` or
`compact`. Empty factual components are omitted from the rendered page and its
navigation. Questions, evidence and limitations remain available. Reordering a
layout grants no content, design or publication approval.

HTML and CSS are editable source. Manual edits invalidate the generated manifest;
`verify-case-study` and the bundled preview server deliberately reject them.
Keep manual experiments in a separate copy and serve that copy with your own
static server, or change renderer source and generate a fresh package. Automatic
merging of manual edits and review branches remain Phase 10 work.

The manifest checks file consistency, **not authenticity or current approval**.
Editing files and recomputing their hashes cannot supply a real review receipt.
Any future publication workflow must independently validate authoritative state
and its own design/publication decisions. The builder creates the manifest last;
a failed write leaves an incomplete directory that cannot pass verification.

## Preview isolation and GitHub testing

The server validates a package once, then serves only its six allowlisted files
from an immutable memory snapshot on `127.0.0.1`. It has no directory listing or
live filesystem traversal, requires a loopback Host header and sends restrictive
CSP, frame, referrer, caching and content-type headers. The page uses no scripts,
external assets, fonts or services. Source text is HTML-escaped.

The Tests workflow runs the suite on Python 3.11, 3.12 and 3.13. Its 3.11 job also
builds and verifies all three synthetic examples, then uploads a
`case-study-previews-RUN_ID-ATTEMPT` artifact retained for seven days. Download it
from the Actions run, extract it and use `preview-case-study` on an example
directory. These downloadable artifacts are unpublished fixtures, not a live
website or approved project output. No AI installation is needed for that check.

Phase 7a tests cover local/shared approved-source builds, completed review and
target enforcement, escaped content, component contracts, output preservation,
integrity failures, CLI isolation and the loopback server. Browser inspection
checked the synthetic Python page at 390px and 1280px widths, native fact
disclosure and section navigation, with no horizontal overflow at either width.

Phase 7b adds tests for project-specific factual blocks, author-context identity,
bounded inputs, escaping, unknown preservation, separate review state, local/shared
state isolation and legacy package compatibility. Browser inspection also checked
the richer Python blocks and author-context panel at mobile/desktop widths.

Phase 7c adds [durable design review and frontend validation](design-review.md).
Diagram/media approval, author-context content approval, publication, gallery
cards and manual-edit reconciliation remain separate work.
