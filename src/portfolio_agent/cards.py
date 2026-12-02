"""Independent, unpublished gallery-card packages from reviewed generation drafts."""

import hashlib
import html
import json
import re
import textwrap
from importlib.resources import files
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .content_models import ContentDraft, Digest
from .evidence import Record, json_object
from .generation_jobs import DRAFT_POINTER, GenerationJobs, read_draft
from .models import TaskState
from .pages import MAX_PACKAGE_BYTES, PageError, PreviewFile, _bounded_file, _safe_directory
from .pixel_letters import pixel_title_svg
from .preview_server import snapshot_server
from .scenes import SCENE_CSP, WorldPalette

CARD_FILES = (
    "index.html",
    "assets/styles.css",
    "assets/title.svg",
    "card.json",
    "layout.json",
    "README.txt",
)


class CardLayout(Record):
    contract: Literal["gallery-card-layout-v1"] = "gallery-card-layout-v1"
    composition: Literal["poster", "horizontal"] = "poster"
    case_study_path: str | None = Field(default=None, max_length=500)

    @field_validator("case_study_path")
    @classmethod
    def local_destination(cls, value):
        # Site-root-relative routes only; no schemes, traversal, queries or fragments.
        if value is not None and not re.fullmatch(
            r"/(?:[A-Za-z0-9_-]+/)*(?:[A-Za-z0-9_-]+(?:\.html)?/?)", value
        ):
            raise ValueError("case-study destination must be a site-root-relative route")
        return value


class GalleryCard(Record):
    schema_version: Literal[1] = 1
    contract: Literal["gallery-card-v1"] = "gallery-card-v1"
    origin: Literal["approved_generation", "synthetic_demo"] = "approved_generation"
    generation_task_id: str | None = Field(default=None, min_length=1, max_length=200)
    approved_draft_sha256: Digest | None = None
    draft: ContentDraft

    @model_validator(mode="after")
    def source_scope(self):
        if "card" not in self.draft.source.targets:
            raise ValueError("card target required")
        if self.origin == "synthetic_demo":
            if (
                self.generation_task_id is not None
                or self.approved_draft_sha256 is not None
                or self.draft.source.kind != "analysis_file"
            ):
                raise ValueError("demo cannot claim approval")
        elif (
            self.draft.source.kind != "approved_task"
            or self.generation_task_id is None
            or self.approved_draft_sha256 is None
        ):
            raise ValueError("card requires reviewed generation provenance")
        return self


class CardManifest(Record):
    schema_version: Literal[1] = 1
    contract: Literal["gallery-card-preview-v1"] = "gallery-card-preview-v1"
    renderer_contract: Literal["gallery-card-html-v1"] = "gallery-card-html-v1"
    status: Literal["unreviewed_design_preview"] = "unreviewed_design_preview"
    origin: Literal["approved_generation", "synthetic_demo"]
    generation_task_id: str | None = Field(default=None, min_length=1, max_length=200)
    approved_draft_sha256: Digest | None = None
    files: tuple[PreviewFile, ...] = Field(min_length=len(CARD_FILES), max_length=len(CARD_FILES))


def load_card_layout(path):
    try:
        _safe_directory(path.absolute().parent)
        value = json.loads(
            _bounded_file(path, 16384).decode("utf-8-sig"), object_pairs_hook=json_object
        )
        if isinstance(value, dict) and value.get("contract") == "gallery-card-layout-v2":
            from .card_packages import CollectibleLayout

            return CollectibleLayout.model_validate(value)
        return CardLayout.model_validate(value)
    except (OSError, ValueError, RecursionError):
        raise PageError("card_invalid_layout") from None


