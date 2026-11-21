# Phase 5: repository analysis

Phase 5a adds a standalone local inspection command producing version-1 JSON.
It does not execute source, run tests, install packages, invoke Git, fetch URLs,
initialize task state or contact GitHub. Queued workers still use simulated stages.
Analysis does not approve, enqueue or advance a task.

Phase 5b now adds explicit public GitHub inspection with immutable source identity.
Both commands reuse the same bounded inventory and declaration extraction rules.

## Try it on Windows

From the `portfolio-agent` repository root:

```powershell
$report = .\.venv\Scripts\python.exe -m portfolio_agent analyze cbertrand451/portfolio-agent --source . | ConvertFrom-Json
$report.language_hints
$report.dependencies | Select-Object ecosystem, name, scope
$report.project_declarations
$report.entry_points
$report.files | Select-Object path, role, status
$report.skipped
$report.unknown_fields
```

Use `--source "C:\path\to\another-project"` for a different local folder. The
`owner/name` argument is an operator-supplied label, not verified GitHub identity
or proof that the folder's contents are public. Inspect folders you intend to review.
`--shared` and `--state` are incompatible with this command. Optional configuration
can supply `analysis` limits using `--config`.

For this repository expect Python language hints, the Pydantic runtime declaration,
development dependencies and the `portfolio-agent` console entry point. Counts
change during development. Exit 0 indicates a report; errors exit 2 with fixed
codes and no partial JSON. To test entirely offline:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_analysis.py -v
```

Actual symlink tests can skip when Windows denies creation. The reparse-point guard
is also tested without a link; Linux CI exercises real symlinks. File identity uses
`Path.lstat()` because [Windows directory-entry metadata reports zero identity fields](https://docs.python.org/3.11/library/os.html#os.DirEntry.stat).

## Report contract and accuracy

- `files`: relative paths, sizes, roles, filename-based language hints, inspection
  status and SHA-256 for successfully inspected UTF-8 text.
- `dependencies`: names from PEP 621 `pyproject.toml` runtime/optional dependencies,
  requirements text files and `package.json` dependency sections. Names describe
  declarations, not verified installation or runtime use. A conservative requirements
  name-prefix extractor is used, not a complete pip/PEP 508 parser. Includes, index
  URLs and unnamed URL dependencies are ignored; build requirements, Poetry, lockfiles
  and other ecosystems are not parsed yet.
- `project_declarations`: supported Python/Node manifest names, including monorepos.
- `entry_points`: Python console-script names/targets and Node script names.
  Node command strings are not copied or executed.
- Evidence carries a manifest path, content hash and field/line locator. Invalid
  manifests contribute no partial facts; parser errors list paths only. Duplicate
  JSON keys are rejected.

Documentation and tests are identified as files. README claims, passing tests,
architecture, maturity, deployment and performance are not inferred. Unsupported
fields stay explicitly unknown. Reports contain no raw source excerpts, dependency
values/URLs, notebook outputs, README prose, environment values or absolute roots.
This is an inventory foundation, not the complete deep analysis in the master spec.

## Bounds, exclusions and consistency

Optional `analysis` configuration defaults:

```json
{
  "analysis": {
    "max_entries": 10000,
    "max_files": 300,
    "max_depth": 20,
    "max_file_bytes": 131072,
    "max_total_bytes": 2097152,
    "max_dependencies": 200,
    "timeout_seconds": 10
  }
}
```

The scan counts entries before filtering and fails above `max_entries`. It reads
supported manifests first, documentation second, then remaining files, with stable
path ordering. File/depth/dependency limits appear in `skipped`; file statuses
distinguish oversized, byte-budget, binary and non-UTF-8 exclusions. Binary/non-UTF-8
reads still consume the byte budget. At most 100 entry points are reported. JSON
must fit 256 KiB or fail explicitly. The cooperative deadline checks between
operations; it cannot interrupt a blocked OS call. Use a stable local disk folder.

Exclusions cover VCS internals, virtual environments, dependencies, caches/build
output, datasets/models, agent state, credentials, `.env*`, local configuration,
private keys, symlinks, Windows reparse points and special files. Unknown types are
not read. This is a fixed policy, not a full `.gitignore` implementation or complete
secret scanner; custom-named sensitive files may still be inspected. Review before
sharing. Large/skipped files do not contribute to language counts. A bounded report
must never be interpreted as a complete repository inventory.

Containment and file identity/type/size/time checks reject observed source changes
before/after reads. This is not a hostile-filesystem sandbox. Local folders remain
trusted, and the inventory is not an atomic snapshot. Reports omit timestamps and
absolute roots. `input_sha256` binds contract, repository label, limits, reported
inventory, inspected text hashes and skip counts. Identical captured inputs produce
identical reports. This is not a Git commit hash; out-of-scope changes may not alter it.
No task schema changes, migrations, state writes or automatic uploads are introduced.

## Public GitHub source inspection (5b)

This explicit command makes read-only GitHub requests and outputs a separate
`github-repository-analysis-v1` report:

```powershell
$report = .\.venv\Scripts\python.exe -m portfolio_agent --config examples/analysis-github.json analyze-github cbertrand451/portfolio-agent --ref develop | ConvertFrom-Json
$report.source
$report.project_declarations
$report.dependencies | Select-Object ecosystem, name, scope
$report.files | Select-Object path, status
$report.skipped
```

Omit `--ref` to use the repository's default branch. Supply a branch, tag or full
40-character commit SHA; the report always records the resolved full SHA. Rerun
with that SHA to inspect the same revision. Ref text is encoded into the fixed
API endpoint, and invalid/control/dot-segment refs fail before source reads.

Authentication is optional for public resources. `PORTFOLIO_SOURCE_TOKEN` is the
preferred source-read credential, with `GITHUB_TOKEN` as a manual fallback. Keep
tokens out of configuration. If using a token, grant only the necessary metadata
and Contents-read access. API quotas still apply; anonymous quota can be exhausted
quickly. Rate limits and transient errors stop without automatic retry or partial
JSON. Narrow the selection or retry explicitly after resolving the limit.

The example limits selection to 40 files. Without it, existing `analysis` defaults
apply. The additional `source` defaults are 100 API requests and a 120-second
cooperative deadline. Requests include metadata before/after acquisition, commit
resolution, visited directory trees and eligible selected blobs. Hitting the request
or entry cap fails explicitly. Byte/file/depth limits produce the same skipped
statuses as local analysis. Metadata/tree traffic is not part of the blob byte budget;
the HTTP adapter separately caps every response at 4,000,000 bytes. The source
deadline covers acquisition and parsing, with an additional `analysis.timeout_seconds`
budget for in-memory analysis. Checks cannot interrupt blocked HTTP calls; existing
30-second socket timeouts remain in force, so this is not a hard total wall-time cap.

The source adapter:

1. Validates public repository identity, resolves the ref once, and records numeric
   repository ID, commit SHA and root tree SHA. An explicit full SHA must match.
2. Visits nonrecursive tree endpoints by SHA. Truncated trees, duplicate/invalid
   entries, mode/type mismatches and tree hash mismatches fail closed. Tree hashes
   use Git's canonical filename ordering, modes and raw child object IDs.
3. Applies exclusions before fetching child trees or blobs. Symlinks, submodules,
   unsafe paths and unsupported types are not followed. No archives are downloaded,
   files extracted, external URLs followed or Git/source code executed. LFS pointer
   blobs are ordinary Git data; their external objects are not fetched.
4. Downloads only selected blobs that fit per-file and cumulative byte limits.
   It validates encoding, declared sizes and SHA-1 Git blob hashes before analysis.
5. Rechecks public visibility, requested name and numeric ID before producing the
   report. A privacy change or repository replacement prevents output. Visibility
   checks do not revoke previously emitted reports or guarantee future visibility.

Tree/blob integrity is checked locally. Commit-to-tree binding is trusted to
GitHub's HTTPS API; no signed-commit verification or independent commit-object hash
verification is claimed. The report contains per-path Git blob IDs and an explicit
list of downloaded/verified blob paths. Unselected or oversized blobs are not
verified. Evidence keeps its UTF-8 content SHA-256 and manifest locator.

The report fingerprint binds repository ID, pinned commit/tree, selected blob IDs,
verified paths, source limits and the shared inventory fingerprint. A new commit
changes this fingerprint even when selected text stays unchanged. The local 5a
report contract/output remains intact. Both commands still reject `--shared` and
`--state`; there is no task mutation, result upload or workflow activation.

Offline validation:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_source.py tests/test_analysis.py tests/test_github.py -v
```

