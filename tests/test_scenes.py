import http.client
import json
from html.parser import HTMLParser
from threading import Thread
from xml.etree import ElementTree

import pytest
from pydantic import ValidationError

from portfolio_agent.cli import main
from portfolio_agent.pages import PageError
from portfolio_agent.scenes import (
    SCENE_FILES,
    SceneSpec,
    WorldPalette,
    WorldTokens,
    build_scene_demo,
    read_scene,
    render_scene,
    scene_server,
)


def test_scene_is_original_geometry_with_explicit_unreviewed_contracts(tmp_path):
    output = tmp_path / "scene"
    result = build_scene_demo(output)
    manifest, payloads = read_scene(output)
    assert result["publication_authorized"] is manifest.publication_authorized is False
    assert set(payloads) == {*SCENE_FILES, "manifest.json"}
    assert manifest.origin == "synthetic_scene_demo"
    root = ElementTree.fromstring(payloads["assets/studio.svg"])
    allowed = {"svg", "title", "desc", "g", "rect"}
    for element in root.iter():
        assert element.tag.split("}")[-1] in allowed
        assert not any(key.startswith("on") or "href" in key for key in element.attrib)
        if element.tag.endswith("rect"):
            assert all(
                float(element.attrib[key]).is_integer() for key in ("x", "y", "width", "height")
            )
    assert root.attrib["viewBox"] == "0 0 320 200"
    assert {element.attrib["id"] for element in root if element.tag.endswith("g")} == set(
        SceneSpec().layers
    )
    direction = json.loads(payloads["art-direction.json"])
    assert direction["user_art_priority"] is True and direction["references"] == []
    assert WorldTokens.model_validate_json(payloads["tokens.json"]).display_scales == (1, 2, 3)


def test_scene_links_and_accessible_alternatives_are_local_and_real(tmp_path):
    build_scene_demo(tmp_path / "scene")
    _, payloads = read_scene(tmp_path / "scene")
    ids, links, inputs, scripts = [], [], [], []

    class Markup(HTMLParser):
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if "id" in attrs:
                ids.append(attrs["id"])
            if tag == "a":
                links.append(attrs["href"])
            if tag == "input":
                inputs.append(attrs)
            if tag == "script":
                scripts.append(tag)

    Markup().feed(payloads["index.html"].decode())
    assert not scripts and len(ids) == len(set(ids))
    assert all((href[1:] in ids) if href.startswith("#") else href in payloads for href in links)
    assert inputs[0]["aria-label"] == "Desk lamp" and inputs[0]["type"] == "checkbox"
    assert links.count("#projects") >= 3 and links.count("#notes") >= 3
    for name in ("python_cli", "node_service", "injection_notebook"):
        page = json.loads(payloads[f"examples/{name}/page.json"])
        assert page["origin"] == "synthetic_demo" and page["approved_draft_sha256"] is None


def test_scene_escapes_text_and_palette_cannot_inject_css():
    text = render_scene(SceneSpec(title='<script>alert("x")</script>'), WorldTokens()).decode()
    assert "&lt;script&gt;" in text and "<script>" not in text
    with pytest.raises(ValidationError):
        WorldPalette(ink="red; background: url(https://untrusted.example)")
    from portfolio_agent.scenes import SceneHotspot

    with pytest.raises(ValidationError):
        SceneHotspot(key="monitor", target="projects", x=319, y=0, width=20, height=10)
    with pytest.raises(ValidationError):
        SceneSpec(hotspots=tuple(reversed(SceneSpec().hotspots)))
    assert b"__LINKS__" in render_scene(SceneSpec(title="__LINKS__"), WorldTokens())


def test_scene_never_overwrites_and_rejects_protected_output(tmp_path):
    output = tmp_path / "scene"
    build_scene_demo(output)
    original = (output / "manifest.json").read_bytes()
    with pytest.raises(PageError, match="output_exists"):
        build_scene_demo(output)
    assert (output / "manifest.json").read_bytes() == original
    with pytest.raises(PageError, match="unsafe_path"):
        build_scene_demo(tmp_path / ".git" / "assets")


def test_scene_manifest_detects_nested_edits_and_path_traversal(tmp_path):
    directory = tmp_path / "scene"
    build_scene_demo(directory)
    path = directory / "examples/python_cli/index.html"
    path.write_bytes(path.read_bytes() + b"manual")
    with pytest.raises(PageError, match="integrity_mismatch"):
        read_scene(directory)
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["files"][0]["path"] = "../outside"
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(PageError, match="invalid_manifest"):
        read_scene(directory)


def test_scene_partial_write_has_no_final_manifest(tmp_path, monkeypatch):
    from pathlib import Path

    original = Path.open

    def fail(path, *args, **kwargs):
        if path.name == "scene.json" and args and args[0] == "xb":
            raise OSError("write interrupted")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", fail)
    with pytest.raises(OSError):
        build_scene_demo(tmp_path / "partial")
    assert not (tmp_path / "partial/manifest.json").exists()


def test_scene_server_serves_verified_snapshot_and_nested_links(tmp_path):
    build_scene_demo(tmp_path / "scene")
    with scene_server(tmp_path / "scene", 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            (tmp_path / "scene/assets/studio.svg").write_text("manual edit")
            for path, status, kind in (
                ("/", 200, "text/html"),
                ("/assets/studio.svg", 200, "image/svg+xml"),
                ("/examples/node_service/index.html", 200, "text/html"),
                ("/../state.sqlite3", 404, "text/plain"),
            ):
                connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
                connection.request("GET", path)
                response = connection.getresponse()
                assert response.status == status and response.getheader("Content-Type").startswith(
                    kind
                )
                assert "img-src 'self'" in response.getheader("Content-Security-Policy")
                assert response.getheader("X-Frame-Options") == "DENY"
                response.read()
                connection.close()
        finally:
            server.shutdown()
            thread.join(timeout=2)


def test_scene_demo_cli_is_offline_and_leaves_task_state_alone(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "portfolio_agent.cli.GitHubClient.from_environment", lambda **kwargs: pytest.fail("network")
    )
    assert main(["scene-demo", "--output", "scene"]) == 0
    assert json.loads(capsys.readouterr().out)["publication_authorized"] is False
    assert main(["verify-scene", "scene"]) == 0
    assert json.loads(capsys.readouterr().out)["integrity_valid"] is True
    assert not (tmp_path / ".portfolio-agent").exists()
    with pytest.raises(SystemExit):
        main(["--shared", "scene-demo", "--output", "bad"])
