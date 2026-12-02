import hashlib
import json
from io import BytesIO

import pytest
from PIL import Image
from pydantic import ValidationError

from portfolio_agent.art_generation import generate_artwork
from portfolio_agent.artwork import ArtworkLibrary
from portfolio_agent.cli import main
from portfolio_agent.pages import PageError
from portfolio_agent.scenes import build_scene_demo, read_scene


def image_file(path, *, color="red", size=(320, 200), kind="PNG"):
    stream = BytesIO()
    Image.new("RGB", size, color).save(stream, format=kind)
    path.write_bytes(stream.getvalue())
    return stream.getvalue()


def import_asset(library, path, key="hero", role="hero_scene", **extra):
    return library.import_file(
        path,
        key=key,
        project="demo/workshop",
        role=role,
        creator="Example artist",
        alt_text="Original example artwork",
        license="custom",
        license_note="Permission for this test project.",
        **extra,
    )


@pytest.mark.parametrize("kind", ["PNG", "JPEG"])
def test_import_preserves_exact_original_and_attribution(tmp_path, kind):
    path = tmp_path / "original"
    original = image_file(path, kind=kind)
    library = ArtworkLibrary(tmp_path / "library")
    record = import_asset(library, path)
    assert record.origin == "user_created" and record.status == "unreviewed_artwork"
    assert record.license == "custom" and record.license_note
    assert record.format == kind and record.sha256 == hashlib.sha256(original).hexdigest()
    assert library.get("hero") == (record, original)
    assert path.read_bytes() == original
    before = (library.root / "library.json").read_bytes()
    assert import_asset(library, path) == record
    assert (library.root / "library.json").read_bytes() == before


def test_replacement_needs_exact_revision_and_retains_old_original(tmp_path):
    path = tmp_path / "original.png"
    first_bytes = image_file(path)
    library = ArtworkLibrary(tmp_path / "library")
    first = import_asset(library, path)
    image_file(path, color="blue")
    for digest in (None, "0" * 64, first.sha256):
        with pytest.raises(PageError, match="replacement_requires_current_id"):
            import_asset(library, path, replace_id=digest)
    second = import_asset(library, path, replace_id=first.id)
    assert second.id != first.id
    assert library.get(first.id)[1] == first_bytes
    assert library.index().slots[0].revisions == (first.id, second.id)
    with pytest.raises(PageError, match="replacement_requires_current_id"):
        import_asset(
            library, path, replace_id=first.id, source_url="https://example.com/attribution"
        )


def test_mock_cannot_overwrite_manual_art_without_explicit_replacement(tmp_path):
    path = tmp_path / "manual.png"
    original = image_file(path)
    library = ArtworkLibrary(tmp_path / "library")
    manual = import_asset(library, path)
    with pytest.raises(PageError, match="replacement_requires_current_id"):
        generate_artwork(
            library, key="hero", project="demo/workshop", role="hero_scene", prompt="test"
        )
    assert library.get("hero") == (manual, original)
    proposal = generate_artwork(
        library,
        key="proposal",
        project="demo/workshop",
        role="hero_scene",
        prompt="test",
        references=("hero",),
    )
    assert proposal.origin == "generated" and proposal.provider == "mock-pixel-v1"
    assert proposal.references == (manual.id,) and proposal.request_sha256
    assert library.select("demo/workshop", "hero_scene")[0] == manual
    assert library.select("demo/workshop", "hero_scene", "proposal")[0] == proposal


def test_library_lock_failure_and_atomic_save_preserve_active_revision(tmp_path, monkeypatch):
    path = tmp_path / "manual.png"
    image_file(path)
    library = ArtworkLibrary(tmp_path / "library")
    first = import_asset(library, path)
    lock = library.root / ".asset-lock"
    lock.write_text("busy")
    with pytest.raises(PageError, match="library_busy"):
        import_asset(library, path)
    lock.unlink()
    image_file(path, color="blue")
    before = (library.root / "library.json").read_bytes()

    def fail(*args):
        raise OSError("interrupted save")

    monkeypatch.setattr("portfolio_agent.artwork.os.replace", fail)
    with pytest.raises(OSError):
        import_asset(library, path, replace_id=first.id)
    assert (library.root / "library.json").read_bytes() == before
    assert not lock.exists()
    assert not list(library.root.glob("index-next-*"))
    assert library.get("hero")[0] == first