def render_card(card, layout):
    escape = html.escape
    draft = card.draft
    repository = draft.source.repository
    demo = card.origin == "synthetic_demo"
    summary = "".join(f"<li>{escape(claim.text)}</li>" for claim in draft.summary)
    questions = "".join(f"<li>{escape(item)}</li>" for item in draft.clarification_questions)
    limitations = "".join(f"<li>{escape(item)}</li>" for item in draft.limitations)
    evidence = "".join(
        f"<li>{escape(claim.report_locator)}"
        + "".join(f" · {escape(ref.path)} ({escape(ref.locator)})" for ref in claim.evidence)
        + "</li>"
        for claim in draft.summary
    )
    source_link = (
        ""
        if demo
        else (
            f'<a href="https://github.com/{escape(repository)}/tree/{draft.source.commit_sha}">'
            "View inspected source</a>"
        )
    )
    destination = (
        f"<p>Proposed case-study destination: <code>{escape(layout.case_study_path)}</code></p>"
        if layout.case_study_path
        else "<p>Case-study destination awaiting integration.</p>"
    )
    # The route is metadata for future integration; previews never serve an unbundled reader.
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(repository)} · Gallery card preview</title>"
        '<link rel="stylesheet" href="assets/styles.css"></head><body>'
        '<a class="skip" href="#main">Skip to card</a><main id="main">'
        '<p class="notice">Unpublished · '
        + ("Synthetic demo · No approvals" if demo else "Reviewed content · Design awaiting review")
        + "</p>"
        f'<article class="card" data-composition="{layout.composition}">'
        '<div class="art"><img src="assets/title.svg" alt=""></div><div class="content">'
        f"<h1>{escape(repository.split('/', 1)[1])}</h1><p>{escape(repository)}</p>"
        f'<ul class="summary">{summary}</ul>'
        "<p>Category: awaiting clarification. Technology indicators are included only "
        "where stated in the reviewed summary.</p>"
        f"{destination}{source_link}</div></article>"
        "<details><summary>Evidence and content qualifications</summary>"
        f"<h2>Summary evidence</h2><ul>{evidence}</ul>"
        f"<h2>Open questions</h2><ul>{questions}</ul>"
        f"<h2>Limitations</h2><ul>{limitations}</ul></details>"
        '<p class="notice">Provisional styling. Content review does not approve design or '
        "publication. This package updates no case-study files.</p></main></body></html>"
    ).encode()


def _payloads(card, layout):
    title = "\n".join(textwrap.wrap(card.draft.source.repository.split("/", 1)[1], width=18))
    return {
        "index.html": render_card(card, layout),
        "assets/styles.css": files("portfolio_agent").joinpath("page_assets/card.css").read_bytes(),
        "assets/title.svg": pixel_title_svg(title, WorldPalette()),
        "card.json": card.model_dump_json(indent=2).encode(),
        "layout.json": layout.model_dump_json(indent=2).encode(),
        "README.txt": (
            b"Independent unpublished gallery card. Styling is provisional.\n"
            b"Content approval does not authorize design or publication.\n"
            b"Edit a copy of layout.json and rebuild into a new directory.\n"
            b"Case-study routes are proposed integration metadata, not bundled pages.\n"
            b"Existing directories and manual edits are never overwritten.\n"
            b"Verification checks consistency, not authenticity or approval.\n"
        ),
    }


