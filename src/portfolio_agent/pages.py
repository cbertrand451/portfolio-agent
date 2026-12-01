"""Deterministic, unpublished case-study packages from approved generation artifacts."""

import hashlib
import html
import json
import re
import stat
from importlib.resources import files
from typing import Literal
from urllib.parse import quote

from pydantic import Field, ValidationError, field_validator, model_validator

from .analysis import AnalysisError, Candidate, LocalAnalyzer, _linked
from .content_models import ContentDraft, Digest
from .evidence import Record, json_object
from .generation_jobs import DRAFT_POINTER, GenerationJobs, read_draft
from .models import TaskState
from .page_context import CONTEXT_TITLES, AuthorContext, draft_content_digest

COMPONENTS = (
    "summary",
    "overview",
    "technical_stack",
    "structure",
    "evidence",
    "questions",
    "limitations",
)
PACKAGE_FILES = ("index.html", "assets/styles.css", "page.json", "layout.json", "README.txt")
MAX_PACKAGE_BYTES = 1024 * 1024
CSP = "default-src 'none'; style-src 'self'; base-uri 'none'; form-action 'none'; object-src 'none'"


class PageError(Exception):
    """Fixed safe preview/build failure codes."""


class PageLayout(Record):
    contract: Literal["case-study-layout-v1"] = "case-study-layout-v1"
    order: tuple[
        Literal[
            "summary",
            "overview",
            "technical_stack",
            "structure",
            "evidence",
            "questions",
            "limitations",
        ],
        ...,
    ] = COMPONENTS
    density: Literal["comfortable", "compact"] = "comfortable"

    @field_validator("order")
    @classmethod
    def complete_components(cls, value):
        if len(value) != len(COMPONENTS) or set(value) != set(COMPONENTS):
            raise ValueError("layout must preserve every content/review component")
        return value


class LegacyCaseStudyPage(Record):
    schema_version: Literal[1] = 1
    contract: Literal["case-study-page-v1"] = "case-study-page-v1"
    origin: Literal["approved_generation", "synthetic_demo"] = "approved_generation"
    generation_task_id: str | None = Field(default=None, min_length=1, max_length=200)
    approved_draft_sha256: Digest | None = None
    draft: ContentDraft

    @model_validator(mode="after")
    def approved_source_scope(self):
        if "case_study" not in self.draft.source.targets:
            raise ValueError("case study target required")
        if self.origin == "synthetic_demo":
            if (
                self.generation_task_id is not None
                or self.approved_draft_sha256 is not None
                or self.draft.source.kind != "analysis_file"
            ):
                raise ValueError("demo cannot claim approval")
        elif (
            self.draft.source.kind != "approved_task"
            or self.draft.source.commit_sha is None
            or self.generation_task_id is None
            or self.approved_draft_sha256 is None
        ):
            raise ValueError("case study requires an approved-task source and target")
        return self


class CaseStudyPage(LegacyCaseStudyPage):
    schema_version: Literal[2] = 2
    contract: Literal["case-study-page-v2"] = "case-study-page-v2"
    author_context: AuthorContext | None = None

    @model_validator(mode="after")
    def context_identity(self):
        if self.author_context is not None and not self.author_context.matches(self.draft):
            raise ValueError("author context does not match the draft")
        return self


class PreviewFile(Record):
    path: str
    sha256: Digest
    size: int = Field(gt=0, le=MAX_PACKAGE_BYTES, strict=True)


class LegacyPreviewManifest(Record):
    schema_version: Literal[1] = 1
    contract: Literal["case-study-preview-v1"] = "case-study-preview-v1"
    status: Literal["unreviewed_design_preview"] = "unreviewed_design_preview"
    origin: Literal["approved_generation", "synthetic_demo"]
    generation_task_id: str | None = Field(default=None, min_length=1, max_length=200)
    approved_draft_sha256: Digest | None = None
    layout_contract: Literal["case-study-layout-v1"] = "case-study-layout-v1"
    renderer_contract: Literal["case-study-html-v1"] = "case-study-html-v1"
    files: tuple[PreviewFile, ...] = Field(
        min_length=len(PACKAGE_FILES), max_length=len(PACKAGE_FILES)
    )


class PreviewManifest(LegacyPreviewManifest):
    schema_version: Literal[2] = 2
    contract: Literal["case-study-preview-v2"] = "case-study-preview-v2"
    renderer_contract: Literal["case-study-html-v2"] = "case-study-html-v2"
    author_context_sha256: Digest | None = None
    author_context_review: Literal["absent", "awaiting_review"] = "absent"


def _context_digest(context):
    return hashlib.sha256(context.model_dump_json().encode()).hexdigest() if context else None