def test_bad_images_and_manual_directories_are_rejected(tmp_path):
    path = tmp_path / "bad.png"
    library = ArtworkLibrary(tmp_path / "library")
    for data in (b"not an image", b'<svg xmlns="http://www.w3.org/2000/svg"/>'):
        path.write_bytes(data)
        with pytest.raises(PageError, match="invalid_image"):
            import_asset(library, path)
    image_file(path, size=(2049, 1))
    with pytest.raises(PageError, match="dimensions_or_animation"):
        import_asset(library, path)
    image_file(path)
    manual = tmp_path / "manual"
    manual.mkdir()
    (manual / "note.txt").write_text("preserve")
    with pytest.raises(PageError, match="directory_not_empty"):
        import_asset(ArtworkLibrary(manual), path)
    assert (manual / "note.txt").read_text() == "preserve"
    with pytest.raises(PageError, match="unsafe_path"):
        ArtworkLibrary(tmp_path / ".git" / "assets")


def test_corrupt_blob_cannot_be_silently_reused(tmp_path):
    path = tmp_path / "image.png"
    image_file(path)
    library = ArtworkLibrary(tmp_path / "library")
    record = import_asset(library, path)
    blob = library.root / "blobs" / record.filename
    blob.write_bytes(b"corrupt")
    with pytest.raises(PageError, match="integrity_mismatch"):
        library.get("hero")
    with pytest.raises(PageError, match="integrity_mismatch"):
        import_asset(library, path)


def test_ambiguous_selection_and_project_scope_fail(tmp_path):
    path = tmp_path / "image.png"
    image_file(path)
    library = ArtworkLibrary(tmp_path / "library")
    import_asset(library, path)
    import_asset(library, path, key="other")
    with pytest.raises(PageError, match="ambiguous"):
        library.select("demo/workshop", "hero_scene")
    with pytest.raises(PageError, match="selection_scope"):
        library.select("different/project", "hero_scene", "hero")
    with pytest.raises(PageError, match="reference_scope"):
        generate_artwork(
            library,
            key="new",
            project="different/project",
            role="reference",
            prompt="test",
            references=("hero",),
        )


def test_custom_title_and_scene_bundle_snapshot_originals(tmp_path):
    library = ArtworkLibrary(tmp_path / "library")
    path = tmp_path / "scene.png"
    original = image_file(path)
    scene = import_asset(library, path)
    title_path = tmp_path / "title.png"
    image_file(title_path, size=(320, 60), color="green")
    title = import_asset(library, title_path, key="title", role="hero_title")
    output = tmp_path / "package"
    build_scene_demo(output, library.root)
    manifest, payloads = read_scene(output)
    assert manifest.contract == "pixel-scene-preview-v2"
    assert payloads["assets/" + scene.filename] == original
    assert payloads["assets/" + title.filename] == title_path.read_bytes()
    assert b"scene-hotspot" not in payloads["index.html"]
    assert b'id="desk-lamp"' not in payloads["index.html"]
    assert b"normal_readable_fonts" in payloads["tokens.json"]
    active = json.loads(payloads["artwork.json"])
    assert active["hero_title"]["id"] == title.id
    (library.root / "blobs" / scene.filename).write_bytes(b"damaged external library")
    assert read_scene(output)[1]["assets/" + scene.filename] == original


def test_invalid_scene_canvas_fails_before_output_creation(tmp_path):
    path = tmp_path / "image.png"
    image_file(path, size=(320, 100))
    library = ArtworkLibrary(tmp_path / "library")
    import_asset(library, path)
    with pytest.raises(ValidationError):
        build_scene_demo(tmp_path / "bad", library.root)
    assert not (tmp_path / "bad").exists()


