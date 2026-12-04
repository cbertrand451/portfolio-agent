"""Synthetic comments exercise real saved evidence; these are NOT human approvals."""

import copy
import hashlib
import json
from pathlib import Path

import pytest

from portfolio_agent.phone_review import PR_URL, ReviewError, evaluate

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "runs/crowdcue-system-test/01-source/repository-evidence.json"


@pytest.fixture
def packet():
    artifact = EVIDENCE.read_bytes()
    digest = hashlib.sha256(artifact).hexdigest()
    run = json.loads((ROOT / "runs/crowdcue-system-test/run.json").read_text())
    run.update(state="awaiting_real_phone_source_content_approval", source_content_approved=False)
    run.pop("source_content_receipt", None)
    return dict(
        pr=dict(
            url=PR_URL,
            number=3,
            head_repo_full_name="cbertrand451/portfolio-agent",
            head="codex/crowdcue-system-test",
            head_sha="a" * 40,
            state="open",
            merged=False,
        ),
        comment=dict(
            id=123,
            url=f"{PR_URL}#issuecomment-123",
            user=dict(login="cbertrand451"),
            body=f"/portfolio approve source-content {digest}",
            created_at="2026-12-04T18:00:00Z",
            updated_at="2026-12-04T18:00:00Z",
        ),
        event=dict(
            action="created",
            event_type="issue_comment",
            repository=run["control_repository"],
            pull_request_number="3",
            actor_login="cbertrand451",
            actor_is_bot=False,
            comment_id=123,
        ),
        run=run,
        evidence_bytes=artifact,
        review=dict(
            contract="phone-source-review-v1",
            state="awaiting_source_content",
            control_repository=run["control_repository"],
            control_pr=PR_URL,
            control_branch=run["control_branch"],
            source_commit=run["source_commit"],
            evidence_sha256=digest,
            evidence_path=str(EVIDENCE.relative_to(ROOT)),
        ),
        receipts={},
    )


def test_real_artifact_pending_transaction_and_exact_replay(packet):
    before = copy.deepcopy(packet)
    result = evaluate(**packet)
    assert packet == before
    assert result["status"] == "pending_commit"
    assert result["receipt"]["predecessor_head"] == "a" * 40
    assert result["receipt"]["raw_comment"] == packet["comment"]
    assert result["next_run"]["source_content_approved"] is True
    assert result["next_run"]["publication_authorized"] is False
    packet["receipts"]["123"] = result["receipt"]
    packet["run"] = result["next_run"]
    packet["pr"]["head_sha"] = "b" * 40
    replay = evaluate(**packet)
    assert replay == dict(
        status="replay",
        receipt=result["receipt"],
        next_run=None,
        receipt_path=result["receipt_path"],
    )


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("event", "action", "edited"),
        ("event", "event_type", "pull_request_review_comment"),
        ("event", "repository", "other/repo"),
        ("event", "pull_request_number", "4"),
        ("event", "actor_login", "other"),
        ("event", "actor_is_bot", True),
        ("comment", "user", {"login": "other"}),
        ("comment", "path", "code.py"),
        ("comment", "updated_at", "2026-12-04T18:00:01Z"),
        ("comment", "created_at", None),
        ("comment", "id", 124),
        ("pr", "head", "main"),
        ("pr", "head_repo_full_name", "other/repo"),
        ("pr", "state", "closed"),
        ("pr", "merged", True),
        ("review", "source_commit", "b" * 40),
        ("review", "evidence_sha256", "0" * 64),
        ("review", "state", "approved"),
        ("run", "source_evidence_sha256", "0" * 64),
        ("run", "source_content_approved", True),
        ("run", "state", "unexpected"),
    ],
)
def test_fail_closed_context(packet, section, key, value):
    packet[section][key] = value
    with pytest.raises(ReviewError):
        evaluate(**packet)


@pytest.mark.parametrize(
    "wrapper", ["```\n{}\n```", "Please {}", "{} thanks", "{}\n/portfolio status", "\u00a0{}"]
)
def test_exact_command_only(packet, wrapper):
    packet["comment"]["body"] = wrapper.format(packet["comment"]["body"])
    with pytest.raises(ReviewError):
        evaluate(**packet)


@pytest.mark.parametrize("padding", ["\n", " \t\r\n"])
def test_phone_copy_whitespace_is_allowed_without_normalizing_receipt(packet, padding):
    packet["comment"]["body"] = padding + packet["comment"]["body"] + padding
    result = evaluate(**packet)
    assert result["status"] == "pending_commit"
    assert result["receipt"]["raw_comment"]["body"] == packet["comment"]["body"]


def test_oversized_phone_comment_fails(packet):
    packet["comment"]["body"] += " " * 4096
    with pytest.raises(ReviewError):
        evaluate(**packet)


def test_changed_replay_fails(packet):
    packet["receipts"]["123"] = evaluate(**packet)["receipt"]
    packet["comment"]["extra"] = "changed raw object"
    with pytest.raises(ReviewError, match="changed comment"):
        evaluate(**packet)


def test_artifact_bytes_change_fails(packet):
    packet["evidence_bytes"] += b"\n"
    with pytest.raises(ReviewError, match="artifact bytes"):
        evaluate(**packet)


def test_changed_review_replay_fails(packet):
    packet["receipts"]["123"] = evaluate(**packet)["receipt"]
    packet["review"]["extra"] = "changed"
    with pytest.raises(ReviewError, match="changed review"):
        evaluate(**packet)


def test_changed_digest_receipt_fails(packet):
    packet["receipts"]["123"] = evaluate(**packet)["receipt"]
    packet["receipts"]["123"]["evidence_sha256"] = "0" * 64
    with pytest.raises(ReviewError, match="changed artifact"):
        evaluate(**packet)
