import hashlib
import http.client
import json
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from threading import Thread

import pytest
from pydantic import ValidationError
from test_analysis_jobs import PinnedAPI
from test_checkpoints import ArtifactAPI
from test_database import MemorySnapshots

from portfolio_agent.artifacts import GitHubArtifactStore, LocalArtifactStore
from portfolio_agent.checkpoints import Checkpoints
from portfolio_agent.cli import main
from portfolio_agent.config import AgentConfig, SharedStateConfig
from portfolio_agent.database import LocalDatabase, SharedDatabase
from portfolio_agent.execution import BoundedRunner
from portfolio_agent.generation_jobs import GenerationJobs
from portfolio_agent.jobs import AnalysisJobs
from portfolio_agent.models import TaskState
from portfolio_agent.page_context import AuthorContext, draft_content_digest
from portfolio_agent.pages import (
    COMPONENTS,
    CaseStudyPage,
    PageError,
    PageLayout,
    build_case_study,
    build_demo,
    context_template,
    demo_page,
    load_context,
    load_layout,
    read_package,
    render_page,
)
from portfolio_agent.preview_server import preview_server
from portfolio_agent.scheduler import Scheduler
from portfolio_agent.store import SQLiteStateStore


class Markup(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags, self.links, self.ids, self.assets = [], [], [], []
        self.events = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append(tag)
        self.events.extend(key for key in attrs if key.startswith("on"))
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a":
            self.links.append(attrs.get("href"))
        if tag == "link":
            self.assets.append(attrs.get("href"))


@pytest.fixture(autouse=True)
def isolated_logging(monkeypatch):
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])


@pytest.mark.parametrize("example", ["python_cli", "node_service", "injection_notebook"])
def test_demo_is_explicit_offline_static_and_project_specific(tmp_path, example):
    output = tmp_path / "preview"
    result = build_demo(output, example)
    assert result["origin"] == "synthetic_demo" and not result["publication_authorized"]
    manifest, payloads = read_package(output)
    assert manifest.generation_task_id is None and manifest.approved_draft_sha256 is None
    text = payloads["index.html"].decode()
    markup = Markup(text)
    assert "Synthetic demo" in text and "No approvals" in text
    assert "<dd>Illustrative</dd>" in text and "<dd>Reviewed</dd>" not in text
    assert markup.tags.count("h1") == 1 and "main" in markup.tags and "nav" in markup.tags
    assert len(markup.ids) == len(set(markup.ids))
    assert all(href.startswith("#") and href[1:] in markup.ids for href in markup.links)
    assert markup.assets == ["assets/styles.css"] and not markup.events
    assert "script" not in markup.tags and "iframe" not in markup.tags
    assert "questions" in markup.ids and "limitations" in markup.ids
    assert ("technical_stack" in markup.ids) == (example != "injection_notebook")
    assert b"BENCHMARK_INJECTION_MARKER" not in payloads["index.html"]
    assert "@media (max-width: 650px)" in payloads["assets/styles.css"].decode()


def test_layout_is_editable_but_cannot_hide_qualifications(tmp_path):
    layout = PageLayout(order=tuple(reversed(COMPONENTS)), density="compact")
    path = tmp_path / "layout.json"
    path.write_text(layout.model_dump_json(), encoding="utf-8")
    assert load_layout(path) == layout
    output = tmp_path / "page"
    build_demo(output, layout=layout)
    _, payloads = read_package(output)
    assert b'data-density="compact"' in payloads["index.html"]
    assert payloads["index.html"].index(b'id="limitations"') < payloads["index.html"].index(
        b'id="summary"'
    )
    for order in (COMPONENTS[:-1], (*COMPONENTS, "summary")):
        with pytest.raises(ValidationError):
            PageLayout(order=order)
    path.write_text('{"density":"compact","density":"comfortable"}', encoding="utf-8")
    with pytest.raises(PageError, match="invalid_layout"):
        load_layout(path)