def _escape(value):
    return html.escape(str(value), quote=True)


def _source_url(page, path=None, locator=None):
    if page.origin == "synthetic_demo":
        return None
    source = page.draft.source
    url = f"https://github.com/{source.repository}/tree/{source.commit_sha}"
    if path is not None:
        url = f"https://github.com/{source.repository}/blob/{source.commit_sha}/"
        url += quote(path, safe="/")
        match = re.fullmatch(r"line:([1-9][0-9]{0,6})", locator or "")
        if match:
            url += f"#L{match[1]}"
    return url


def _source_link(page, label, path=None, locator=None):
    url = _source_url(page, path, locator)
    if url is None:
        return f'<span class="source-path">{_escape(label)}</span>'
    return f'<a href="{_escape(url)}">{_escape(label)}</a>'


def _claims(draft):
    return [*draft.summary, *(claim for section in draft.sections for claim in section.claims)]


def _fact_card(page, claim):
    references = "".join(
        _source_link(page, f"{ref.path} · {ref.locator}", ref.path, ref.locator)
        for ref in claim.evidence
    )
    return (
        '<li class="fact-card">'
        f'<p>{_escape(claim.text)}</p><div class="source-links">{references}</div></li>'
    )


def _project_blocks(page, key, claims):
    """Compose only selected reviewed claims; never infer behavior from syntax."""
    if key == "technical_stack":
        groups = (
            ("Declared dependencies", r"dependencies\[[0-9]+\]"),
            ("Declared entry points", r"entry_points\[[0-9]+\]"),
        )
        return "".join(
            f'<div class="fact-group"><h3>{title}</h3><ul class="fact-grid">'
            + "".join(_fact_card(page, claim) for claim in selected)
            + "</ul></div>"
            for title, pattern in groups
            if (selected := [c for c in claims if re.fullmatch(pattern, c.report_locator)])
        )
    if key == "structure":
        paths = sorted({ref.path for claim in claims for ref in claim.evidence})
        if not paths:
            return ""
        cards = []
        for path in paths:
            selected = [c for c in claims if any(ref.path == path for ref in c.evidence)]
            cards.append(
                '<li class="file-card"><h3>'
                f"{_source_link(page, path, path)}</h3><ul>"
                + "".join(f"<li>{_escape(c.text)}</li>" for c in selected)
                + "</ul></li>"
            )
        return (
            '<p class="block-qualification">Grouped by cited file. This is a static source '
            "walkthrough, not a verified architecture or runtime flow.</p>"
            f'<ul class="file-walkthrough">{"".join(cards)}</ul>'
        )
    return ""


def _author_context_section(page):
    if page.author_context is None:
        return ""
    facts = {c.fact_id: c for c in _claims(page.draft)}
    notes = []
    for note in page.author_context.notes:
        supporting = "".join(
            f"<li>{_escape(facts[key].text)}</li>" for key in note.supporting_fact_ids
        )
        refs = (
            "<details><summary>Referenced facts (do not validate this interpretation)</summary>"
            f"<ul>{supporting}</ul></details>"
            if supporting
            else '<p class="context-status">No supporting facts supplied.</p>'
        )
        notes.append(
            '<article class="author-note">'
            f"<h3>{CONTEXT_TITLES[note.field]}</h3>"
            f'<p class="author-text">{_escape(note.text)}</p>{refs}</article>'
        )
    return (
        '<div class="author-context"><h3>Author context · Awaiting content review</h3>'
        "<p>These are human-provided statements, not approved source facts. Referenced "
        "facts do not independently verify purpose, behavior or results. The questions "
        "below remain unresolved in the reviewed draft.</p>" + "".join(notes) + "</div>"
    )


def _fact_section(page, key, title, claims):
    if not claims:
        return ""
    blocks = _project_blocks(page, key, claims)
    text = (
        '<p class="section-copy">' + _escape(" ".join(claim.text for claim in claims)) + "</p>"
        if not blocks
        else blocks
    )
    rows = []
    for claim in claims:
        evidence = (
            "".join(
                _source_link(page, f"{ref.path} · {ref.locator}", ref.path, ref.locator)
                for ref in claim.evidence
            )
            or f"<span>{_escape(claim.report_locator)} · bounded inventory</span>"
        )
        rows.append(
            f'<li><span class="fact-label">{_escape(claim.text)}</span>'
            f'<div class="source-links">{evidence}</div></li>'
        )
    return (
        f'<section class="content-section" id="{key}" aria-labelledby="{key}-title">'
        f'<h2 id="{key}-title">{_escape(title)}</h2>{text}'
        f'<details class="fact-details"><summary>Inspect supporting facts ({len(claims)})</summary>'
        f'<ul class="fact-list">{"".join(rows)}</ul></details></section>'
    )


