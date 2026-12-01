"""Separate frontend evidence and design decisions; no publication authority."""

from typing import Literal

from pydantic import Field, model_validator

from .config import RepositoryName
from .content_models import Digest
from .evidence import Record


class ViewportCheck(Record):
    width: Literal[390, 1280]
    height: Literal[844, 900]
    passed: Literal[True] = True
    screenshot_sha256: Digest
    screenshot_bytes: int = Field(gt=0, le=4 * 1024 * 1024, strict=True)


class FrontendReport(Record):
    contract: Literal["case-study-frontend-validation-v1"] = "case-study-frontend-validation-v1"
    package_sha256: Digest
    status: Literal["passed"] = "passed"
    browser: Literal["chromium"] = "chromium"
    browser_version: str = Field(pattern=r"^[0-9]+(?:\.[0-9]+){1,3}$", max_length=60)
    checks: tuple[str, ...] = (
        "static_structure",
        "local_stylesheet",
        "no_horizontal_overflow",
        "readable_content",
        "section_navigation",
        "native_disclosures",
        "keyboard_skip_link",
        "no_external_requests",
    )
    viewports: tuple[ViewportCheck, ViewportCheck]

    @model_validator(mode="after")
    def complete_checks(self):
        if self.checks != type(self).model_fields["checks"].default or [
            (v.width, v.height) for v in self.viewports
        ] != [(390, 844), (1280, 900)]:
            raise ValueError("incomplete frontend validation")
        return self


class DesignReview(Record):
    contract: Literal["case-study-design-review-v1"] = "case-study-design-review-v1"
    package_sha256: Digest
    repository: RepositoryName
    generation_task_id: str = Field(min_length=1, max_length=200)
    approved_draft_sha256: Digest
    author_context_sha256: Digest | None = None
    author_context_review: Literal["absent", "awaiting_review"]
    validation: FrontendReport
    state: Literal["awaiting_design_review", "approved", "rejected"] = "awaiting_design_review"
    registered_at: float = Field(ge=0, allow_inf_nan=False)
    decided_at: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    decision_source: Literal["trusted_cli"] | None = None
    publication_authorized: Literal[False] = False

    @model_validator(mode="after")
    def separate_decision(self):
        if self.validation.package_sha256 != self.package_sha256:
            raise ValueError("validation package mismatch")
        pending = self.state == "awaiting_design_review"
        if (
            (pending and (self.decided_at is not None or self.decision_source is not None))
            or (not pending and (self.decided_at is None or self.decision_source is None))
            or (self.decided_at is not None and self.decided_at < self.registered_at)
            or (self.author_context_sha256 is None) != (self.author_context_review == "absent")
        ):
            raise ValueError("inconsistent design decision")
        return self
