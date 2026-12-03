"""Local simulation commands. JSON goes to stdout; event logs go to stderr."""

import argparse
import json
import sqlite3
from pathlib import Path

from pydantic import ValidationError

from .analysis import AnalysisError, LocalAnalyzer
from .art_generation import generate_artwork
from .artifacts import ArtifactError, GitHubArtifactStore, LocalArtifactStore
from .artwork import ArtworkLibrary
from .benchmarks import CASES, BenchmarkOptions, benchmark
from .card_frontend import validate_card
from .card_reviews import CardReviews
from .cards import build_card, build_card_demo, load_card_layout, read_card, serve_card
from .change_impact import ChangeImpact
from .checkpoints import Checkpoints
from .commands import CommandError
from .config import AgentConfig
from .content_quality import content_quality
from .database import LocalDatabase, SharedDatabase
from .demo import initialize_demo
from .design_reviews import DesignReviews
from .discovery import Discovery, Registry
from .dispatch import Dispatcher
from .execution import BoundedRunner, ExecutionError
from .feedback import FeedbackError, FeedbackMemory, Preference, StyleBrief
from .frontend import validate_frontend
from .generation import GenerationError, preview_file, preview_task
from .generation_jobs import GenerationJobs
from .github import GitHubClient, GitHubError
from .ingress import CommentIngress, CommentRef
from .jobs import AnalysisJobs, read_report
from .logging import configure_logging
from .pages import (
    PageError,
    build_case_study,
    build_demo,
    context_template,
    load_context,
    load_layout,
    read_package,
)
from .pixel_drawing import PixelDrawing
from .pixel_review import PixelEvaluation, evaluate_pixels, evaluation_template, refine_pixels
from .pixel_world import load_world
from .preview_server import serve
from .project_frontend import validate_project_scene
from .project_scenes import (
    build_project_demo,
    build_project_scene,
    load_project_bindings,
    project_bindings_template,
    read_project_scene,
    serve_project_scene,
)
from .projects import CommentContext, ProjectCommands
from .providers import ProviderError, provider_health
from .publication_prs import PublicationPRs
from .publishing import Publishing
from .releases import Releases
from .scene_frontend import validate_scene
from .scene_reviews import SceneReviews
from .scenes import build_scene_demo, read_scene, serve_scene
from .scheduler import Scheduler
from .shared import GitHubSnapshotStore, SharedStateError
from .source import GitHubAnalyzer
from .store import SQLiteStateStore
from .visual_memory import VisualMemory, VisualReference


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(description="Portfolio Agent: simulation and public discovery")
    root.add_argument("--config", type=Path, help="JSON configuration file")
    root.add_argument("--state", type=Path, help="override the local SQLite path")
    root.add_argument(
        "--shared", action="store_true", help="explicitly use shared state; no local fallback"
    )
    commands = root.add_subparsers(dest="command", required=True)
    for name in (
        "visual-memory-init",
        "visual-memory-list",
        "visual-memory-add",
        "visual-memory-brief",
    ):
        memory = commands.add_parser(name, help="versioned pixel-art reference memory")
        memory.add_argument("--library", type=Path, required=True)
        if name == "visual-memory-add":
            memory.add_argument("--file", type=Path, required=True)
            memory.add_argument("--revision", required=True)
            memory.add_argument("--record-user-decision", action="store_true")
        if name == "visual-memory-brief":
            memory.add_argument("--project", required=True)
    template = commands.add_parser(
        "pixel-world-template", help="print an original editable world recipe"
    )
    template.add_argument("--seed", type=int, default=451)
    for name in ("pixel-evaluation-template", "pixel-evaluate"):
        evaluation = commands.add_parser(name, help="bind visual critique to browser evidence")
        evaluation.add_argument("directory", type=Path)
        evaluation.add_argument("--checks", type=Path, required=True)
        if name == "pixel-evaluate":
            evaluation.add_argument("--file", type=Path, required=True)
            evaluation.add_argument("--output", type=Path, required=True)
            evaluation.add_argument("--previous", type=Path)
    refinement = commands.add_parser(
        "pixel-refine", help="build/capture the next bounded visual round"
    )
    refinement.add_argument("--evaluation", type=Path, required=True)
    refinement.add_argument("--world", type=Path, required=True)
    refinement.add_argument("--output", type=Path, required=True)
    refinement.add_argument("--asset-library", type=Path)
    quality = commands.add_parser(
        "content-quality", help="inspect bounded evidence selection metrics"
    )
    quality.add_argument("task_id")
    commands.add_parser("feedback-history", help="read explicit preferences and their revision")
    feedback = commands.add_parser("record-feedback", help="preview or append a scoped preference")
    feedback.add_argument("--file", type=Path, required=True)
    feedback.add_argument("--revision", required=True)
    feedback.add_argument("--apply", action="store_true")
    brief = commands.add_parser("style-brief", help="resolve preferences for future artwork")
    brief.add_argument("repository")
    brief.add_argument("--target", choices=["card", "case_study"], required=True)
    for name in ("plan-update", "enqueue-update"):
        impact = commands.add_parser(
            name, help="compare approved analyses without redesigning outputs"
        )
        impact.add_argument("before_task_id")
        impact.add_argument("after_task_id")
        impact.add_argument("--targets", choices=["card", "case_study"], nargs="+", required=True)
        impact.add_argument("--redesign", action="store_true")
        impact.add_argument(
            "--baseline-task", help="approved content whose untouched sections survive"
        )
        if name == "enqueue-update":
            impact.add_argument("--plan-sha256", required=True)
    analyze = commands.add_parser("analyze", help="inspect a local source folder without execution")
    analyze.add_argument("repository", help="owner/name label; not verified against GitHub")
    analyze.add_argument("--source", type=Path, default=Path("."), help="local folder (default: .)")
    github = commands.add_parser("analyze-github", help="inspect public source at a pinned commit")
    github.add_argument("repository", help="public owner/repository")
    github.add_argument("--ref", help="branch, tag or full commit SHA (default: default branch)")
    enqueue = commands.add_parser("enqueue", help="register a task; does not approve execution")
    enqueue.add_argument("repository", help="owner/repository")
    enqueue.add_argument("--key", required=True, help="per-repository idempotency key")
    enqueue.add_argument("--priority", type=int, default=0)
    enqueue.add_argument("--fail-once", action="store_true")
    real = commands.add_parser(
        "enqueue-analysis", help="queue real public analysis; ready approves execution"
    )
    real.add_argument("repository")
    real.add_argument("--key", required=True)
    real.add_argument("--ref")
    real.add_argument("--priority", type=int, default=0)
    real.add_argument(
        "--targets", choices=["card", "case_study"], nargs="+", default=["card", "case_study"]
    )
    bind = commands.add_parser(
        "bind-analysis", help="preview real analysis for an unstarted task; --apply opts in"
    )
    bind.add_argument("task_id")
    bind.add_argument("--commit", required=True, help="full commit SHA to authorize")
    bind.add_argument("--apply", action="store_true")
    report = commands.add_parser(
        "analysis-report", help="read a task's validated durable analysis artifact"
    )
    report.add_argument("task_id")
    draft = commands.add_parser(
        "draft-preview", help="render a validated mock or local-model preview"
    )
    draft_source = draft.add_mutually_exclusive_group(required=True)
    draft_source.add_argument("--analysis-file", type=Path)
    draft_source.add_argument("--task", dest="task_id")
    draft.add_argument("--targets", choices=["card", "case_study"], nargs="+")
    commands.add_parser("provider-health", help="check the configured mock or local model server")
    bench = commands.add_parser(
        "benchmark-provider", help="benchmark fixed synthetic evidence cases"
    )
    bench.add_argument("--cases", choices=CASES, nargs="+", default=list(CASES))
    bench.add_argument("--repetitions", type=int, default=1)
    bench.add_argument("--budget-seconds", type=float, default=60.0)
    generated = commands.add_parser(
        "enqueue-generation", help="queue a draft from approved analysis"
    )
    generated.add_argument("analysis_task_id")
    generated.add_argument("--key", required=True)
    generated.add_argument("--targets", choices=["card", "case_study"], nargs="+")
    generated.add_argument("--priority", type=int, default=0)
    draft_report = commands.add_parser(
        "generation-draft", help="read and validate a saved content draft"
    )
    draft_report.add_argument("task_id")
    content = commands.add_parser(
        "approve-content", help="approve the exact saved draft for completion"
    )
    content.add_argument("task_id")
    content.add_argument("--draft-sha256", required=True)
    for name in ("build-card", "card-demo"):
        card = commands.add_parser(name, help="build an independent unpublished gallery card")
        if name == "build-card":
            card.add_argument("task_id")
        else:
            card.add_argument("--example", choices=CASES, default="python_cli")
        card.add_argument("--output", type=Path, required=True)
        card.add_argument("--layout", type=Path)
        card.add_argument("--asset-library", type=Path)
        card.add_argument("--title-asset")
        card.add_argument("--scene-asset")
        card.add_argument("--reference-assets", nargs="*", default=[])
    for name in ("verify-card", "preview-card"):
        card = commands.add_parser(name)
        card.add_argument("directory", type=Path)
        if name == "preview-card":
            card.add_argument("--port", type=int, default=8770)
    card_check = commands.add_parser(
        "validate-card", help="validate a collectible card in Chromium"
    )
    card_check.add_argument("directory", type=Path)
    card_check.add_argument("--output", type=Path, required=True)
    for name in ("prepare-card-review", "card-review", "approve-card-design", "reject-card-design"):
        review = commands.add_parser(name, help="review an exact card package independently")
        review.add_argument("directory", type=Path)
        if name == "prepare-card-review":
            review.add_argument("--output", type=Path, required=True)
        elif name != "card-review":
            review.add_argument("--package-sha256", required=True)
    publication = commands.add_parser(
        "prepare-publication", help="prepare a review bundle without changing the website"
    )
    publication.add_argument("--destination", type=Path, required=True)
    publication.add_argument("--output", type=Path, required=True)
    publication.add_argument("--card", type=Path)
    publication.add_argument("--reader", type=Path)
    publication.add_argument("--scene", type=Path)
    check_plan = commands.add_parser(
        "check-publication-plan",
        help="recheck exact approvals, payloads and destination conditions",
    )
    check_plan.add_argument("directory", type=Path)
    bind_pr = commands.add_parser(
        "prepare-publication-pr", help="bind a plan to a public GitHub base revision"
    )
    bind_pr.add_argument("directory", type=Path)
    bind_pr.add_argument("--repository", required=True)
    bind_pr.add_argument("--base", required=True)
    for name in ("open-publication-pr", "publication-pr-status"):
        request = commands.add_parser(name)
        request.add_argument("request_sha256")
        if name == "open-publication-pr":
            request.add_argument(
                "--apply", action="store_true", help="create the review branch and draft PR"
            )
    release = commands.add_parser(
        "authorize-publication", help="preview or record exact publication authorization"
    )
    release.add_argument("request_sha256")
    release.add_argument("--commit-sha", required=True)
    release.add_argument("--site-url", required=True)
    release.add_argument("--require-check", action="append", required=True)
    release.add_argument("--authorization-sha256")
    release.add_argument("--apply", action="store_true")
    for name in (
        "publication-release-status",
        "revoke-publication",
        "verify-publication-merge",
        "verify-publication",
    ):
        release = commands.add_parser(name)
        release.add_argument("authorization_sha256")
        if name == "revoke-publication":
            release.add_argument("--apply", action="store_true")
        if name == "verify-publication":
            release.add_argument("--deployment-id", type=int, required=True)
    case = commands.add_parser(
        "build-case-study", help="build an unpublished reviewed-content page"
    )
    case.add_argument("task_id")
    case.add_argument("--output", type=Path, required=True)
    case.add_argument("--layout", type=Path)
    case.add_argument("--context", type=Path, help="draft-bound, unreviewed author context JSON")
    demo = commands.add_parser(
        "case-study-demo", help="build an offline synthetic page without approval claims"
    )
    demo.add_argument("--output", type=Path, required=True)
    demo.add_argument("--example", choices=CASES, default="python_cli")
    demo.add_argument("--layout", type=Path)
    demo.add_argument("--context", type=Path, help="fixture-bound, unreviewed author context JSON")
    verify = commands.add_parser(
        "verify-case-study", help="check a preview package's file integrity"
    )
    verify.add_argument("directory", type=Path)
    context = commands.add_parser(
        "case-study-context-template", help="print a draft-bound author context template to edit"
    )
    context.add_argument("directory", type=Path)
    validation = commands.add_parser(
        "validate-case-study", help="run real Chromium frontend checks"
    )
    validation.add_argument("directory", type=Path)
    validation.add_argument("--output", type=Path, required=True)
    scene = commands.add_parser(
        "scene-demo", help="build an original unpublished pixel-world study"
    )
    scene.add_argument("--output", type=Path, required=True)
    scene.add_argument("--asset-library", type=Path)
    scene.add_argument("--project", default="demo/workshop")
    scene.add_argument("--title-asset")
    scene.add_argument("--scene-asset")
    scene.add_argument("--reference-assets", nargs="*", default=[])
    for name in ("project-scene-demo", "build-project-scene"):
        project_scene = commands.add_parser(
            name, help="build a proposed scene bound to project content"
        )
        if name == "project-scene-demo":
            project_scene.add_argument("--example", choices=CASES, default="python_cli")
        else:
            project_scene.add_argument("task_id")
        project_scene.add_argument("--output", type=Path, required=True)
        project_scene.add_argument("--asset-library", type=Path)
        project_scene.add_argument("--title-asset")
        project_scene.add_argument("--scene-asset")
        project_scene.add_argument("--reference-assets", nargs="*", default=[])
        project_scene.add_argument("--binding-file", type=Path)
        project_scene.add_argument("--world", type=Path, help="declarative interactive pixel world")
    for name in ("verify-project-scene", "preview-project-scene", "project-bindings-template"):
        project = commands.add_parser(name)
        project.add_argument("directory", type=Path)
        if name == "preview-project-scene":
            project.add_argument("--port", type=int, default=8769)
    project_check = commands.add_parser("validate-project-scene")
    project_check.add_argument("directory", type=Path)
    project_check.add_argument("--output", type=Path, required=True)
    for name in ("artwork-import", "artwork-generate", "artwork-list"):
        art = commands.add_parser(
            name, help="manage local unreviewed artwork; generation uses mock only"
        )
        art.add_argument("--library", type=Path, required=True)
        if name == "artwork-list":
            continue
        art.add_argument("--key", required=True)
        art.add_argument("--project", required=True)
        art.add_argument("--role", choices=["hero_title", "hero_scene", "reference"], required=True)
        art.add_argument("--replace-id")
        if name == "artwork-import":
            art.add_argument("--file", type=Path, required=True)
            art.add_argument("--creator", required=True)
            art.add_argument("--alt", required=True)
            art.add_argument("--license", required=True)
            art.add_argument("--license-note", default="")
            art.add_argument("--source-url")
        else:
            art.add_argument("--prompt", required=True)
            art.add_argument("--references", nargs="*", default=[])
            art.add_argument("--style-brief", type=Path)
            art.add_argument(
                "--recipe", type=Path, help="free declarative renderer instead of mock"
            )
    scene_check = commands.add_parser("validate-scene", help="check scene interactions in Chromium")
    scene_check.add_argument("directory", type=Path)
    scene_check.add_argument("--output", type=Path, required=True)
    for name in ("verify-scene", "preview-scene"):
        command = commands.add_parser(name)
        command.add_argument("directory", type=Path)
        if name == "preview-scene":
            command.add_argument("--port", type=int, default=8768)
    prepare = commands.add_parser(
        "prepare-design-review", help="validate and register a design preview"
    )
    prepare.add_argument("directory", type=Path)
    prepare.add_argument(
        "--output", type=Path, required=True, help="new validation/screenshot directory"
    )
    design = commands.add_parser("design-review", help="read the exact package's design decision")
    design.add_argument("directory", type=Path)
    for name in ("approve-design", "reject-design"):
        decision = commands.add_parser(name, help="record a separate digest-bound design decision")
        decision.add_argument("directory", type=Path)
        decision.add_argument("--package-sha256", required=True)
    for name in (
        "prepare-scene-review",
        "scene-review",
        "approve-scene-design",
        "reject-scene-design",
    ):
        scene_review = commands.add_parser(name, help="review the exact approved-content scene")
        scene_review.add_argument("directory", type=Path)
        if name == "prepare-scene-review":
            scene_review.add_argument("--output", type=Path, required=True)
        elif name != "scene-review":
            scene_review.add_argument("--package-sha256", required=True)
    preview = commands.add_parser(
        "preview-case-study", help="serve a verified snapshot on loopback"
    )
    preview.add_argument("directory", type=Path)
    preview.add_argument("--port", type=int, default=8765)
    for name in ("ready", "approve", "reject"):
        command = commands.add_parser(name)
        command.add_argument("task_id")
    run = commands.add_parser(
        "run", help="run eligible simulated stages until idle or bounded limit"
    )
    run.add_argument("--max-steps", type=int, default=100)
    checkpoints = commands.add_parser("checkpoints", help="inspect durable stage references")
    checkpoints.add_argument("--audit", action="store_true")
    commands.add_parser("status")
    commands.add_parser("audit")
    commands.add_parser("discover", help="read public repository metadata into the local registry")
    notify = commands.add_parser("notify", help="preview approval Issues; --apply writes to GitHub")
    notify.add_argument("--apply", action="store_true", help="create missing approval Issues")
    registry = commands.add_parser("registry", help="show durable discovery records")
    registry.add_argument(
        "--audit", action="store_true", help="show discovery and notification audit"
    )
    commands.add_parser(
        "demo-init", help="create a fresh offline demo registry and synthetic Issue"
    )
    commands.add_parser("projects", help="show project lifecycles and scoped simulated tasks")
    commands.add_parser("project-audit", help="show committed project decisions")
    comment = commands.add_parser(
        "command", help="apply a trusted local comment; does not authenticate GitHub events"
    )
    comment.add_argument("--issue", type=int, required=True)
    comment.add_argument("--comment-id", type=int, required=True)
    comment.add_argument(
        "--actor", required=True, help="trusted local test actor, not authentication"
    )
    comment.add_argument("--body", required=True)
    intake = commands.add_parser(
        "ingest-comment", help="preview a GitHub-verified comment; --apply decides and replies"
    )
    intake.add_argument("--issue", type=int, required=True)
    intake.add_argument("--comment-id", type=int, required=True)
    intake.add_argument("--apply", action="store_true")
    reply = commands.add_parser(
        "deliver-comment", help="recover an already committed response only"
    )
    reply.add_argument("--issue", type=int, required=True)
    reply.add_argument("--comment-id", type=int, required=True)
    deliveries = commands.add_parser(
        "comment-deliveries", help="inspect local response reservations"
    )
    deliveries.add_argument("--audit", action="store_true")
    commands.add_parser("shared-status", help="read configured private shared snapshot metadata")
    bootstrap = commands.add_parser(
        "shared-init", help="preview explicit shared bootstrap; --apply creates it"
    )
    source = bootstrap.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--source", type=Path, help="existing application database to copy consistently"
    )
    source.add_argument("--empty", action="store_true", help="initialize an empty task database")
    bootstrap.add_argument("--apply", action="store_true")
    dispatch = commands.add_parser(
        "dispatch",
        aliases=["reconcile"],
        help="preview dispatch/reconciliation; --apply sends work",
    )
    dispatch.add_argument("--apply", action="store_true")
    dispatch.add_argument(
        "--retry-exhausted", action="store_true", help="explicitly reset an exhausted wakeup"
    )
    status = commands.add_parser(
        "dispatch-status", help="inspect durable wakeups without dispatching"
    )
    status.add_argument("--audit", action="store_true")
    return root


