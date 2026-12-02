"""Independent, exact-package card design approval; never publication authority."""

import hashlib
from typing import Literal

from pydantic import Field

from .card_frontend import CardFrontendReport, validate_card
from .card_packages import CardArtwork, CollectibleLayout
from .cards import GalleryCard, read_card
from .content_models import Digest
from .design_models import DesignReview
from .design_reviews import DesignReviews
from .frontend import package_digest
from .generation_jobs import DRAFT_POINTER, GenerationJobs, read_draft
from .models import TaskState
from .pages import PageError


class CardDesignReview(DesignReview):
    contract: Literal["gallery-card-design-review-v1"] = "gallery-card-design-review-v1"
    validation: CardFrontendReport
    artwork_sha256: Digest
    layout_sha256: Digest
    asset_ids: tuple[Digest, ...] = Field(max_length=10)
    author_context_sha256: None = None
    author_context_review: Literal["absent"] = "absent"


class CardReviews(DesignReviews):
    schema = "card_design_schema"
    table = "card_design_reviews"
    audit = "card_design_audit"
    backup_label = "card-design-reviews"
    review_model = CardDesignReview

    def _package(self, directory):
        manifest, payloads = read_card(directory)
        if manifest.schema_version != 2 or manifest.origin != "approved_generation":
            raise PageError("card_review_requires_current_approved_source")
        card = GalleryCard.model_validate_json(payloads["card.json"])
        task = GenerationJobs(self.config, self.database, self.artifacts).task(
            card.generation_task_id
        )
        if (
            task.state != TaskState.COMPLETED
            or task.generation_job is None
            or "card" not in task.generation_job.targets
            or task.reviewed_draft_sha256 != card.approved_draft_sha256
        ):
            raise PageError("card_review_requires_completed_content_review")
        wrapper = read_draft(task, self.database, self.artifacts)
        pointer = DRAFT_POINTER.fullmatch(task.outputs.get("0:generate", ""))
        if (
            pointer is None
            or pointer[1] != card.approved_draft_sha256
            or wrapper.draft != card.draft
        ):
            raise PageError("card_review_source_mismatch")
        return manifest, card, package_digest(payloads), task

    def _status_digest(self, directory):
        return package_digest(read_card(directory)[1])

    def _validate(self, directory, output):
        return validate_card(directory, output)

    def _review_details(self, directory, manifest, digest):
        _, payloads = read_card(directory)
        if package_digest(payloads) != digest:
            raise PageError("design_review_package_changed")
        artwork = CardArtwork.model_validate_json(payloads["artwork.json"])
        layout = CollectibleLayout.model_validate_json(payloads["layout.json"])
        return {
            "author_context_sha256": None,
            "author_context_review": "absent",
            "artwork_sha256": hashlib.sha256(artwork.model_dump_json().encode()).hexdigest(),
            "layout_sha256": hashlib.sha256(layout.model_dump_json().encode()).hexdigest(),
            "asset_ids": tuple(dict.fromkeys(record.id for record in artwork.records())),
        }
