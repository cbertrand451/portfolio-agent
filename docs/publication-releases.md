# Phase 10c: final authorization and publication evidence

Final publication has a separate durable authorization, tied to an exact opened
PR, head/base/tree identity, destination repository, authenticated operator,
GitHub Pages URL and required CI producers. Content/design approval and a draft
PR do not grant this authority.

This phase provides authorization, revocation, human-merge observation and served
static-output verification. Actual merging stays in GitHub's protected human
review flow. The REST merge endpoint can guard the PR head SHA but cannot atomically
require this agent's frozen base SHA as well; see the
[GitHub merge API](https://docs.github.com/en/rest/pulls/pulls#merge-a-pull-request).
The agent adds no merge/ref-update/deployment API call and does not change branch
protection or install a server-side authorization check. Complete authorization
before marking a draft ready and merging it through the repository's review rules.

## Preview the authorization

After [Phase 10b](publication-prs.md) has recorded an opened draft PR, choose the
website's required check-run names and its actual Pages URL:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 authorize-publication REQUEST_SHA256 --commit-sha EXACT_PR_HEAD_SHA --site-url https://cbertrand451.github.io/ --require-check "site-ci"
```

The default performs reads only and returns `publication_authorized: false` plus
an `authorization_sha256` for the proposed decision. Add `--require-check NAME`
for each required check (maximum ten). Names must be exact and unambiguous. The
agent does not guess which check is required or treat an absent/skipped/neutral
check as a pass.

Checks must be completed/successful on the exact head commit. The authorization
freezes their GitHub App IDs, so a different integration cannot silently take over
an approved check name. Original run IDs are retained as evidence; later successful
reruns from the same named producers are accepted during verification.

Both current base and review heads, content/design approvals, planned destination
preconditions, PR metadata, repository/operator numeric IDs and Pages metadata are
rechecked. Supported URLs are canonical HTTPS `OWNER.github.io` URLs for the exact
website repository: `/` for `OWNER/OWNER.github.io` and `/REPOSITORY/` for project
sites. Custom domains and Pages publishing from a transformed artifact contract
are separate future integrations.

## Record explicit authorization

After reviewing the exact candidate, repeat the same command with its digest:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 authorize-publication REQUEST_SHA256 --commit-sha EXACT_PR_HEAD_SHA --site-url https://cbertrand451.github.io/ --require-check "site-ci" --authorization-sha256 AUTHORIZATION_SHA256 --apply
```

This writes the authorization receipt to the selected local/shared database. It
does not write to GitHub. A changed CI producer, head, base, policy or URL requires
a new matching preview. Repeating the same recorded decision is idempotent.

The publishing token needs the existing Contents/PR permissions plus Checks read,
Pages read and Deployments read for these checks. Keep it in
`PORTFOLIO_PUBLISH_TOKEN`; it is never sent to the public website. No Pages or
administration write permission is used by finalization.

An unused authorization can be revoked, including when its CI now fails:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 revoke-publication AUTHORIZATION_SHA256
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 revoke-publication AUTHORIZATION_SHA256 --apply
```

The first command previews; the second records revocation after verifying operator
and destination identity and that the PR is not already merged. Revocation cannot
undo a merge or unpublish a website, and it cannot be silently regranted by replaying
the old authorization command. External manual actions racing with revocation are
outside the database transaction; subsequent verification refuses a revoked receipt.

## Observe the manual merge

After the authorized operator completes the protected GitHub review/merge flow:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 verify-publication-merge AUTHORIZATION_SHA256
```

An unmerged PR returns `awaiting_manual_merge`. To record a merge, GitHub must
report the exact PR/head as merged, with merger/time evidence after authorization.
The result commit must have the exact approved tree, with either the frozen base
as its single parent (linear/squash) or `[base, reviewed head]` as its merge parents.
The website base branch must still point to that result. A moved base or altered
merge tree is not accepted; prepare a fresh reviewed change instead. Deleting the
review branch after merge is supported because its commit identity remains in the PR.

No local destination recheck is performed against obsolete pre-merge file hashes
at this stage; the immutable packages, plan, approvals and exact remote merge tree
are the evidence. Updating a local checkout after merge therefore does not invalidate
an otherwise exact merge observation.

## Verify deployment and served files

Use the GitHub deployment ID for the `github-pages` environment at the merged SHA:

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 verify-publication AUTHORIZATION_SHA256 --deployment-id GITHUB_DEPLOYMENT_ID
```

This command observes the merge if necessary, verifies the deployment's commit and
environment, and requires its newest status to be successful with the authorized
environment URL. It then fetches every file in the selected approved packages,
including unchanged assets and the generated ownership index. Every served byte
must match; HTML/CSS/image content types and relative navigation targets/fragments
are checked. External GitHub source links are not browsed by this check.

HTTP verification is credential-free, HTTPS-only, redirect-disabled and limited to
the authorized Pages host/path. It is bounded to 201 files, 20 MiB total, 1 MiB per
file and a 120-second deadline with at most 15 seconds per socket operation.
Deployment status, Pages URL and base ref are rechecked after fetching. Failed,
pending or stale output leaves the approved artifacts and merge receipt intact;
the result reports `currently_verified: false` and can be checked again explicitly.

This evidence is specifically `github_pages_static_output_v1`: reachable exact
static bytes and their local navigation targets. It is not a live screenshot,
visual judgment, full-homepage test or continuous availability monitor. The exact
packages already carry separate browser/design review. The site's build must copy
the generated namespace without rewriting its approved files. Custom-domain,
transformed-build and live-browser qualification remain separate work.

## Durable metadata and registry

```powershell
.\.venv\Scripts\python.exe -m portfolio_agent --state .portfolio-agent/state.sqlite3 publication-release-status AUTHORIZATION_SHA256
```

Status is a historical receipt, with source project/target identities, authorization,
merger/commit, deployment/status IDs, file hashes and observation time. It needs no
publishing token. A fresh verification also reports its current observation, which
may fail after an earlier successful record; status alone does not poll the site.

The separate `portfolio-publication-release-v1` ledger follows
`authorized → merged → verified` or `authorized → revoked`. The earlier staging
request remains unchanged and continues to grant no publication authority itself.
For a known, present registry project already in `draft`, successful verification
atomically changes it to `published` and appends a project audit event. Existing
`published` projects receive update evidence; deferred/excluded projects are not
restored and unknown registry records are not invented. Per-target evidence is
retained even when the optional legacy registry is absent.

The first authorization adds version-1 `release_schema`, `publication_releases`
and `release_audit` tables, with a local SQLite backup or retained shared history.
Validation binds receipts to their authoritative PR requests and exact event history.
Use current code with databases containing this new family.

All automated tests use disposable local/shared state and fake GitHub/HTTPS data.
No live merge, deployment, authorization of the user's real designs, or website
update is performed by those tests. Live end-to-end qualification remains pending.
