"""Exact-package visual decisions for approved-content project scenes."""

import hashlib
import textwrap
from typing import Annotated, Literal

from pydantic import Field

from .content_models import Digest
from .design_models import DesignReview
from .design_reviews import DesignReviews
from .frontend import package_digest
from .pages import PageError
from .pixel_letters import pixel_title_svg
from .project_art import project_svg
from .project_frontend import ProjectFrontendReport, WorldFrontendReport, validate_project_scene
from .project_scenes import ProjectScene, project_styles, read_project_scene, render_project
from .scenes import WorldTokens


class SceneDesignReview(DesignReview):
    contract: Literal["pixel-project-design-review-v1"] = "pixel-project-design-review-v1"
    validation: Annotated[
        ProjectFrontendReport | WorldFrontendReport, Field(discriminator="contract")
    ]
    direction_sha256: Digest
    tokens_sha256: Digest
    artwork_sha256: Digest
    bindings_sha256: Digest | None = None
    asset_ids: tuple[Digest, ...] = Field(max_length=10)


def _digest(record):
    return hashlib.sha256(record.model_dump_json().encode()).hexdigest()


class SceneReviews(DesignReviews):
    schema = "scene_design_schema"
    table = "scene_design_reviews"
    audit = "scene_design_audit"
    backup_label = "scene-design-reviews"
    review_model = SceneDesignReview

    def _package(self, directory):
        manifest, payloads = read_project_scene(directory)
        if manifest.origin != "approved_generation":
            raise PageError("scene_review_requires_current_approved_source")
        scene = ProjectScene.model_validate_json(payloads["project.json"])
        # Reuse authoritative task/artifact replay and canonical reader checks.
        reader, page, reader_digest, task = DesignReviews(
            self.config, self.database, self.artifacts
        )._package(directory / "reader")
        if page != scene.source or reader_digest != package_digest(
            {
                name.removeprefix("reader/"): value
                for name, value in payloads.items()
                if name.startswith("reader/")
            }
        ):
            raise PageError("scene_review_source_mismatch")
        tokens = WorldTokens.model_validate_json(payloads["tokens.json"])
        if tokens != WorldTokens():
            raise PageError("scene_review_tokens_mismatch_rebuild_required")
        title = (
            scene.artwork.hero_title.alt_text
            if scene.artwork.hero_title
            else page.draft.source.repository.split("/", 1)[1]
        )
        wrapped = "\n".join(
            textwrap.wrap(title, width=16, break_long_words=True, break_on_hyphens=True)
        )
        expected = {
            "index.html": render_project(scene),
            "assets/styles.css": project_styles(scene, tokens),
            "assets/scene.svg": project_svg(scene.direction.composition, tokens.palette),
            "assets/title.svg": pixel_title_svg(wrapped, tokens.palette),
        }
        if any(
            payloads[name].replace(b"\r\n", b"\n") != value.replace(b"\r\n", b"\n")
            for name, value in expected.items()
        ):
            raise PageError("scene_review_renderer_mismatch_rebuild_required")
        return reader, page, package_digest(payloads), task

    def _status_digest(self, directory):
        return package_digest(read_project_scene(directory)[1])

    def _validate(self, directory, output):
        return validate_project_scene(directory, output)

    def _review_details(self, directory, manifest, digest):
        _, payloads = read_project_scene(directory)
        if package_digest(payloads) != digest:
            raise PageError("design_review_package_changed")
        scene = ProjectScene.model_validate_json(payloads["project.json"])
        return {
            **super()._review_details(directory, manifest, digest),
            "direction_sha256": _digest(scene.direction),
            "tokens_sha256": _digest(WorldTokens.model_validate_json(payloads["tokens.json"])),
            "artwork_sha256": _digest(scene.artwork),
            "bindings_sha256": _digest(scene.bindings) if scene.bindings else None,
            "asset_ids": tuple(record.id for record in scene.artwork.records()),
        }