def _evidence_section(page):
    source_note = (
        "Source links point to the analyzed commit."
        if page.origin == "approved_generation"
        else "Paths below illustrate bundled fixture evidence; they are not live source links."
    )
    refs = sorted({(r.path, r.locator, r.sha256) for c in _claims(page.draft) for r in c.evidence})
    rows = (
        "".join(
            '<li class="evidence-row"><div>'
            f"{_source_link(page, path, path, locator)}"
            f'<span class="evidence-locator">{_escape(locator)}</span></div>'
            f"<details><summary>File fingerprint</summary><code>{digest}</code></details></li>"
            for path, locator, digest in refs
        )
        or "<li>Claims reference the bounded analysis inventory; "
        "no file-level citations were selected.</li>"
    )
    return (
        '<section class="content-section" id="evidence" aria-labelledby="evidence-title">'
        '<h2 id="evidence-title">Evidence trail</h2>'
        f"<p>{source_note} Declarations describe inspected evidence; "
        "they do not establish runtime behavior.</p>"
        f'<ul class="evidence-list">{rows}</ul></section>'
    )


def render_page(page: CaseStudyPage, layout: PageLayout):
    draft = page.draft
    titles = {
        "summary": "Project overview",
        **{section.key: section.title for section in draft.sections},
    }
    titles.update(
        evidence="Evidence trail", questions="Open questions", limitations="Reading this draft"
    )
    groups = {
        "summary": draft.summary,
        **{section.key: section.claims for section in draft.sections},
    }
    components = {
        key: _fact_section(page, key, titles[key], claims) for key, claims in groups.items()
    }
    components["evidence"] = _evidence_section(page)
    questions = "".join(f"<li>{_escape(q)}</li>" for q in draft.clarification_questions)
    components["questions"] = (
        '<section class="content-section question-section" id="questions" '
        'aria-labelledby="questions-title">'
        '<span class="eyebrow">Human context needed</span>'
        '<h2 id="questions-title">Open questions</h2>'
        f"{_author_context_section(page)}"
        "<p>These details are not established by repository inspection and need clarification.</p>"
        f'<ul class="question-list">{questions}</ul></section>'
    )
    limitations = "".join(f"<li>{_escape(text)}</li>" for text in draft.limitations)
    components["limitations"] = (
        '<section class="content-section limitations" id="limitations" '
        'aria-labelledby="limitations-title">'
        '<h2 id="limitations-title">Reading this draft</h2>'
        f"<ul>{limitations}</ul><p>Content review is recorded separately from this layout preview. "
        "This package has no design approval or publication authorization.</p></section>"
    )
    active = [key for key in layout.order if components.get(key)]
    navigation = "".join(f'<a href="#{key}">{_escape(titles[key])}</a>' for key in active)
    body = "".join(components[key] for key in active)
    repository = draft.source.repository
    owner, name = repository.split("/", 1)
    engine = draft.provider.model or draft.provider.name
    commit = draft.source.commit_sha
    reviewed = page.origin == "approved_generation"
    review_label = (
        "Reviewed content · Design review pending" if reviewed else "Synthetic demo · No approvals"
    )
    if page.author_context is not None:
        review_label = (
            "Reviewed source facts · Author context awaiting review"
            if reviewed
            else "Synthetic demo · Author context unreviewed"
        )
    source_action = (
        f'<a class="source-button" href="{_escape(_source_url(page))}">View analyzed source</a>'
        if reviewed
        else '<p class="source-unavailable">Illustrative fixture · No live source links</p>'
    )
    provenance = (
        f"<div><dt>Reviewed draft</dt><dd><code>{page.approved_draft_sha256}</code></dd></div>"
        f"<div><dt>Generation task</dt><dd>"
        f"<code>{_escape(page.generation_task_id)}</code></dd></div>"
        if reviewed
        else "<div><dt>Fixture</dt><dd>Bundled synthetic example. "
        "This is not a reviewed repository record.</dd></div>"
    )
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<meta http-equiv="Content-Security-Policy" content="{_escape(CSP)}">
<title>{_escape(name)} · Case-study preview</title>
<link rel="stylesheet" href="assets/styles.css"></head>
<body data-density="{_escape(layout.density)}">
<a class="skip-link" href="#main">Skip to content</a>
<div class="preview-bar"><span>Layout preview</span>
<span>{review_label}</span></div>
<div class="page-shell"><aside class="sidebar" aria-label="Case-study navigation">
<a class="project-mark" href="#main">Project notes<span>{_escape(owner)}</span></a>
<nav aria-label="On this page">{navigation}</nav>
<p class="sidebar-note">A bounded view of repository evidence.<br>
No code was executed to produce the analysis.</p>
</aside><main id="main" tabindex="-1"><header class="repo-hero">
<p class="eyebrow">Technical case study / {_escape(owner)}</p><h1>{_escape(name)}</h1>
<p class="hero-description">A source-backed look at the project’s declared stack
and static structure.</p>
{source_action}
<dl class="project-meta"><div><dt>Content</dt>
<dd>{"Reviewed source facts" if reviewed else "Illustrative"}</dd></div>
<div><dt>Source commit</dt><dd>
<code>{_escape(commit[:12] if commit else "Not applicable")}</code></dd></div>
<div><dt>Supported facts</dt><dd>{len(_claims(draft))}</dd></div></dl></header>
{body}<footer class="page-footer"><p>{_escape(repository)} · Unpublished case-study preview</p>
<dl><div><dt>Content engine</dt><dd>{_escape(engine)}</dd></div>
{provenance}</dl>
</footer></main></div></body></html>'''.encode()


def _safe_directory(path, *, create=False):
    for part in [*reversed(path.parents), path]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            if not create:
                raise PageError("preview_path_unavailable") from None
            part.mkdir()
            info = part.lstat()
        if _linked(info) or not stat.S_ISDIR(info.st_mode):
            raise PageError("preview_unsafe_path")


def _bounded_file(path, maximum):
    before = path.lstat()
    if _linked(before) or not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
        raise PageError("preview_invalid_file")
    try:
        return LocalAnalyzer()._read(path.parent.resolve(), Candidate(path.name, before))
    except AnalysisError:
        raise PageError("preview_file_changed") from None


def load_layout(path):
    try:
        _safe_directory(path.absolute().parent)
        value = json.loads(
            _bounded_file(path, 16384).decode("utf-8-sig"), object_pairs_hook=json_object
        )
        return PageLayout.model_validate(value)
    except (OSError, ValueError, RecursionError):
        raise PageError("preview_invalid_layout") from None


def load_context(path):
    try:
        _safe_directory(path.absolute().parent)
        value = json.loads(
            _bounded_file(path, 65536).decode("utf-8-sig"), object_pairs_hook=json_object
        )
        return AuthorContext.model_validate(value)
    except (OSError, ValueError, RecursionError):
        raise PageError("preview_invalid_author_context") from None


def context_template(directory):
    _, payloads = read_package(directory)
    value = json.loads(payloads["page.json"])
    model = LegacyCaseStudyPage if value["schema_version"] == 1 else CaseStudyPage
    draft = model.model_validate(value).draft
    return {
        "contract": "case-study-author-context-v1",
        "repository": draft.source.repository,
        "report_sha256": draft.source.report_sha256,
        "draft_request_sha256": draft.request_sha256,
        "draft_content_sha256": draft_content_digest(draft),
        "notes": [{"field": "purpose", "text": "", "supporting_fact_ids": []}],
    }


def build_case_study(task_id, config, database, artifacts, output, layout=None, context=None):
    task = GenerationJobs(config, database, artifacts).task(task_id)
    if (
        task.generation_job is None
        or task.state != TaskState.COMPLETED
        or task.reviewed_draft_sha256 is None
    ):
        raise PageError("preview_requires_completed_content_review")
    if "case_study" not in task.generation_job.targets:
        raise PageError("preview_case_study_out_of_scope")
    wrapper = read_draft(task, database, artifacts)
    digest = DRAFT_POINTER.fullmatch(task.outputs["0:generate"])[1]
    if digest != task.reviewed_draft_sha256:
        raise PageError("preview_content_approval_mismatch")
    page = CaseStudyPage(
        generation_task_id=task.id,
        approved_draft_sha256=digest,
        draft=wrapper.draft,
        author_context=context,
    )
    return _write_package(page, layout or PageLayout(), output)


def demo_page(example="python_cli"):
    from .benchmarks import fixture
    from .config import GenerationConfig
    from .generation import generate_preview

    report, source, _, _ = fixture(example)
    draft = generate_preview(report, source, GenerationConfig())
    return CaseStudyPage(origin="synthetic_demo", draft=draft)


def build_demo(output, example="python_cli", layout=None, context=None):
    page = demo_page(example)
    if context is not None:
        page = CaseStudyPage(**{**page.model_dump(), "author_context": context})
    return _write_package(page, layout or PageLayout(), output)


def _write_package(page, layout, output):
    payloads = {
        "index.html": render_page(page, layout),
        "assets/styles.css": files("portfolio_agent")
        .joinpath("page_assets/reader.css")
        .read_bytes(),
        "page.json": page.model_dump_json(indent=2).encode(),
        "layout.json": layout.model_dump_json(indent=2).encode(),
        "README.txt": (
            b"Unpublished design preview. Content review does not authorize publication.\n"
            b"index.html and assets/styles.css are editable static source.\n"
            b"Edit a copy of layout.json, then rebuild into a new directory.\n"
            b"Existing directories are never replaced. Manual edits invalidate the manifest.\n"
            b"verify-case-study PATH checks file consistency, not authenticity.\n"
            b"preview-case-study PATH serves a verified snapshot on loopback.\n"
        ),
    }
    manifest = PreviewManifest(
        origin=page.origin,
        generation_task_id=page.generation_task_id,
        approved_draft_sha256=page.approved_draft_sha256,
        author_context_sha256=_context_digest(page.author_context),
        author_context_review="awaiting_review" if page.author_context else "absent",
        files=tuple(
            PreviewFile(path=path, size=len(value), sha256=hashlib.sha256(value).hexdigest())
            for path, value in payloads.items()
        ),
    )
    payloads["manifest.json"] = manifest.model_dump_json(indent=2).encode()
    if sum(map(len, payloads.values())) > MAX_PACKAGE_BYTES:
        raise PageError("preview_package_too_large")
    output = output.absolute()
    if any(
        part.casefold() in {"..", ".git", ".codex", ".agents", ".ssh", ".aws"}
        for part in output.parts
    ):
        raise PageError("preview_unsafe_path")
    try:
        _safe_directory(output.parent, create=True)
        output.mkdir()  # Exclusive creation; never replace a user's existing work.
    except FileExistsError:
        raise PageError("preview_output_exists") from None
    try:
        for path, value in payloads.items():
            target = output / path
            if path.startswith("assets/"):
                target.parent.mkdir(exist_ok=True)
            with target.open("xb") as stream:
                stream.write(value)
    except OSError:
        # Manifest is last: partial output cannot be mistaken for a complete preview.
        raise PageError("preview_write_failed") from None
    return {
        "status": manifest.status,
        "output": str(output),
        "origin": page.origin,
        "generation_task_id": page.generation_task_id,
        "approved_draft_sha256": page.approved_draft_sha256,
        "files": list(payloads),
        "publication_authorized": False,
        "author_context_review": manifest.author_context_review,
    }


def read_package(directory):
    directory = directory.absolute()
    _safe_directory(directory)
    try:
        raw = _bounded_file(directory / "manifest.json", 16384)
        value = json.loads(raw, object_pairs_hook=json_object)
        if not isinstance(value, dict):
            raise PageError("preview_invalid_manifest")
        version = value.get("schema_version")
        if type(version) is not int:
            raise PageError("preview_invalid_manifest")
        model = {1: LegacyPreviewManifest, 2: PreviewManifest}.get(version)
        if model is None:
            raise PageError("preview_invalid_manifest")
        manifest = model.model_validate(value)
        paths = [item.path for item in manifest.files]
        if len(paths) != len(set(paths)) or set(paths) != set(PACKAGE_FILES):
            raise PageError("preview_invalid_manifest")
        payloads, total = {"manifest.json": raw}, len(raw)
        _safe_directory(directory / "assets")
        for item in manifest.files:
            value = _bounded_file(directory / item.path, MAX_PACKAGE_BYTES)
            if len(value) != item.size or hashlib.sha256(value).hexdigest() != item.sha256:
                raise PageError("preview_integrity_mismatch")
            total += len(value)
            if total > MAX_PACKAGE_BYTES:
                raise PageError("preview_package_too_large")
            payloads[item.path] = value
        page_model = LegacyCaseStudyPage if manifest.schema_version == 1 else CaseStudyPage
        page = page_model.model_validate_json(payloads["page.json"])
        PageLayout.model_validate_json(payloads["layout.json"])
        if (
            page.generation_task_id != manifest.generation_task_id
            or page.approved_draft_sha256 != manifest.approved_draft_sha256
            or page.origin != manifest.origin
        ):
            raise PageError("preview_provenance_mismatch")
        if manifest.schema_version == 2 and (
            manifest.author_context_sha256 != _context_digest(page.author_context)
            or manifest.author_context_review
            != ("awaiting_review" if page.author_context else "absent")
        ):
            raise PageError("preview_author_context_mismatch")
        return manifest, payloads
    except (OSError, ValueError, ValidationError, RecursionError):
        raise PageError("preview_invalid_package") from None
