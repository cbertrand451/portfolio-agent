"""Pure source-review validation, never authentication or GitHub persistence.

The trusted coordinator MUST refetch PR/comment with the connected GitHub tools
before calling this adapter, then refetch/revalidate immediately before atomic
receipt + run compare-and-swap. JSON input, including actor fields, is not proof
of authentication. This module never dispatches, publishes, or creates legacy
canonical approvals.
"""

import argparse
import copy
import hashlib
import json
import re
from pathlib import Path

REPOSITORY = "cbertrand451/portfolio-agent"
BRANCH = "codex/crowdcue-system-test"
AUTHOR = "cbertrand451"
PR_URL = f"https://github.com/{REPOSITORY}/pull/3"
COMMAND = re.compile(r"/portfolio approve source-content ([0-9a-f]{64})")


class ReviewError(ValueError):
    """Input failed closed; nothing may be persisted or dispatched."""


def fingerprint(value):
    """Hash all supplied raw comment fields, including body and timestamps."""
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def require(condition, message):
    if not condition:
        raise ReviewError(message)


def evaluate(*, pr, comment, event, run, evidence_bytes, review, receipts):
    """Return a pending transaction or exact existing receipt after trusted refetch.

    receipts maps string comment IDs to immutable saved receipts. The caller must
    persist both outputs in ONE Git commit with expected predecessor_head; this
    function's success alone is not a saved human approval.
    """
    require(event.get("action") == "created", "event is not a created comment")
    require(event.get("event_type") == "issue_comment", "not a conversation comment")
    require(event.get("repository") == REPOSITORY, "wrong event repository")
    require(str(event.get("pull_request_number")) == "3", "wrong event PR")
    require(event.get("actor_login") == AUTHOR, "wrong event actor")
    require(event.get("actor_is_bot") is False, "bot or unknown event actor")
    require(pr.get("url") == PR_URL and pr.get("number") == 3, "wrong PR")
    require(pr.get("head_repo_full_name") == REPOSITORY, "wrong head repository")
    require(pr.get("head") == BRANCH, "wrong branch")
    require(pr.get("state") == "open" and pr.get("merged") is False, "PR is not open")
    head = pr.get("head_sha")
    require(isinstance(head, str) and re.fullmatch(r"[0-9a-f]{40}", head), "invalid head")
    cid = comment.get("id")
    require(type(cid) is int and cid > 0 and cid == event.get("comment_id"), "wrong comment")
    require(comment.get("url") == f"{PR_URL}#issuecomment-{cid}", "wrong comment URL")
    require(comment.get("user", {}).get("login") == AUTHOR, "wrong comment author")
    require(comment.get("user", {}).get("type", "User") != "Bot", "bot comment")
    require(comment.get("path") is None, "inline comment")
    require(comment.get("pull_request_review_id") is None, "review comment")
    require(comment.get("in_reply_to_id") is None, "thread reply")
    created = comment.get("created_at")
    require(isinstance(created, str) and bool(created), "missing timestamp")
    require(created == comment.get("updated_at"), "edited comment")
    body = comment.get("body")
    match = (
        COMMAND.fullmatch(body.strip(" \t\r\n"))
        if isinstance(body, str) and len(body) <= 4096
        else None
    )
    require(match is not None, "command must be exact standalone source-content approval")
    digest = hashlib.sha256(evidence_bytes).hexdigest()
    require(match[1] == digest, "command does not match artifact bytes")
    require(run.get("source_evidence_sha256") == digest, "stale run evidence digest")
    require(review.get("evidence_sha256") == digest, "stale review evidence digest")
    require(review.get("contract") == "phone-source-review-v1", "wrong review contract")
    for value in (run, review):
        require(value.get("control_repository") == REPOSITORY, "wrong control repository")
        require(value.get("control_branch") == BRANCH, "wrong control branch")
        require(value.get("control_pr") == PR_URL, "wrong control PR")
    evidence = json.loads(evidence_bytes)
    source = run.get("source_commit")
    require(isinstance(source, str) and re.fullmatch(r"[0-9a-f]{40}", source), "invalid source")
    require(run.get("source_repository") == "cbertrand451/CrowdCue", "wrong source repository")
    require(
        review.get("evidence_path")
        == "runs/crowdcue-system-test/01-source/repository-evidence.json",
        "wrong evidence path",
    )
    require(source == review.get("source_commit"), "stale review source")
    require(source == evidence.get("source", {}).get("commit"), "stale evidence source")
    require(run.get("authorized_approver") == AUTHOR, "wrong approver policy")
    raw_hash = fingerprint(comment)
    existing = receipts.get(str(cid))
    if existing is not None:
        require(existing.get("comment_sha256") == raw_hash, "changed comment ID reuse")
        require(existing.get("evidence_sha256") == digest, "changed artifact replay")
        require(existing.get("source_commit") == source, "changed source replay")
        require(existing.get("review_sha256") == fingerprint(review), "changed review replay")
        require(existing.get("comment_id") == cid, "corrupt receipt")
        require(existing.get("verified_author") == AUTHOR, "corrupt receipt author")
        require(existing.get("contract") == "phone-source-receipt-v1", "corrupt receipt contract")
        return {
            "status": "replay",
            "receipt": copy.deepcopy(existing),
            "next_run": None,
            "receipt_path": existing["receipt_path"],
        }
    require(review.get("state") == "awaiting_source_content", "review is not awaiting approval")
    require(
        run.get("state") == "awaiting_real_phone_source_content_approval",
        "run is not awaiting approval",
    )
    require(run.get("source_content_approved") is False, "source already approved")
    require(not run.get("source_content_receipt"), "existing source receipt")
    receipt = {
        "contract": "phone-source-receipt-v1",
        "scope": "source-content-only",
        "receipt_path": (
            f"runs/crowdcue-system-test/02-phone-review/receipts/source-content-{cid}.json"
        ),
        "comment_id": cid,
        "comment_url": comment["url"],
        "comment_sha256": raw_hash,
        "raw_comment": copy.deepcopy(comment),
        "created_at": created,
        "updated_at": comment["updated_at"],
        "verified_author": AUTHOR,
        "source_commit": source,
        "evidence_sha256": digest,
        "evidence_path": review["evidence_path"],
        "review_sha256": fingerprint(review),
        "predecessor_head": head,
        "control_repository": REPOSITORY,
        "control_pr": PR_URL,
        "control_branch": BRANCH,
    }
    next_run = copy.deepcopy(run)
    next_run.update(
        state="source_content_approved_waiting_live_intake_observation",
        source_content_approved=True,
        source_content_receipt=receipt["receipt_path"],
        next="Observe committed live intake receipt; creative direction requires separate review.",
    )
    return {
        "status": "pending_commit",
        "receipt": receipt,
        "next_run": next_run,
        "receipt_path": receipt["receipt_path"],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pr", "comment", "event", "run", "evidence", "review", "receipts"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    args = parser.parse_args(argv)
    values = {
        name: json.loads(getattr(args, name).read_text())
        for name in ("pr", "comment", "event", "run", "review", "receipts")
    }
    try:
        result = evaluate(**values, evidence_bytes=args.evidence.read_bytes())
    except (ReviewError, ValueError, KeyError) as exc:
        parser.exit(2, f"Phone review rejected: {exc}\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
