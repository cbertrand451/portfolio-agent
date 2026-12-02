import hashlib
import http.client
import json
from pathlib import Path
from threading import Thread

import pytest
from pydantic import ValidationError
from test_pages import Markup
from test_pages import reviewed_source as reviewed_source

from portfolio_agent.cards import (
    CARD_FILES,
    CardLayout,
    GalleryCard,
    build_card,
    build_card_demo,
    card_server,
    load_card_layout,
    read_card,
    render_card,
)
from portfolio_agent.cli import main
from portfolio_agent.pages import PageError, build_case_study


@pytest.fixture(autouse=True)
def isolated_logging(monkeypatch):
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])


@pytest.mark.parametrize("example", ["python_cli", "node_service", "injection_notebook"])
@pytest.mark.parametrize("composition", ["poster", "horizontal"])
def test_independent_card_demo_is_scoped_static_and_explicit(tmp_path, example, composition):
    output = tmp_path / "card"
    result = build_card_demo(output, example, CardLayout(composition=composition))
    manifest, payloads = read_card(output)
    assert result["origin"] == manifest.origin == "synthetic_demo"
    assert not result["publication_authorized"] and manifest.approved_draft_sha256 is None
    assert set(payloads) == {*CARD_FILES, "manifest.json"}
    card = GalleryCard.model_validate_json(payloads["card.json"])
    assert card.draft.source.targets == ("card",) and not card.draft.sections
    markup = Markup(payloads["index.html"].decode())
    assert markup.tags.count("h1") == 1 and markup.tags.count("main") == 1
    assert not markup.events and "script" not in markup.tags
    assert markup.links == ["#main"]
    assert b"Synthetic demo" in payloads["index.html"]
    assert b"BENCHMARK_INJECTION_MARKER" not in payloads["index.html"]
    assert b"@media (max-width: 650px)" in payloads["assets/styles.css"]


@pytest.mark.parametrize(
    "route",
    ["https://evil.test", "//evil.test", "/../secret", "/x?y=z", "/x#y", "/%2e%2e/a", "/a\\b"],
)
def test_destinations_cannot_escape_the_site(route):
    with pytest.raises(ValidationError):
        CardLayout(case_study_path=route)


def test_layout_roundtrip_keeps_destination_as_proposed_metadata(tmp_path):
    layout = CardLayout(composition="horizontal", case_study_path="/projects/example/")
    path = tmp_path / "layout.json"
    path.write_text(layout.model_dump_json(), encoding="utf-8")
    assert load_card_layout(path) == layout
    build_card_demo(tmp_path / "card", layout=layout)
    _, data = read_card(tmp_path / "card")
    assert b"/projects/example/" in data["index.html"]
    assert Markup(data["index.html"].decode()).links == ["#main"]
    path.write_text('{"composition":"poster","composition":"horizontal"}')
    with pytest.raises(PageError, match="invalid_layout"):
        load_card_layout(path)


def test_untrusted_claims_are_escaped(tmp_path):
    build_card_demo(tmp_path / "card")
    _, data = read_card(tmp_path / "card")
    card = GalleryCard.model_validate_json(data["card.json"])
    claim = card.draft.summary[0].model_copy(update={"text": '<img src=x onerror="oops">'})
    changed = card.model_copy(update={"draft": card.draft.model_copy(update={"summary": (claim,)})})
    text = render_card(changed, CardLayout()).decode()
    assert "&lt;img" in text and not Markup(text).events


def test_existing_work_protected_paths_and_partial_writes(tmp_path, monkeypatch):
    output = tmp_path / "existing"
    output.mkdir()
    (output / "index.html").write_text("manual work")
    with pytest.raises(PageError, match="output_exists"):
        build_card_demo(output)
    assert (output / "index.html").read_text() == "manual work"
    with pytest.raises(PageError, match="unsafe_path"):
        build_card_demo(tmp_path / ".git" / "card")
    original = Path.open

    def fail(path, *args, **kwargs):
        if path.name == "layout.json" and args and args[0] == "xb":
            raise OSError("private diagnostic")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail)
    with pytest.raises(PageError, match="^preview_write_failed$"):
        build_card_demo(tmp_path / "partial")
    assert not (tmp_path / "partial/manifest.json").exists()


