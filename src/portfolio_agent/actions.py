"""Narrow entry point for the reviewed, opt-in Actions templates."""

import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .cli import main
from .config import AgentConfig


def plan(mode: str):
    try:
        config = AgentConfig.model_validate_json(os.environ["PORTFOLIO_CONFIG_JSON"])
        branch = os.environ["PORTFOLIO_TRUSTED_BRANCH"]
        repository = os.environ["GITHUB_REPOSITORY"].casefold()
        agent = os.environ["PORTFOLIO_AGENT_REPOSITORY"].casefold()
        event_name = os.environ["GITHUB_EVENT_NAME"]
        if (
            config.shared_state is None
            or config.dispatch is None
            or config.dispatch.repository.casefold() != agent
            or config.dispatch.ref != branch
            or os.environ["GITHUB_REF"] != f"refs/heads/{branch}"
        ):
            raise ValueError("invalid trusted context")
        with Path(os.environ["GITHUB_EVENT_PATH"]).open("rb") as stream:
            raw = stream.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("event too large")
        event = json.loads(raw)
        if not isinstance(event, dict):
            raise ValueError("invalid event")
        if mode == "worker":
            generation = event.get("inputs", {}).get("generation", "")
            if (
                repository != agent
                or event_name != "workflow_dispatch"
                or not isinstance(generation, str)
                or not generation.isascii()
                or not generation.isdecimal()
                or not 0 < int(generation) < 2**63
            ):
                raise ValueError("invalid worker event")
            command = ["run", "--max-steps", "100"]
        elif mode == "reconcile":
            if repository != agent or event_name not in {"schedule", "workflow_dispatch"}:
                raise ValueError("invalid reconcile event")
            command = ["reconcile", "--apply"]
        elif mode == "comment":
            issue = event.get("issue", {})
            if (
                config.discovery is None
                or repository != config.discovery.issue_repository.casefold()
                or event_name != "issue_comment"
                or event.get("action") != "created"
                or issue.get("pull_request") is not None
            ):
                raise ValueError("invalid comment event")
            issue_id, comment_id = issue.get("number"), event.get("comment", {}).get("id")
            if any(
                type(value) is not int or not 0 < value < 2**63 for value in (issue_id, comment_id)
            ):
                raise ValueError("invalid comment identifiers")
            command = [
                "ingest-comment",
                "--issue",
                str(issue_id),
                "--comment-id",
                str(comment_id),
                "--apply",
            ]
        else:
            raise ValueError("invalid mode")
    except (ValueError, KeyError, OSError, TypeError, AttributeError):
        raise SystemExit("error: invalid Actions context or configuration") from None
    return config, command


def run(mode: str) -> int:
    config, command = plan(mode)
    with TemporaryDirectory(prefix="portfolio-actions-") as directory:
        path = Path(directory) / "config.json"
        path.write_text(config.model_dump_json())
        options = ["--config", str(path), "--shared"]
        if mode == "worker":
            try:
                return main([*options, *command])
            finally:
                # A periodic sweep still recovers if this continuation fails.
                main([*options, "reconcile", "--apply"])
        result = main([*options, *command])
        if mode == "comment":
            main([*options, "reconcile", "--apply"])
        return result


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1] if len(sys.argv) == 2 else ""))
