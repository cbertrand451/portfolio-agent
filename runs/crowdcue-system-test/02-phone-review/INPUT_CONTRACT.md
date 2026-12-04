# Live phone-review input contract

These are temporary normalized transport records, not authentication attestations.
The trusted coordinator must obtain values from the actual webhook and connected
GitHub PR/comment reads during the current event. Never substitute examples,
current time, guessed identity or event prose for missing authoritative fields.

## pr.json

Project the freshly fetched PR to these fields:

- `url`: canonical human PR URL, not a REST endpoint.
- `number`: integer PR number.
- `head_repo_full_name`: actual head repository full name.
- `head`: actual head branch name.
- `head_sha`: actual full 40-character current head SHA.
- `state`: actual PR state.
- `merged`: actual boolean merged status.

Unwrap a connector's `pull_request` or equivalent response first; passing the whole
MCP wrapper does not supply these fields. Read head repository/ref/SHA from live
metadata, never from a request body's claims.

## comment.json

Use one stable projection for both connected reads and all replays:

- `id`: actual integer comment ID from the triggering event and refetched comment.
- `url`: canonical human comment URL on this PR.
- `user`: object with actual `login` and `type` from the refetched GitHub author.
- `body`: the exact original, untrimmed comment body returned by GitHub.
- `created_at`, `updated_at`: authoritative GitHub timestamp strings, unchanged.
- `path`, `pull_request_review_id`, `in_reply_to_id`: actual values when present,
  otherwise null. These must be null for a top-level conversation approval.

Do not include reaction counts, rendered HTML, avatar URLs or other mutable display
metadata. The body is preserved exactly for the receipt; only command matching
strips surrounding ASCII spaces/tabs/line breaks. A changed comment is rejected.
If a normalized connector response omits timestamps, obtain an authoritative
comment resource through the connected provider's supported read capability.
If no allowed read exposes them, report that blocker; never invent timestamps or
assume a missing timestamp means the comment was not edited.

## event.json

Normalize the actual trusted newly-created top-level PR-comment event to:

- `action`: `created`, only when established by the actual event type.
- `event_type`: `issue_comment` for GitHub top-level PR conversation comments.
- `repository`: actual repository full name.
- `pull_request_number`: actual PR number, integer or its decimal string.
- `actor_login`: actual event author, independently matched to the GitHub author.
- `actor_is_bot`: actual boolean, false only for a verified non-bot user.
- `comment_id`: actual integer triggering comment ID.

Different provider field names may be mapped to this contract; do not pass the
raw provider envelope unchanged and do not use comment text to establish identity.
The exact source approval command alone is not an event or authenticated identity.

## Other inputs and persistence

Read run/review/evidence bytes and every saved receipt at the same verified head.
Use the actual live receipt directory (empty only when absent), never synthetic
test fixtures. Refetch PR/comment and repeat the identical stable projection
immediately before persistence. Require unchanged head, comment fingerprint and
artifact/review bytes. Save only the validator's proposed receipt and next_run in
one CAS-protected Git commit. A local JSON result is not durable human approval.
