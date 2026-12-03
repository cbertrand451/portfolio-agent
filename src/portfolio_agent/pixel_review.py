"""Evidence-bound agent evaluation and bounded, immutable world refinement rounds."""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .artwork import identity
from .content_models import Digest
from .evidence import Record, json_object
from .frontend import package_digest
from .pages import PageError, _bounded_file, _safe_directory
from .pixel_world import load_world
from .project_frontend import WorldFrontendReport, validate_project_scene
from .project_scenes import ProjectScene, _build_project, read_project_scene


class PixelFinding(Record):
    criterion: Literal[
        "pixels",
        "palette",
        "lighting",
        "composition",
        "typography",
        "motion",
        "accessibility",
        "responsive",
        "provenance",
    ]
    observation: str = Field(min_length=1, max_length=1000)
    proposed_change: str = Field(min_length=1, max_length=1000)


class PixelEvaluation(Record):
    contract: Literal["pixel-evaluation-v1"] = "pixel-evaluation-v1"
    package_sha256: Digest
    validation_sha256: Digest
    inspected_images: tuple[str, ...] = Field(min_length=2, max_length=16)
    inspection_statement: str = Field(min_length=1, max_length=2000)
    disposition: Literal["revise", "ready_for_human_review", "blocked"]
    findings: tuple[PixelFinding, ...] = Field(default=(), max_length=16)

    @model_validator(mode="after")
    def actionable(self):
        if self.disposition in {"revise", "blocked"} and not self.findings:
            raise ValueError("revision/blocker needs evidence and proposed action")
        return self


class PixelEvaluationReceipt(Record):
    contract: Literal["pixel-evaluation-receipt-v1"] = "pixel-evaluation-receipt-v1"
    package_directory: str
    checks_directory: str
    evaluation: PixelEvaluation
    round: int = Field(ge=1, le=3, strict=True)
    previous: "PixelEvaluationReceipt | None" = None
    publication_authorized: Literal[False] = False

    @model_validator(mode="after")
    def lineage(self):
        if self.round == 1:
            if self.previous is not None:
                raise ValueError("first evaluation has no predecessor")
        elif (
            self.previous is None
            or self.previous.round != self.round - 1
            or self.previous.evaluation.disposition != "revise"
        ):
            raise ValueError("invalid refinement lineage")
        return self


def load_receipt(path):
    _safe_directory(path.absolute().parent)
    return PixelEvaluationReceipt.model_validate(
        json.loads(_bounded_file(path, 128 * 1024), object_pairs_hook=json_object)
    )


def evaluation_template(directory, checks):
    digest, report_digest, images = verify_evidence(directory, checks)
    return {
        "contract": "pixel-evaluation-v1",
        "package_sha256": digest,
        "validation_sha256": report_digest,
        "inspected_images": sorted(images),
        "inspection_statement": "",
        "disposition": "revise",
        "findings": [],
    }


def verify_evidence(directory, checks):
    _, payloads = read_project_scene(directory)
    scene = ProjectScene.model_validate_json(payloads["project.json"])
    if not scene.world:
        raise PageError("pixel_evaluation_requires_world")
    _safe_directory(checks.absolute())
    raw = _bounded_file(checks / "validation.json", 65536)
    report = WorldFrontendReport.model_validate(json.loads(raw, object_pairs_hook=json_object))
    digest = package_digest(payloads)
    if report.package_sha256 != digest or [row.width for row in report.world_evidence] != [
        390,
        1280,
    ]:
        raise PageError("pixel_evaluation_stale_evidence")
    images = {f"{v.width}.png": (v.screenshot_sha256, v.screenshot_bytes) for v in report.viewports}
    for viewport in report.world_evidence:
        if viewport.seed != scene.world.seed:
            raise PageError("pixel_evaluation_seed_mismatch")
        for shot in viewport.screenshots:
            if shot.path in images:
                raise PageError("pixel_evaluation_duplicate_evidence")
            images[shot.path] = (shot.sha256, shot.size)
    for name, (expected, size) in images.items():
        data = _bounded_file(checks / name, 4 * 1024 * 1024)
        if len(data) != size or hashlib.sha256(data).hexdigest() != expected:
            raise PageError("pixel_evaluation_screenshot_changed")
    return digest, hashlib.sha256(raw).hexdigest(), images