def test_artwork_cli_has_no_state_or_network_side_effects(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "portfolio_agent.cli.GitHubClient.from_environment", lambda **kwargs: pytest.fail("network")
    )
    args = ["--library", str(tmp_path / "library")]
    assert (
        main(
            [
                "artwork-generate",
                *args,
                "--project",
                "demo/workshop",
                "--key",
                "mock",
                "--role",
                "reference",
                "--prompt",
                "test",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["status"] == "unreviewed_artwork"
    assert main(["artwork-list", *args]) == 0
    assert len(json.loads(capsys.readouterr().out)["records"]) == 1
    assert not (tmp_path / ".portfolio-agent").exists()


def test_pixel_title_is_geometry_with_normal_secondary_typography(tmp_path):
    from xml.etree import ElementTree

    build_scene_demo(tmp_path / "scene")
    _, payloads = read_scene(tmp_path / "scene")
    root = ElementTree.fromstring(payloads["assets/title.svg"])
    assert all(element.tag.split("}")[-1] in {"svg", "title", "rect"} for element in root.iter())
    assert any(element.tag.endswith("rect") for element in root)
    assert b'class="hero-lettering"' in payloads["index.html"]
    assert b'class="sr-only">A quiet room.' in payloads["index.html"]
    assert json.loads(payloads["tokens.json"])["major_titles"] == "pixel_art_lettering"
    assert json.loads(payloads["art-direction.json"])["secondary_text"] == "normal_readable_fonts"


def test_actual_phase8a_packages_remain_verifiable(tmp_path):
    # Downgrade only metadata/files to the exact older schema; no approval is inferred.
    from portfolio_agent.scenes import LegacyArtDirection, LegacyWorldTokens

    output = tmp_path / "old"
    build_scene_demo(output)
    (output / "tokens.json").write_text(LegacyWorldTokens().model_dump_json())
    (output / "art-direction.json").write_text(LegacyArtDirection().model_dump_json())
    (output / "artwork.json").unlink()
    (output / "assets/title.svg").unlink()
    manifest = json.loads((output / "manifest.json").read_bytes())
    manifest["contract"] = "pixel-scene-preview-v1"
    manifest["files"] = [
        item
        for item in manifest["files"]
        if item["path"] not in {"artwork.json", "assets/title.svg"}
    ]
    for item in manifest["files"]:
        data = (output / item["path"]).read_bytes()
        item.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    (output / "manifest.json").write_text(json.dumps(manifest))
    assert read_scene(output)[0].contract == "pixel-scene-preview-v1"


def test_animated_png_and_empty_custom_license_rejected(tmp_path):
    path = tmp_path / "animated.png"
    first = Image.new("RGB", (10, 10), "red")
    first.save(
        path, format="PNG", save_all=True, append_images=[Image.new("RGB", (10, 10), "blue")]
    )
    with pytest.raises(PageError, match="dimensions_or_animation"):
        import_asset(ArtworkLibrary(tmp_path / "library"), path)
    image_file(path)
    library = ArtworkLibrary(tmp_path / "library")
    with pytest.raises(ValidationError):
        library.import_file(
            path,
            key="asset",
            project="demo/workshop",
            role="reference",
            creator="Example",
            alt_text="Example",
            license="custom",
        )


def test_generated_title_freezes_style_and_bundles_reference_bytes(tmp_path):
    library = ArtworkLibrary(tmp_path / "library")
    reference = generate_artwork(
        library, key="ref", project="demo/workshop", role="reference", prompt="Reference fixture"
    )
    title = generate_artwork(
        library,
        key="title",
        project="demo/workshop",
        role="hero_title",
        prompt="Title fixture",
        references=("ref",),
    )
    request = json.loads(title.request_json)
    assert json.loads(request["style_tokens_json"])["major_titles"] == "pixel_art_lettering"
    assert request["references"] == [reference.id]
    target = tmp_path / "scene"
    build_scene_demo(target, library.root)
    _, payloads = read_scene(target)
    active = json.loads(payloads["artwork.json"])
    assert [record["id"] for record in active["references"]] == [reference.id]
    assert payloads["assets/" + reference.filename] == library.get("ref")[1]
    assert b"Mock art" in payloads["index.html"]
