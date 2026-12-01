import http.client
import json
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
from portfolio_agent.pages import (
    COMPONENTS,
    CaseStudyPage,
    PageError,
    PageLayout,
    build_case_study,
    build_demo,
    demo_page,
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