def evaluate_pixels(directory, checks, evaluation, output, previous=None):
    digest, report_digest, images = verify_evidence(directory, checks)
    if (evaluation.package_sha256, evaluation.validation_sha256) != (digest, report_digest):
        raise PageError("pixel_evaluation_stale_evidence")
    if set(evaluation.inspected_images) != set(images):
        raise PageError("pixel_evaluation_inspect_all_states")
    prior = load_receipt(previous) if previous else None
    if prior:
        prior_digest, prior_report, _ = verify_evidence(
            Path(prior.package_directory), Path(prior.checks_directory)
        )
        if (prior_digest, prior_report) != (
            prior.evaluation.package_sha256,
            prior.evaluation.validation_sha256,
        ) or prior_digest == digest:
            raise PageError("pixel_refinement_stale_evaluation")
        _, before = read_project_scene(Path(prior.package_directory))
        _, after = read_project_scene(directory)
        if (
            ProjectScene.model_validate_json(before["project.json"]).source
            != ProjectScene.model_validate_json(after["project.json"]).source
        ):
            raise PageError("pixel_refinement_source_changed")
    receipt = PixelEvaluationReceipt(
        package_directory=str(directory.absolute()),
        checks_directory=str(checks.absolute()),
        evaluation=evaluation,
        round=prior.round + 1 if prior else 1,
        previous=prior,
    )
    _safe_review_output(output, (directory, checks))
    with output.open("xb") as stream:
        stream.write(receipt.model_dump_json(indent=2).encode())
    return receipt


def refine_pixels(receipt_path, world_path, output, library=None):
    prior = load_receipt(receipt_path)
    if prior.round >= 3 or prior.evaluation.disposition != "revise":
        raise PageError("pixel_refinement_stopped")
    source = Path(prior.package_directory)
    digest, report_digest, _ = verify_evidence(source, Path(prior.checks_directory))
    if (digest, report_digest) != (
        prior.evaluation.package_sha256,
        prior.evaluation.validation_sha256,
    ):
        raise PageError("pixel_refinement_stale_evaluation")
    _, payloads = read_project_scene(source)
    scene = ProjectScene.model_validate_json(payloads["project.json"])
    if scene.artwork.records() and library is None:
        raise PageError("pixel_refinement_original_artwork_library_required")
    output = output.absolute()
    world = load_world(world_path)
    if world == scene.world:
        raise PageError("pixel_refinement_recipe_unchanged")
    _safe_review_output(output, (source, Path(prior.checks_directory)))
    output.mkdir()
    reader = {
        name.removeprefix("reader/"): data
        for name, data in payloads.items()
        if name.startswith("reader/")
    }
    _build_project(
        reader,
        output / "package",
        library=library,
        title_asset=scene.artwork.hero_title.id if scene.artwork.hero_title else None,
        scene_asset=scene.artwork.hero_scene.id if scene.artwork.hero_scene else None,
        references=tuple(record.id for record in scene.artwork.references),
        bindings=scene.bindings,
        world=world,
    )
    # Keep a run identity even if Chromium fails. There is no successful evaluation on failure.
    run = {
        "round": prior.round + 1,
        "previous_receipt_sha256": identity(prior.model_dump()),
        "parent_package_sha256": digest,
        "publication_authorized": False,
    }
    (output / "run.json").write_text(json.dumps(run, indent=2), encoding="utf-8")
    validate_project_scene(output / "package", output / "checks")
    template = evaluation_template(output / "package", output / "checks")
    (output / "evaluation-template.json").write_text(
        json.dumps(template, indent=2), encoding="utf-8"
    )
    return {**run, "output": str(output), "state": "awaiting_visual_evaluation"}


def _safe_review_output(output, inputs):
    absolute = output.absolute()
    if any(
        part.casefold() in {"..", ".git", ".agents", ".codex", ".ssh", ".aws"}
        for part in absolute.parts
    ) or any(absolute.resolve().is_relative_to(source.absolute().resolve()) for source in inputs):
        raise PageError("pixel_evaluation_unsafe_output")
    _safe_directory(absolute.parent, create=True)
