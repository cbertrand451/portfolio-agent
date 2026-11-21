# Phase 5: repository analysis

Phase 5a adds a standalone local inspection command producing version-1 JSON.
It does not execute source, run tests, install packages, invoke Git, fetch URLs,
initialize task state or contact GitHub. Queued workers still use simulated stages.
Analysis does not approve, enqueue or advance a task.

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

## Next increments

| Increment | Deliverable | Status |
| --- | --- | --- |
| 5a | Local bounded inventory, typed evidence, Python/Node declarations, CLI/tests | Implemented |
| 5b | Bounded public GitHub source access pinned to an immutable commit, blob integrity and identity | Planned |
| 5c | Richer deterministic code/configuration evidence and analyzer coverage | Planned |
| 5d | Approved-task integration, versioned analysis artifacts, source/contract-bound checkpoint recovery | Planned |

Worker integration must bind source revision, analyzer contract and policy before
checkpoint reuse, preserve approval/scoped-target/owner fences and keep bulky
analysis out of task snapshots. Inference remains Phase 6. No workflow is activated.
