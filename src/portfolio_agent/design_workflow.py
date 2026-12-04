"""Read-only repository discovery -> model design -> checked, unpublished draft artifacts."""

import argparse
import base64
import hashlib
import json
import os
import sys
import time
from pathlib import Path

from pydantic import Field

from .autodesign_models import DesignContext, DesignExcerpt
from .config import AgentConfig, AnalysisLimits, GenerationConfig, RepositoryName, SourceLimits
from .database import LocalDatabase
from .design_generation import context_from_capture, generate_design, make_request, synthetic_design
from .design_render import design_server, read_design, write_design
from .evidence import Record, json_object
from .feedback import FeedbackMemory
from .github import GitHubClient, GitHubError
from .source import Blob, GitHubAnalyzer, analyze_capture, git_sha
from .visual_memory import VisualMemory

STATE_BRANCH = "portfolio-design-state"
STATE_PATH = "design-discovery.json"


class DesignAutomation(Record):
    account: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$")
    agent_repository: RepositoryName
    author: str = Field(min_length=1, max_length=80)
    exclude_repositories: tuple[RepositoryName, ...] = ()
    max_new_repositories: int = Field(default=1, ge=1, le=2)
    generation: GenerationConfig


class DiscoveryLedger(Record):
    contract: str = "design-discovery-ledger-v1"
    account: str
    completed: dict[str, str | None] = Field(default_factory=dict, max_length=10000)


def load_ledger(api, policy):
    try:
        raw = api._request(
            "GET", f"/repos/{policy.agent_repository}/contents/{STATE_PATH}?ref={STATE_BRANCH}"
        )
    except GitHubError as error:
        if str(error) == "github_not_found":
            return None, None
        raise
    data = base64.b64decode(raw["content"], validate=False)
    if len(data) > 512 * 1024:
        raise ValueError("design_ledger_too_large")
    ledger = DiscoveryLedger.model_validate(json.loads(data, object_pairs_hook=json_object))
    if (
        ledger.contract != "design-discovery-ledger-v1"
        or ledger.account != policy.account.casefold()
    ):
        raise ValueError("design_ledger_identity_mismatch")
    return ledger, raw["sha"]


def eligible_repositories(api, policy):
    excluded = {name.casefold() for name in (*policy.exclude_repositories, policy.agent_repository)}
    return sorted(
        (
            r
            for r in api.repositories(policy.account, "user")
            if r.full_name.split("/")[0].casefold() == policy.account.casefold()
            and not r.private
            and not r.fork
            and not r.archived
            and r.full_name.casefold() not in excluded
        ),
        key=lambda r: r.id,
    )


def discovery_plan(api, policy):
    ledger, revision = load_ledger(api, policy)
    repos = eligible_repositories(api, policy)
    if ledger is None:
        # A first scan establishes a baseline; it never floods all existing repositories.
        ledger = DiscoveryLedger(
            account=policy.account.casefold(), completed={str(r.id): None for r in repos}
        )
        return {
            "mode": "initialize",
            "revision": revision,
            "ledger": ledger.model_dump(mode="json"),
            "repositories": [],
        }
    pending = [r for r in repos if str(r.id) not in ledger.completed and r.size > 0]
    return {
        "mode": "discover",
        "revision": revision,
        "ledger": ledger.model_dump(mode="json"),
        "repositories": [r.model_dump(mode="json") for r in pending[: policy.max_new_repositories]],
    }


def acknowledge(api, policy, plan, drafts, run_id):
    """Called only after artifact upload. Conditional state writes target the agent repo alone."""
    if (
        os.environ.get("GITHUB_REPOSITORY", "").casefold() != policy.agent_repository.casefold()
        or os.environ.get("GITHUB_REF") != "refs/heads/main"
        or os.environ.get("GITHUB_EVENT_NAME") not in {"schedule", "workflow_dispatch"}
        or not str(run_id).isdigit()
    ):
        raise ValueError("design_state_write_scope_mismatch")
    current, revision = load_ledger(api, policy)
    if revision != plan["revision"]:
        raise ValueError("design_ledger_revision_changed")
    ledger = DiscoveryLedger.model_validate(plan["ledger"])
    if current is not None and current != ledger:
        raise ValueError("design_ledger_changed")
    completed = dict(ledger.completed)
    for item in drafts:
        # Only validated preview receipts from this planned repository can advance discovery.
        allowed = {str(r["id"]): r["full_name"].casefold() for r in plan["repositories"]}
        if (
            str(item["repository_id"]) not in allowed
            or item["repository"].casefold() != allowed[str(item["repository_id"])]
        ):
            raise ValueError("design_unplanned_acknowledgement")
        completed[str(item["repository_id"])] = str(run_id)
    if plan["mode"] != "initialize" and not drafts:
        return {"status": "unchanged"}
    if revision is None:
        base = api.publication_ref(policy.agent_repository, "main")["object"]["sha"]
        try:
            api.publication_create_ref(policy.agent_repository, STATE_BRANCH, base)
        except GitHubError as error:
            if str(error) != "github_validation_failed":
                raise
            # Another initialization cannot be silently overwritten.
            if load_ledger(api, policy)[0] is not None:
                raise ValueError("design_ledger_already_initialized") from None
    body = {
        "message": "Record generated design previews",
        "branch": STATE_BRANCH,
        "content": base64.b64encode(
            DiscoveryLedger(account=ledger.account, completed=completed)
            .model_dump_json(indent=2)
            .encode()
        ).decode(),
    }
    if revision is not None:
        body["sha"] = revision
    api._request("PUT", f"/repos/{policy.agent_repository}/contents/{STATE_PATH}", body)
    return {"status": "recorded", "count": len(drafts)}