def test_manifest_traversal_tampering_and_canonical_renderer(tmp_path):
    output = tmp_path / "card"
    build_card_demo(output)
    path = output / "manifest.json"
    raw = path.read_bytes()
    manifest = json.loads(raw)
    manifest["files"][0]["path"] = "../outside"
    path.write_text(json.dumps(manifest))
    with pytest.raises(PageError, match="invalid_manifest"):
        read_card(output)
    path.write_bytes(raw)
    (output / "index.html").write_bytes(b"edited")
    with pytest.raises(PageError, match="integrity_mismatch"):
        read_card(output)
    manifest = json.loads(raw)
    manifest["files"][0].update(size=6, sha256=hashlib.sha256(b"edited").hexdigest())
    path.write_text(json.dumps(manifest))
    with pytest.raises(PageError, match="renderer_mismatch"):
        read_card(output)


def test_review_gates_scope_and_independent_updates(reviewed_source, tmp_path, capsys):
    config, scheduler, runner, jobs, parent, backend = reviewed_source
    task = jobs.enqueue(parent.id, "card-only", targets=("card",))
    output = tmp_path / "card"
    for stage in range(3):
        with pytest.raises(PageError, match="completed_content_review"):
            build_card(task.id, config, jobs.database, jobs.artifacts, output)
        if stage == 0:
            scheduler.decide(task.id, "ready")
            runner.run()
        elif stage == 1:
            jobs.approve(task.id, jobs.report(task.id)["draft_sha256"])
    runner.run()
    before = scheduler.snapshot().model_dump_json()
    saves = backend.saves if backend else None
    build_card(task.id, config, jobs.database, jobs.artifacts, output)
    manifest, payloads = read_card(output)
    assert manifest.approved_draft_sha256 == jobs.report(task.id)["draft_sha256"]
    assert b"Reviewed content" in payloads["index.html"]
    assert b"https://github.com/owner/project/tree/" in payloads["index.html"]
    assert scheduler.snapshot().model_dump_json() == before
    if backend:
        assert backend.saves == saves
    else:
        assert (
            main(
                [
                    "--state",
                    str(config.state_path),
                    "build-card",
                    task.id,
                    "--output",
                    str(tmp_path / "cli-card"),
                ]
            )
            == 0
        )
        capsys.readouterr()
    # A separately scoped case study cannot grant card-building authority.
    case = jobs.enqueue(parent.id, "case-only", targets=("case_study",))
    scheduler.decide(case.id, "ready")
    runner.run()
    jobs.approve(case.id, jobs.report(case.id)["draft_sha256"])
    runner.run()
    with pytest.raises(PageError, match="out_of_scope"):
        build_card(case.id, config, jobs.database, jobs.artifacts, tmp_path / "bad")
    case_output = tmp_path / "reader"
    build_case_study(case.id, config, jobs.database, jobs.artifacts, case_output)
    snapshot = {
        str(p.relative_to(case_output)): p.read_bytes()
        for p in case_output.rglob("*")
        if p.is_file()
    }
    build_card(
        task.id,
        config,
        jobs.database,
        jobs.artifacts,
        tmp_path / "card-v2",
        CardLayout(composition="horizontal"),
    )
    assert snapshot == {
        str(p.relative_to(case_output)): p.read_bytes()
        for p in case_output.rglob("*")
        if p.is_file()
    }
    assert read_card(output)[1] == payloads


def test_card_cli_is_offline_and_rejects_state_for_demos(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "portfolio_agent.cli.GitHubClient.from_environment", lambda **kwargs: pytest.fail("network")
    )
    assert main(["card-demo", "--output", "card"]) == 0
    assert not json.loads(capsys.readouterr().out)["publication_authorized"]
    assert main(["verify-card", "card"]) == 0
    assert json.loads(capsys.readouterr().out)["integrity_valid"]
    with pytest.raises(SystemExit) as error:
        main(["--state", "unused.sqlite3", "card-demo", "--output", "bad"])
    assert error.value.code == 2
    assert not (tmp_path / "unused.sqlite3").exists()


def test_server_uses_verified_snapshot_and_allowlist(tmp_path):
    build_card_demo(tmp_path / "card")
    with card_server(tmp_path / "card", 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            (tmp_path / "card/index.html").write_text("changed")
            for route, status in (
                ("/", 200),
                ("/assets/title.svg", 200),
                ("/../secret", 404),
                ("/projects/example/", 404),
            ):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
                connection.request("GET", route)
                response = connection.getresponse()
                assert response.status == status
                assert "default-src 'none'" in response.getheader("Content-Security-Policy")
                body = response.read()
                if route == "/":
                    assert b"Synthetic demo" in body
                connection.close()
        finally:
            server.shutdown()
            thread.join(timeout=2)