def _write_card(card, layout, output, **art_options):
    from .card_packages import CollectibleLayout, write_collectible

    if layout is None or isinstance(layout, CollectibleLayout):
        return write_collectible(card, layout or CollectibleLayout(), output, **art_options)
    if any(art_options.values()):
        raise PageError("card_artwork_requires_current_layout")
    payloads = _payloads(card, layout)
    manifest = CardManifest(
        origin=card.origin,
        generation_task_id=card.generation_task_id,
        approved_draft_sha256=card.approved_draft_sha256,
        files=tuple(
            PreviewFile(path=path, size=len(data), sha256=hashlib.sha256(data).hexdigest())
            for path, data in payloads.items()
        ),
    )
    payloads["manifest.json"] = manifest.model_dump_json(indent=2).encode()
    if sum(map(len, payloads.values())) > MAX_PACKAGE_BYTES:
        raise PageError("card_package_too_large")
    output = output.absolute()
    if any(
        p.casefold() in {"..", ".git", ".codex", ".agents", ".ssh", ".aws"} for p in output.parts
    ):
        raise PageError("preview_unsafe_path")
    _safe_directory(output.parent, create=True)
    try:
        output.mkdir()
    except FileExistsError:
        raise PageError("preview_output_exists") from None
    try:
        for name, data in payloads.items():
            target = output / name
            target.parent.mkdir(exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
    except OSError:
        raise PageError("preview_write_failed") from None
    return {
        "output": str(output),
        "status": manifest.status,
        "origin": card.origin,
        "generation_task_id": card.generation_task_id,
        "approved_draft_sha256": card.approved_draft_sha256,
        "publication_authorized": False,
    }


def build_card(task_id, config, database, artifacts, output, layout=None, **art_options):
    task = GenerationJobs(config, database, artifacts).task(task_id)
    if (
        task.generation_job is None
        or task.state != TaskState.COMPLETED
        or not task.reviewed_draft_sha256
    ):
        raise PageError("card_requires_completed_content_review")
    if "card" not in task.generation_job.targets:
        raise PageError("card_out_of_scope")
    wrapper = read_draft(task, database, artifacts)
    match = DRAFT_POINTER.fullmatch(task.outputs.get("0:generate", ""))
    if match is None or match[1] != task.reviewed_draft_sha256:
        raise PageError("card_content_approval_mismatch")
    return _write_card(
        GalleryCard(
            generation_task_id=task.id, approved_draft_sha256=match[1], draft=wrapper.draft
        ),
        layout,
        output,
        **art_options,
    )


def build_card_demo(output, example="python_cli", layout=None, **art_options):
    from .benchmarks import fixture
    from .config import GenerationConfig
    from .generation import generate_preview

    report, source, _, _ = fixture(example)
    source = source.model_copy(update={"targets": ("card",)})
    draft = generate_preview(report, source, GenerationConfig())
    return _write_card(
        GalleryCard(origin="synthetic_demo", draft=draft), layout, output, **art_options
    )


def read_card(directory):
    directory = directory.absolute()
    _safe_directory(directory)
    try:
        raw = _bounded_file(directory / "manifest.json", 65536)
        value = json.loads(raw, object_pairs_hook=json_object)
        if isinstance(value, dict) and value.get("contract") == "gallery-card-preview-v2":
            from .card_packages import read_collectible

            return read_collectible(directory)
        if not isinstance(value, dict) or type(value.get("schema_version")) is not int:
            raise PageError("card_invalid_manifest")
        manifest = CardManifest.model_validate(value)
        paths = [item.path for item in manifest.files]
        if len(set(paths)) != len(paths) or set(paths) != set(CARD_FILES):
            raise PageError("card_invalid_manifest")
        _safe_directory(directory / "assets")
        payloads, total = {"manifest.json": raw}, len(raw)
        for item in manifest.files:
            data = _bounded_file(directory / item.path, MAX_PACKAGE_BYTES)
            total += len(data)
            if total > MAX_PACKAGE_BYTES:
                raise PageError("card_package_too_large")
            if len(data) != item.size or hashlib.sha256(data).hexdigest() != item.sha256:
                raise PageError("card_integrity_mismatch")
            payloads[item.path] = data
        card = GalleryCard.model_validate(
            json.loads(payloads["card.json"], object_pairs_hook=json_object)
        )
        layout = CardLayout.model_validate(
            json.loads(payloads["layout.json"], object_pairs_hook=json_object)
        )
        if (card.origin, card.generation_task_id, card.approved_draft_sha256) != (
            manifest.origin,
            manifest.generation_task_id,
            manifest.approved_draft_sha256,
        ):
            raise PageError("card_provenance_mismatch")
        if _payloads(card, layout) != {k: v for k, v in payloads.items() if k != "manifest.json"}:
            raise PageError("card_renderer_mismatch")
        return manifest, payloads
    except (OSError, ValueError, RecursionError):
        raise PageError("card_invalid_package") from None


def card_server(directory, port=8770):
    return snapshot_server(read_card(directory)[1], port, csp=SCENE_CSP)


def serve_card(directory, port=8770):
    with card_server(directory, port) as server:
        print(
            json.dumps(
                {"url": f"http://127.0.0.1:{server.server_port}/", "publication_authorized": False}
            ),
            flush=True,
        )
        server.serve_forever(poll_interval=0.2)