def design_for_repository(api, policy, repository, output, work, provider=None):
    from .providers import configured_provider

    captured = GitHubAnalyzer(
        api, AnalysisLimits(max_files=48), SourceLimits(max_requests=180, timeout_seconds=180)
    ).capture(repository)
    report = analyze_capture(captured)
    extra = {}
    deadline = time.monotonic() + 60
    palette_paths = {
        "colors/theme.json",
        ".streamlit/config.toml",
        "styles/base.css",
        "src/styles.css",
    }
    extra_requests = 0
    for file in captured.files:
        name = file.path.casefold()
        relevant = (
            name in palette_paths or name.endswith((".css", ".scss")) or "theme" in Path(name).name
        )
        if not relevant or file.path in captured.downloaded:
            continue
        if file.size > 65536 or time.monotonic() > deadline or extra_requests >= 8:
            continue
        extra_requests += 1
        blob = Blob.model_validate(api.source_blob(repository, file.sha))
        data = base64.b64decode("".join(blob.content.split()), validate=True)
        if blob.sha != file.sha or len(data) != file.size or git_sha("blob", data) != file.sha:
            raise ValueError("design_palette_blob_integrity_failed")
        extra[file.path] = data
    context = context_from_capture(captured, report, extra)
    config = AgentConfig(state_path=work / "feedback.sqlite3")
    database = LocalDatabase(config.state_path)
    with database.transaction():
        pass
    memory = FeedbackMemory(config, database)
    preferences = memory.brief(repository, "case_study")
    reference = None
    library = Path("visual-library")
    if (library / "catalog.json").exists():
        reference = VisualMemory(library).brief(repository)["revision"]
    request = make_request(context, preferences, reference)
    draft = generate_design(
        request,
        provider or configured_provider(policy.generation),
        policy.generation,
        policy.author,
        work / "artwork",
    )
    receipt = write_design(draft, output)
    return {
        "repository_id": context.repository_id,
        "repository": repository,
        "commit_sha": context.commit_sha,
        "receipt_sha256": hashlib.sha256((output / "receipt.json").read_bytes()).hexdigest(),
        "provider": draft.provider.model_dump(mode="json"),
        "layout": draft.plan.layout,
        "subject": draft.plan.subject,
        "files": len(receipt["files"]),
    }


def fixture_request(work):
    text = (
        "# Garden notes\nA field notebook for observations of urban garden beds.\n"
        "Python collects dated observations and groups them by bed. The project is exploratory."
    )
    context = DesignContext(
        repository="demo/garden-notes",
        report_sha256=hashlib.sha256(text.encode()).hexdigest(),
        excerpts=(
            DesignExcerpt(
                path="README.md", sha256=hashlib.sha256(text.encode()).hexdigest(), text=text
            ),
        ),
        colors=(),
        facts=("Python groups dated observations by garden bed.",),
        local_source=True,
    )
    config = AgentConfig(state_path=work / "fixture-feedback.sqlite3")
    database = LocalDatabase(config.state_path)
    with database.transaction():
        pass
    memory = FeedbackMemory(config, database)
    return make_request(context, memory.brief(context.repository, "case_study"))