def main(argv: list[str] | None = None) -> int:
    root = parser()
    args = root.parse_args(argv)
    configure_logging()
    try:
        config = AgentConfig.load(args.config)
        if args.command in {"pixel-evaluation-template", "pixel-evaluate", "pixel-refine"}:
            if args.shared or args.state is not None:
                raise ValueError("pixel evaluation does not use task state")
            if args.command == "pixel-evaluation-template":
                result = evaluation_template(args.directory, args.checks)
            elif args.command == "pixel-evaluate":
                evaluation = PixelEvaluation.model_validate_json(_bounded_feedback_file(args.file))
                result = evaluate_pixels(
                    args.directory, args.checks, evaluation, args.output, args.previous
                ).model_dump(mode="json")
            else:
                result = refine_pixels(args.evaluation, args.world, args.output, args.asset_library)
            print(json.dumps(result, indent=2))
            return 0
        if args.command.startswith("visual-memory-") or args.command == "pixel-world-template":
            if args.shared or args.state is not None:
                raise ValueError("visual libraries do not use task state")
            if args.command == "pixel-world-template":
                from .pixel_examples import study_world

                result = study_world(args.seed).model_dump(mode="json")
            else:
                memory = VisualMemory(args.library)
                if args.command == "visual-memory-init":
                    catalog = memory.initialize()
                elif args.command == "visual-memory-add":
                    item = VisualReference.model_validate_json(_bounded_feedback_file(args.file))
                    catalog = memory.append(item, args.revision, decision=args.record_user_decision)
                elif args.command == "visual-memory-brief":
                    result = memory.brief(args.project)
                    print(json.dumps(result, indent=2))
                    return 0
                else:
                    catalog = memory.read()
                result = {**catalog.model_dump(mode="json"), "revision": catalog.revision}
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"card-demo", "verify-card", "preview-card", "validate-card"}:
            if args.shared or args.state is not None:
                raise ValueError("standalone card previews do not use task state")
            if args.command == "card-demo":
                result = build_card_demo(
                    args.output,
                    args.example,
                    load_card_layout(args.layout) if args.layout else None,
                    library=args.asset_library,
                    title_asset=args.title_asset,
                    scene_asset=args.scene_asset,
                    references=args.reference_assets,
                )
            elif args.command == "validate-card":
                result = validate_card(args.directory, args.output).model_dump(mode="json")
            elif args.command == "verify-card":
                manifest, _ = read_card(args.directory)
                result = {
                    "integrity_valid": True,
                    "origin": manifest.origin,
                    "publication_authorized": False,
                }
            else:
                serve_card(args.directory, args.port)
                return 0
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {
            "project-scene-demo",
            "verify-project-scene",
            "preview-project-scene",
            "project-bindings-template",
            "validate-project-scene",
        }:
            if args.shared or args.state is not None:
                raise ValueError("standalone project previews do not use task state")
            if args.command == "project-scene-demo":
                result = build_project_demo(
                    args.output,
                    args.example,
                    library=args.asset_library,
                    title_asset=args.title_asset,
                    scene_asset=args.scene_asset,
                    references=args.reference_assets,
                    bindings=load_project_bindings(args.binding_file)
                    if args.binding_file
                    else None,
                    world=load_world(args.world) if args.world else None,
                )
            elif args.command == "validate-project-scene":
                result = validate_project_scene(args.directory, args.output).model_dump(mode="json")
            elif args.command == "verify-project-scene":
                manifest, _ = read_project_scene(args.directory)
                result = {
                    "integrity_valid": True,
                    "origin": manifest.origin,
                    "publication_authorized": False,
                }
            elif args.command == "project-bindings-template":
                result = project_bindings_template(args.directory)
            else:
                serve_project_scene(args.directory, args.port)
                return 0
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"artwork-import", "artwork-generate", "artwork-list"}:
            if args.shared or args.state is not None:
                raise ValueError("artwork libraries do not use task state")
            library = ArtworkLibrary(args.library)
            if args.command == "artwork-list":
                result = library.index().model_dump(mode="json")
            elif args.command == "artwork-import":
                result = library.import_file(
                    args.file,
                    key=args.key,
                    project=args.project,
                    role=args.role,
                    creator=args.creator,
                    alt_text=args.alt,
                    license=args.license,
                    license_note=args.license_note,
                    source_url=args.source_url,
                    replace_id=args.replace_id,
                ).model_dump(mode="json")
            else:
                result = generate_artwork(
                    library,
                    key=args.key,
                    project=args.project,
                    role=args.role,
                    prompt=args.prompt,
                    references=args.references,
                    replace_id=args.replace_id,
                    style_brief=(
                        StyleBrief.model_validate_json(_bounded_feedback_file(args.style_brief))
                        if args.style_brief
                        else None
                    ),
                    drawing=(
                        PixelDrawing.model_validate_json(_bounded_feedback_file(args.recipe))
                        if args.recipe
                        else None
                    ),
                ).model_dump(mode="json")
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"scene-demo", "verify-scene", "preview-scene", "validate-scene"}:
            if args.shared or args.state is not None:
                raise ValueError("scene demos do not use task state")
            if args.command == "scene-demo":
                result = build_scene_demo(
                    args.output,
                    args.asset_library,
                    project=args.project,
                    title_asset=args.title_asset,
                    scene_asset=args.scene_asset,
                    references=args.reference_assets,
                )
            elif args.command == "validate-scene":
                result = validate_scene(args.directory, args.output).model_dump(mode="json")
            elif args.command == "verify-scene":
                manifest, _ = read_scene(args.directory)
                result = {
                    "integrity_valid": True,
                    "status": manifest.status,
                    "publication_authorized": False,
                }
            else:
                serve_scene(args.directory, args.port)
                return 0
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {
            "case-study-demo",
            "verify-case-study",
            "preview-case-study",
            "case-study-context-template",
            "validate-case-study",
        }:
            if args.shared or args.state is not None:
                raise ValueError("standalone previews do not use task state")
            if args.command == "case-study-demo":
                result = build_demo(
                    args.output,
                    args.example,
                    load_layout(args.layout) if args.layout else None,
                    load_context(args.context) if args.context else None,
                )
            elif args.command == "validate-case-study":
                result = validate_frontend(args.directory, args.output).model_dump(mode="json")
            elif args.command == "case-study-context-template":
                result = context_template(args.directory)
            elif args.command == "verify-case-study":
                manifest, _ = read_package(args.directory)
                result = {
                    "integrity_valid": True,
                    "origin": manifest.origin,
                    "author_context_review": getattr(manifest, "author_context_review", "absent"),
                    "publication_authorized": False,
                    "note": "File consistency does not independently authenticate approval.",
                }
            else:
                serve(args.directory, args.port)
                return 0
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "benchmark-provider":
            if args.shared or args.state is not None:
                raise ValueError("provider benchmarks do not use task state")
            result = benchmark(
                config.generation,
                BenchmarkOptions(
                    cases=tuple(args.cases),
                    repetitions=args.repetitions,
                    budget_seconds=args.budget_seconds,
                ),
            )
            print(json.dumps(result, indent=2))
            return 0 if result["status"] == "passed" else 1
        if args.command == "provider-health":
            if args.shared or args.state is not None:
                raise ValueError("provider health does not use task state")
            print(json.dumps(provider_health(config.generation), indent=2))
            return 0
        if args.command == "draft-preview" and args.analysis_file is not None:
            if args.shared or args.state is not None:
                raise ValueError("file previews do not use task state")
            print(preview_file(args.analysis_file, config, args.targets).model_dump_json(indent=2))
            return 0
        if args.command in {"analyze", "analyze-github"}:
            if args.shared or args.state is not None:
                raise ValueError("analysis does not use task state")
            if args.command == "analyze":
                report = LocalAnalyzer(config.analysis).inspect(args.source, args.repository)
            else:
                api = GitHubClient.from_environment(token_variable="PORTFOLIO_SOURCE_TOKEN")
                report = GitHubAnalyzer(api, config.analysis, config.source).inspect(
                    args.repository, args.ref
                )
            print(report.encode())
            return 0
        if args.shared and (
            args.state is not None or args.command in {"demo-init", "shared-init", "shared-status"}
        ):
            raise ValueError("incompatible shared runtime options")
        if args.state is not None:
            config = AgentConfig.model_validate({**config.model_dump(), "state_path": args.state})
        if args.command in {"shared-status", "shared-init"}:
            if config.shared_state is None:
                raise ValueError("shared state configuration required")
            client = GitHubClient.from_environment(
                require_token=True, token_variable="PORTFOLIO_STATE_TOKEN"
            )
            backend = GitHubSnapshotStore(config.shared_state, client)
            if args.command == "shared-status":
                result = backend.status()
            else:
                result = SharedDatabase(backend).initialize(args.source, apply=args.apply)
            print(json.dumps(result, indent=2))
            return 0
        database = None
        if args.shared:
            if config.shared_state is None:
                raise ValueError("shared state configuration required")
            client = GitHubClient.from_environment(
                require_token=True, token_variable="PORTFOLIO_STATE_TOKEN"
            )
            database = SharedDatabase(GitHubSnapshotStore(config.shared_state, client))
        if args.command in {"feedback-history", "record-feedback", "style-brief"}:
            memory = FeedbackMemory(config, database or LocalDatabase(config.state_path))
            if args.command == "feedback-history":
                result = memory.history()
            elif args.command == "style-brief":
                result = memory.brief(args.repository, args.target).model_dump(mode="json")
            else:
                preference = Preference.model_validate_json(_bounded_feedback_file(args.file))
                result = memory.record(preference, args.revision, apply=args.apply)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"plan-update", "enqueue-update"}:
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            service = ChangeImpact(config, database or LocalDatabase(config.state_path), artifacts)
            if args.command == "plan-update":
                plan = service.plan(
                    args.before_task_id,
                    args.after_task_id,
                    args.targets,
                    redesign=args.redesign,
                    baseline_task_id=args.baseline_task,
                )
                result = {"plan_sha256": plan.sha256, **plan.model_dump(mode="json")}
            else:
                result = service.enqueue(
                    args.before_task_id,
                    args.after_task_id,
                    args.targets,
                    args.plan_sha256,
                    redesign=args.redesign,
                    baseline_task_id=args.baseline_task,
                )
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {
            "authorize-publication",
            "publication-release-status",
            "revoke-publication",
            "verify-publication-merge",
            "verify-publication",
        }:
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            api = (
                None
                if args.command == "publication-release-status"
                else GitHubClient.from_environment(
                    require_token=True, token_variable="PORTFOLIO_PUBLISH_TOKEN"
                )
            )
            service = Releases(config, database or LocalDatabase(config.state_path), artifacts, api)
            if args.command == "authorize-publication":
                result = service.authorize(
                    args.request_sha256,
                    args.commit_sha,
                    args.site_url,
                    args.require_check,
                    apply=args.apply,
                    authorization_sha256=args.authorization_sha256,
                )
            elif args.command == "publication-release-status":
                result = service.status(args.authorization_sha256)
            elif args.command == "revoke-publication":
                result = service.revoke(args.authorization_sha256, apply=args.apply)
            elif args.command == "verify-publication-merge":
                result = service.observe_merge(args.authorization_sha256)
            else:
                result = service.verify(args.authorization_sha256, args.deployment_id)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {
            "prepare-publication-pr",
            "open-publication-pr",
            "publication-pr-status",
        }:
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            api = (
                None
                if args.command == "publication-pr-status"
                else GitHubClient.from_environment(
                    require_token=True, token_variable="PORTFOLIO_PUBLISH_TOKEN"
                )
            )
            service = PublicationPRs(
                config, database or LocalDatabase(config.state_path), artifacts, api
            )
            if args.command == "prepare-publication-pr":
                request = service.bind(args.directory, args.repository, args.base)
                result = service.status(request.request_sha256)
            elif args.command == "open-publication-pr":
                result = service.open(args.request_sha256, apply=args.apply)
            else:
                result = service.status(args.request_sha256)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"prepare-publication", "check-publication-plan"}:
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            service = Publishing(config, database or LocalDatabase(config.state_path), artifacts)
            if args.command == "prepare-publication":
                result = service.prepare(
                    args.destination,
                    args.output,
                    card=args.card,
                    reader=args.reader,
                    scene=args.scene,
                ).model_dump(mode="json")
            else:
                result = service.check(args.directory)
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "checkpoints":
            result = Checkpoints(
                config, database or LocalDatabase(config.state_path), initialize=False
            ).records(audit=args.audit)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {
            "prepare-design-review",
            "design-review",
            "approve-design",
            "reject-design",
            "prepare-scene-review",
            "scene-review",
            "approve-scene-design",
            "reject-scene-design",
            "prepare-card-review",
            "card-review",
            "approve-card-design",
            "reject-card-design",
        }:
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            review_type = (
                CardReviews
                if "card" in args.command
                else (SceneReviews if "scene" in args.command else DesignReviews)
            )
            service = review_type(config, database or LocalDatabase(config.state_path), artifacts)
            if args.command in {"design-review", "scene-review", "card-review"}:
                result = service.status(args.directory)
            elif args.command in {
                "prepare-design-review",
                "prepare-scene-review",
                "prepare-card-review",
            }:
                result = service.prepare(args.directory, args.output).model_dump(mode="json")
            else:
                result = service.decide(
                    args.directory,
                    args.package_sha256,
                    "approved"
                    if args.command
                    in {"approve-design", "approve-scene-design", "approve-card-design"}
                    else "rejected",
                ).model_dump(mode="json")
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"dispatch", "reconcile", "dispatch-status"}:
            apply = getattr(args, "apply", False)
            retry = getattr(args, "retry_exhausted", False)
            if (apply and not args.shared) or (retry and not apply):
                raise ValueError("dispatch writes require --shared and retry requires --apply")
            client = GitHubClient.from_environment(
                require_token=apply, token_variable="PORTFOLIO_DISPATCH_TOKEN"
            )
            dispatcher = Dispatcher(config, database or LocalDatabase(config.state_path), client)
            result = (
                dispatcher.apply(retry_exhausted=retry)
                if apply
                else dispatcher.preview(audit=getattr(args, "audit", False))
            )
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"ingest-comment", "deliver-comment", "comment-deliveries"}:
            client = GitHubClient.from_environment(
                require_token=args.command != "comment-deliveries"
            )
            ingress = CommentIngress(config, client, database=database)
            if args.command == "comment-deliveries":
                result = ingress.deliveries(audit=args.audit)
            else:
                ref = CommentRef(issue_number=args.issue, comment_id=args.comment_id)
                if args.command == "deliver-comment":
                    result = ingress.deliver(ref)
                else:
                    result = ingress.apply(ref) if args.apply else ingress.preview(ref)
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"demo-init", "command", "projects", "project-audit"}:
            if args.command == "demo-init":
                result = initialize_demo(config)
            else:
                service = ProjectCommands(config, database=database)
                if args.command == "projects":
                    result = service.projects()
                elif args.command == "project-audit":
                    result = service.audit()
                else:
                    result = service.process(
                        CommentContext(
                            destination=config.discovery.issue_repository,
                            issue_number=args.issue,
                            comment_id=args.comment_id,
                            verified_actor=args.actor,
                        ),
                        args.body,
                    )
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"discover", "notify", "registry"}:
            if args.command != "registry" and config.discovery is None:
                raise ValueError("discovery configuration required")
            registry = Registry(config.state_path, database=database)
            if args.command == "registry":
                result = registry.events() if args.audit else registry.records()
            else:
                client = GitHubClient.from_environment(
                    require_token=args.command == "notify" and args.apply
                )
                discovery = Discovery(registry, client, config.discovery)
                if args.command == "discover":
                    result = discovery.scan()
                else:
                    result = discovery.notify() if args.apply else discovery.plan()
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "draft-preview":
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            result = preview_task(
                args.task_id,
                config,
                database or LocalDatabase(config.state_path),
                artifacts,
                args.targets,
            )
            print(result.model_dump_json(indent=2))
            return 0
        if args.command in {
            "enqueue-generation",
            "generation-draft",
            "approve-content",
            "content-quality",
        }:
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            service = GenerationJobs(
                config, database or LocalDatabase(config.state_path), artifacts
            )
            if args.command == "enqueue-generation":
                result = service.enqueue(
                    args.analysis_task_id, args.key, targets=args.targets, priority=args.priority
                ).model_dump(mode="json")
            elif args.command == "content-quality":
                result = content_quality(
                    args.task_id, config, database or LocalDatabase(config.state_path), artifacts
                )
            elif args.command == "approve-content":
                result = service.approve(args.task_id, args.draft_sha256).model_dump(mode="json")
            else:
                result = service.report(args.task_id)
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "build-card":
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            result = build_card(
                args.task_id,
                config,
                database or LocalDatabase(config.state_path),
                artifacts,
                args.output,
                load_card_layout(args.layout) if args.layout else None,
                library=args.asset_library,
                title_asset=args.title_asset,
                scene_asset=args.scene_asset,
                references=args.reference_assets,
            )
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "build-case-study":
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            result = build_case_study(
                args.task_id,
                config,
                database or LocalDatabase(config.state_path),
                artifacts,
                args.output,
                load_layout(args.layout) if args.layout else None,
                load_context(args.context) if args.context else None,
            )
            print(json.dumps(result, indent=2))
            return 0
        if args.command == "build-project-scene":
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            result = build_project_scene(
                args.task_id,
                config,
                database or LocalDatabase(config.state_path),
                artifacts,
                args.output,
                library=args.asset_library,
                title_asset=args.title_asset,
                scene_asset=args.scene_asset,
                references=args.reference_assets,
                bindings=load_project_bindings(args.binding_file) if args.binding_file else None,
                world=load_world(args.world) if args.world else None,
            )
            print(json.dumps(result, indent=2))
            return 0
        if args.command in {"enqueue-analysis", "bind-analysis", "analysis-report"}:
            selected_database = database or LocalDatabase(config.state_path)
            if args.command == "analysis-report":
                service = AnalysisJobs(config, selected_database)
                artifacts = (
                    GitHubArtifactStore(config.shared_state, client)
                    if args.shared
                    else LocalArtifactStore(config.state_path.parent / "artifacts")
                )
                result = read_report(service.task(args.task_id), artifacts).model_dump(mode="json")
            else:
                api = GitHubClient.from_environment(token_variable="PORTFOLIO_SOURCE_TOKEN")
                service = AnalysisJobs(config, selected_database, api)
                if args.command == "enqueue-analysis":
                    result = service.enqueue(
                        args.repository,
                        args.key,
                        ref=args.ref,
                        priority=args.priority,
                        targets=tuple(args.targets),
                    ).model_dump(mode="json")
                else:
                    result = service.bind(args.task_id, args.commit, apply=args.apply)
            print(json.dumps(result, indent=2))
            return 0
        scheduler = Scheduler(SQLiteStateStore(config.state_path, database=database), config)
        if args.command == "enqueue":
            result = scheduler.enqueue(
                args.repository, args.key, priority=args.priority, fail_once=args.fail_once
            ).model_dump(mode="json")
        elif args.command in {"ready", "approve", "reject"}:
            result = scheduler.decide(args.task_id, args.command).model_dump(mode="json")
        elif args.command == "run":
            checkpoints = Checkpoints(config, scheduler.store.database)
            artifacts = (
                GitHubArtifactStore(config.shared_state, client)
                if args.shared
                else LocalArtifactStore(config.state_path.parent / "artifacts")
            )
            result = {"steps": BoundedRunner(scheduler, checkpoints, artifacts).run(args.max_steps)}
        elif args.command == "status":
            result = [task.model_dump(mode="json") for task in scheduler.snapshot().tasks.values()]
        else:
            result = [event.model_dump(mode="json") for event in scheduler.snapshot().audit]
        print(json.dumps(result, indent=2))
    except KeyboardInterrupt:
        return 130
    except (
        AnalysisError,
        CommandError,
        SharedStateError,
        ArtifactError,
        ExecutionError,
        GenerationError,
        ProviderError,
        PageError,
        FeedbackError,
    ) as error:
        root.exit(2, f"error: {error}\n")
    except GitHubError as error:
        root.exit(
            2, f"error: {error}; inspect registry and retry reconciliation after resolving access\n"
        )
    except (ValidationError, ValueError, KeyError, OSError, sqlite3.Error):
        # Validation errors may contain untrusted input. Keep CLI failures bounded and safe.
        root.exit(
            2, "error: invalid input, task state, or state storage; see usage and documentation\n"
        )
    return 0


def _bounded_feedback_file(path):
    from .pages import _bounded_file

    return _bounded_file(path, 24576)