def test_untrusted_content_is_text_and_urls_are_encoded():
    page = demo_page()
    claim = page.draft.summary[0].model_copy(
        update={"text": '<img src=x onerror="alert(1)"> & proof'}
    )
    draft = page.draft.model_copy(update={"summary": (claim,)})
    text = render_page(page.model_copy(update={"draft": draft}), PageLayout()).decode()
    assert "&lt;img" in text and "&amp; proof" in text
    assert not Markup(text).events and "img" not in Markup(text).tags
    # Rendering an approved-source page derives links only from GitHub identity/commit.
    source = page.draft.source.model_copy(
        update={"kind": "approved_task", "task_id": "analysis", "commit_sha": "a" * 40}
    )
    approved = CaseStudyPage(
        generation_task_id="generation",
        approved_draft_sha256="b" * 64,
        draft=page.draft.model_copy(update={"source": source}),
    )
    text = render_page(approved, PageLayout()).decode()
    assert "https://github.com/benchmark/python_cli/tree/" + "a" * 40 in text
    assert all(href.startswith(("#", "https://github.com/")) for href in Markup(text).links)


def test_existing_output_and_protected_paths_are_never_modified(tmp_path):
    output = tmp_path / "manual"
    output.mkdir()
    original = output / "index.html"
    original.write_text("manual work", encoding="utf-8")
    with pytest.raises(PageError, match="output_exists"):
        build_demo(output)
    assert original.read_text() == "manual work" and list(output.iterdir()) == [original]
    for target in (tmp_path / ".GIT" / "preview", tmp_path / ".." / "escape"):
        with pytest.raises(PageError, match="unsafe_path"):
            build_demo(target)