def require_hosted(mode):
    from .hosted import require_runner

    return require_runner("design_" + mode)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate unpublished, project-specific pixel designs"
    )
    parser.add_argument("--policy", type=Path, default=Path("examples/design-automation.json"))
    commands = parser.add_subparsers(dest="mode", required=True)
    for name in ("plan", "ack"):
        command = commands.add_parser(name)
        command.add_argument("--output", type=Path, required=True)
    ack = commands.choices["ack"]
    ack.add_argument("--drafts", type=Path, required=True)
    for name in ("generate", "qualify", "demo"):
        command = commands.add_parser(name)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--work", type=Path, required=True)
        if name == "generate":
            command.add_argument("--plan", type=Path, required=True)
        if name != "demo":
            command.add_argument("--hosted", action="store_true")
    for name in ("verify", "serve", "check"):
        command = commands.add_parser(name)
        command.add_argument("directory", type=Path)
        if name == "check":
            command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.mode == "verify":
            draft, payloads = read_design(args.directory)
            result = {
                "status": "verified",
                "layout": draft.plan.layout,
                "files": len(payloads),
                "publication_authorized": False,
            }
        elif args.mode == "serve":
            with design_server(args.directory) as server:
                print(json.dumps({"url": f"http://127.0.0.1:{server.server_port}/"}), flush=True)
                server.serve_forever()
            return 0
        elif args.mode == "check":
            from .design_review import validate_design

            result = validate_design(args.directory, args.output)
        elif args.mode == "demo":
            args.work.mkdir(parents=True, exist_ok=True)
            draft = synthetic_design(fixture_request(args.work))
            write_design(draft, args.output)
            result = {
                "status": "synthetic_fixture",
                "output": str(args.output),
                "publication_authorized": False,
            }
        else:
            policy = DesignAutomation.model_validate_json(args.policy.read_bytes())
            api = GitHubClient.from_environment()
            if args.mode == "plan":
                result = discovery_plan(api, policy)
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
            elif args.mode == "ack":
                result = acknowledge(
                    api,
                    policy,
                    json.loads(args.output.read_bytes()),
                    json.loads(args.drafts.read_bytes())["drafts"],
                    os.environ.get("GITHUB_RUN_ID", ""),
                )
            else:
                from contextlib import nullcontext

                from .hosted import HostedOllama
                from .providers import configured_provider

                args.work.mkdir(parents=True, exist_ok=True)
                if (
                    args.hosted
                    and os.environ.get("GITHUB_REPOSITORY", "").casefold()
                    != policy.agent_repository.casefold()
                ):
                    raise ValueError("design_runner_repository_mismatch")
                setup = HostedOllama(require_hosted(args.mode)) if args.hosted else nullcontext()
                drafts = []
                with setup:
                    provider = configured_provider(policy.generation)
                    if args.mode == "qualify":
                        request = fixture_request(args.work)
                        draft = generate_design(
                            request,
                            provider,
                            policy.generation,
                            policy.author,
                            args.work / "artwork",
                        )
                        write_design(draft, args.output / "garden-notes")
                        drafts.append(
                            {
                                "repository": "demo/garden-notes",
                                "provider": draft.provider.model_dump(mode="json"),
                                "layout": draft.plan.layout,
                                "qualification_requires_human_review": True,
                            }
                        )
                    else:
                        plan = json.loads(args.plan.read_bytes())
                        for repository in plan["repositories"]:
                            drafts.append(
                                design_for_repository(
                                    api,
                                    policy,
                                    repository["full_name"],
                                    args.output / str(repository["id"]),
                                    args.work,
                                    provider,
                                )
                            )
                args.output.mkdir(parents=True, exist_ok=True)
                result = {"status": "generated", "drafts": drafts, "publication_authorized": False}
                (args.output / "generation-report.json").write_text(
                    json.dumps(result, indent=2), encoding="utf-8"
                )
        print(json.dumps(result, indent=2))
        return 0
    except Exception as error:
        # CLI never emits backend bodies or source text. Artifacts remain unapproved.
        code = str(error)
        safe = code if len(code) < 100 and code.replace("_", "").isalnum() else type(error).__name__
        if args.mode in {"generate", "qualify"}:
            args.output.mkdir(parents=True, exist_ok=True)
            (args.output / "failure-report.json").write_text(
                json.dumps(
                    {
                        "status": "failed",
                        "error": safe,
                        "stage": args.mode,
                        "publication_authorized": False,
                        "design_approved": False,
                        "details": getattr(error, "details", {}),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            raw = getattr(error, "raw_response", None)
            if args.mode == "qualify" and isinstance(raw, bytes) and len(raw) <= 65536:
                # This lane uses synthetic public sample text. The response is data,
                # saved for diagnosis only; it is never imported or executed.
                (args.output / "unvalidated-model-response.txt").write_bytes(raw)
        print(
            json.dumps({"status": "failed", "error": safe, "publication_authorized": False}),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