Fixtures exercise ref movement, real Git hash vectors, corrupt/truncated objects,
privacy/identity changes, exclusions, submodules, unsafe paths, repeated trees,
byte/request/entry/depth limits and read-only CLI behavior. A separate manual smoke
test read this project's public `develop`, pinned it to `50b667c`, and verified only
`pyproject.toml` in 13 requests. Tests themselves never contact GitHub.

Protocol references: [commit resolution](https://docs.github.com/en/rest/commits/commits#get-a-commit),
[Git trees](https://docs.github.com/en/rest/git/trees#get-a-tree), and
[Git blobs](https://docs.github.com/en/rest/git/blobs#get-a-blob).

## Next increments

| Increment | Deliverable | Status |
| --- | --- | --- |
| 5a | Local bounded inventory, typed evidence, Python/Node declarations, CLI/tests | Implemented |
| 5b | Bounded public GitHub source access pinned to an immutable commit, blob/tree integrity and identity | Implemented |
| 5c | Richer deterministic code/configuration evidence and analyzer coverage | Planned |
| 5d | Approved-task integration, versioned analysis artifacts, source/contract-bound checkpoint recovery | Planned |

Worker integration must bind source revision, analyzer contract and policy before
checkpoint reuse, preserve approval/scoped-target/owner fences and keep bulky
analysis out of task snapshots. Inference remains Phase 6. No workflow is activated.