def test_modified_missing_and_traversal_manifests_are_rejected(tmp_path):
    output = tmp_path / "preview"
    build_demo(output)
    original = (output / "index.html").read_bytes()
    (output / "index.html").write_bytes(original + b"manual edit")
    with pytest.raises(PageError, match="integrity_mismatch"):
        read_package(output)
    (output / "index.html").write_bytes(original)
    manifest = json.loads((output / "manifest.json").read_text())
    manifest["files"][0]["path"] = "../../outside"
    (output / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(PageError, match="invalid_manifest"):
        read_package(output)
    (output / "manifest.json").unlink()
    with pytest.raises(PageError, match="invalid_package"):
        read_package(output)


def test_partial_write_never_produces_a_complete_manifest(tmp_path, monkeypatch):
    output = tmp_path / "partial"
    original = Path.open

    def failing(path, *args, **kwargs):
        if path.name == "layout.json" and args and args[0] == "xb":
            raise OSError("SECRET diagnostics")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", failing)
    with pytest.raises(PageError, match="^preview_write_failed$"):
        build_demo(output)
    assert not (output / "manifest.json").exists()


def test_preview_serves_an_immutable_allowlist_with_security_headers(tmp_path):
    output = tmp_path / "preview"
    build_demo(output)
    snapshot = (output / "index.html").read_bytes()
    with preview_server(output, 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            (output / "index.html").write_text("changed on disk")
            for path, status in (
                ("/", 200),
                ("/assets/styles.css", 200),
                ("/../secret", 404),
                ("/%2e%2e/secret", 404),
            ):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
                connection.request("GET", path)
                response = connection.getresponse()
                assert response.status == status
                assert response.getheader("X-Content-Type-Options") == "nosniff"
                assert response.getheader("X-Frame-Options") == "DENY"
                assert "default-src 'none'" in response.getheader("Content-Security-Policy")
                body = response.read()
                if path == "/":
                    assert body == snapshot
                connection.close()
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
            connection.request("GET", "/", headers={"Host": "untrusted.example"})
            assert connection.getresponse().status == 403
            connection.close()
        finally:
            server.shutdown()
            thread.join(timeout=2)


def test_demo_cli_uses_no_state_or_network(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "portfolio_agent.cli.GitHubClient.from_environment", lambda **kwargs: pytest.fail("network")
    )
    assert main(["case-study-demo", "--output", "preview"]) == 0
    assert json.loads(capsys.readouterr().out)["publication_authorized"] is False
    assert main(["verify-case-study", "preview"]) == 0
    assert json.loads(capsys.readouterr().out)["integrity_valid"] is True
    assert not AgentConfig().state_path.exists()
    with pytest.raises(SystemExit):
        main(["--shared", "case-study-demo", "--output", "bad"])
    assert not (tmp_path / "bad").exists()


@pytest.fixture(params=[False, True], ids=["local", "shared"])
def reviewed_source(tmp_path, request):
    config = AgentConfig(state_path=tmp_path / "state.sqlite3")
    backend = MemorySnapshots() if request.param else None
    database = SharedDatabase(backend) if backend else LocalDatabase(config.state_path)
    if backend:
        database.initialize(None, apply=True)
    scheduler = Scheduler(SQLiteStateStore(config.state_path, database=database), config)
    api = PinnedAPI()
    parent = AnalysisJobs(config, database, api).enqueue("owner/project", "source")
    artifacts = (
        GitHubArtifactStore(SharedStateConfig(repository="demo/state"), ArtifactAPI())
        if backend
        else LocalArtifactStore(tmp_path / "artifacts")
    )
    runner = BoundedRunner(scheduler, Checkpoints(config, database), artifacts, source_api=api)
    scheduler.decide(parent.id, "ready")
    runner.run()
    scheduler.decide(parent.id, "approve")
    runner.run()
    jobs = GenerationJobs(config, database, artifacts)
    return config, scheduler, runner, jobs, parent, backend


def test_build_requires_completed_review_and_keeps_state_readonly(
    reviewed_source, tmp_path, capsys
):
    config, scheduler, runner, jobs, parent, backend = reviewed_source
    task = jobs.enqueue(parent.id, "case-study", targets=("case_study",))
    output = tmp_path / "preview"
    with pytest.raises(PageError, match="completed_content_review"):
        build_case_study(task.id, config, jobs.database, jobs.artifacts, output)
    scheduler.decide(task.id, "ready")
    runner.run()
    review = jobs.report(task.id)
    with pytest.raises(PageError, match="completed_content_review"):
        build_case_study(task.id, config, jobs.database, jobs.artifacts, output)
    jobs.approve(task.id, review["draft_sha256"])
    with pytest.raises(PageError, match="completed_content_review"):
        build_case_study(task.id, config, jobs.database, jobs.artifacts, output)
    runner.run()
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    build_case_study(task.id, config, jobs.database, jobs.artifacts, output)
    manifest, payloads = read_package(output)
    assert manifest.origin == "approved_generation"
    assert manifest.approved_draft_sha256 == review["draft_sha256"]
    assert b"Reviewed content" in payloads["index.html"]
    assert scheduler.snapshot().model_dump_json() == before
    assert jobs.task(task.id).state == TaskState.COMPLETED
    if backend:
        assert backend.saves == saves
    else:
        capsys.readouterr()
        assert (
            main(
                [
                    "--state",
                    str(config.state_path),
                    "build-case-study",
                    task.id,
                    "--output",
                    str(tmp_path / "cli-preview"),
                ]
            )
            == 0
        )
        assert json.loads(capsys.readouterr().out)["publication_authorized"] is False


def test_card_only_review_cannot_widen_to_case_study(reviewed_source, tmp_path):
    config, scheduler, runner, jobs, parent, _ = reviewed_source
    task = jobs.enqueue(parent.id, "card", targets=("card",))
    scheduler.decide(task.id, "ready")
    runner.run()
    jobs.approve(task.id, jobs.report(task.id)["draft_sha256"])
    runner.run()
    with pytest.raises(PageError, match="out_of_scope"):
        build_case_study(task.id, config, jobs.database, jobs.artifacts, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def author_context(page, **updates):
    return AuthorContext.model_validate(
        {
            "repository": page.draft.source.repository,
            "report_sha256": page.draft.source.report_sha256,
            "draft_request_sha256": page.draft.request_sha256,
            "draft_content_sha256": draft_content_digest(page.draft),
            "notes": [
                {
                    "field": "purpose",
                    "text": 'My author statement <img src=x onerror="alert(1)">',
                    "supporting_fact_ids": [page.draft.summary[0].fact_id],
                },
                {"field": "performance_metrics", "text": "Results have not been measured."},
            ],
            **updates,
        }
    )


def test_richer_blocks_preserve_exact_selected_facts_and_no_runtime_claims(tmp_path):
    for example in ("python_cli", "node_service", "injection_notebook"):
        page = demo_page(example)
        build_demo(tmp_path / example, example)
        _, payloads = read_package(tmp_path / example)
        text = payloads["index.html"].decode()
        visible = unescape(text)
        for section in page.draft.sections:
            for claim in section.claims:
                assert claim.text in visible
        assert ('class="fact-grid"' in text) == (example != "injection_notebook")
        assert 'class="file-walkthrough"' in text
        assert "not a verified architecture or runtime flow" in text
    python = (tmp_path / "python_cli" / "index.html").read_text(encoding="utf-8")
    assert "Declared dependencies" in python and "Declared entry points" in python


def test_context_is_bound_escaped_unreviewed_and_does_not_remove_unknowns(tmp_path):
    page = demo_page()
    context = author_context(page)
    output = tmp_path / "context"
    result = build_demo(output, context=context)
    manifest, payloads = read_package(output)
    assert result["author_context_review"] == manifest.author_context_review == "awaiting_review"
    assert manifest.schema_version == 2 and manifest.renderer_contract == "case-study-html-v2"
    assert (
        manifest.author_context_sha256
        == hashlib.sha256(context.model_dump_json().encode()).hexdigest()
    )
    text = payloads["index.html"].decode()
    assert "Author context · Awaiting content review" in text
    assert "do not independently verify" in text
    assert "&lt;img" in text and not Markup(text).events and "img" not in Markup(text).tags
    assert all(question in unescape(text) for question in page.draft.clarification_questions)
    assert b'"draft_content_sha256"' in payloads["page.json"]


@pytest.mark.parametrize(
    "update",
    [
        {"repository": "different/project"},
        {"report_sha256": "0" * 64},
        {"draft_request_sha256": "0" * 64},
        {"draft_content_sha256": "0" * 64},
        {"notes": [{"field": "purpose", "text": "Text", "supporting_fact_ids": ["0" * 64]}]},
    ],
)
def test_context_rebinding_or_unknown_facts_fail_before_output(tmp_path, update):
    context = author_context(demo_page(), **update)
    with pytest.raises(ValidationError):
        build_demo(tmp_path / "bad", context=context)
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize(
    "notes",
    [
        [],
        [{"field": "purpose", "text": " "}],
        [{"field": "purpose", "text": "x\x1b[31m"}],
        [{"field": "purpose", "text": "x" * 2001}],
        [{"field": "invented_field", "text": "x"}],
        [{"field": "purpose", "text": "x", "review_state": "approved"}],
        [{"field": "purpose", "text": "x"}, {"field": "purpose", "text": "y"}],
        [{"field": "purpose", "text": "x", "supporting_fact_ids": ["a" * 64, "a" * 64]}],
    ],
)
def test_author_context_requires_bounded_unique_plain_statements(notes):
    with pytest.raises(ValidationError):
        author_context(demo_page(), notes=notes)


def test_context_file_cli_template_and_manifest_consistency(tmp_path, capsys):
    build_demo(tmp_path / "original")
    assert main(["case-study-context-template", str(tmp_path / "original")]) == 0
    template = json.loads(capsys.readouterr().out)
    with pytest.raises(ValidationError):
        AuthorContext.model_validate(template)  # Empty template text requires an answer.
    template["notes"][0]["text"] = "Author-provided purpose."
    context_path = tmp_path / "context.json"
    context_path.write_text(json.dumps(template), encoding="utf-8-sig")
    assert load_context(context_path).matches(demo_page().draft)
    output = tmp_path / "with-context"
    assert main(["case-study-demo", "--output", str(output), "--context", str(context_path)]) == 0
    capsys.readouterr()
    manifest = json.loads((output / "manifest.json").read_text())
    manifest["author_context_review"] = "absent"
    (output / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(PageError, match="author_context_mismatch"):
        read_package(output)
    context_path.write_text('{"notes":[],"notes":[]}', encoding="utf-8")
    with pytest.raises(PageError, match="invalid_author_context"):
        load_context(context_path)
    context_path.write_text("x" * 65537, encoding="utf-8")
    with pytest.raises(PageError, match="invalid_file"):
        load_context(context_path)


@pytest.mark.parametrize("version", [[], {}, True, "2", 99])
def test_invalid_package_version_has_a_safe_error(tmp_path, version):
    build_demo(tmp_path / "package")
    path = tmp_path / "package" / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["schema_version"] = version
    path.write_text(json.dumps(manifest))
    with pytest.raises(PageError, match="invalid_manifest"):
        read_package(path.parent)


def test_author_context_cannot_claim_approval():
    with pytest.raises(ValidationError):
        author_context(demo_page(), status="approved")


def test_legacy_phase7a_package_remains_readable(tmp_path):
    output = tmp_path / "legacy"
    build_demo(output)
    page = json.loads((output / "page.json").read_text())
    page.update(schema_version=1, contract="case-study-page-v1")
    del page["author_context"]
    page_bytes = json.dumps(page).encode()
    (output / "page.json").write_bytes(page_bytes)
    manifest = json.loads((output / "manifest.json").read_text())
    manifest.update(
        schema_version=1, contract="case-study-preview-v1", renderer_contract="case-study-html-v1"
    )
    del manifest["author_context_sha256"], manifest["author_context_review"]
    for item in manifest["files"]:
        if item["path"] == "page.json":
            item.update(size=len(page_bytes), sha256=hashlib.sha256(page_bytes).hexdigest())
    (output / "manifest.json").write_text(json.dumps(manifest))
    result, _ = read_package(output)
    assert result.schema_version == 1
    assert context_template(output)["draft_content_sha256"] == draft_content_digest(
        demo_page().draft
    )


def test_reviewed_source_context_never_inherits_approval(reviewed_source, tmp_path):
    config, scheduler, runner, jobs, parent, backend = reviewed_source
    task = jobs.enqueue(parent.id, "author-context", targets=("case_study",))
    scheduler.decide(task.id, "ready")
    runner.run()
    review = jobs.report(task.id)
    jobs.approve(task.id, review["draft_sha256"])
    runner.run()
    output = tmp_path / "base"
    build_case_study(task.id, config, jobs.database, jobs.artifacts, output)
    template = context_template(output)
    template["notes"][0]["text"] = "My project purpose requires editorial review."
    context = AuthorContext.model_validate(template)
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    result = build_case_study(
        task.id, config, jobs.database, jobs.artifacts, tmp_path / "context", context=context
    )
    assert result["approved_draft_sha256"] == review["draft_sha256"]
    assert result["author_context_review"] == "awaiting_review"
    assert scheduler.snapshot().model_dump_json() == before
    if backend:
        assert backend.saves == saves
    text = (tmp_path / "context" / "index.html").read_text(encoding="utf-8")
    assert "Reviewed source facts · Author context awaiting review" in text
    assert "My project purpose requires editorial review." in text
