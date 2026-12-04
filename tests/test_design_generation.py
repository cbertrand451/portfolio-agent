import base64
import json
import os
from copy import deepcopy

import pytest
from pydantic import ValidationError

from portfolio_agent.autodesign_models import DesignDraft, DesignPalette
from portfolio_agent.config import GenerationConfig
from portfolio_agent.content_models import ProviderIdentity
from portfolio_agent.design_generation import DesignError, generate_design, synthetic_design
from portfolio_agent.design_render import read_design, write_design
from portfolio_agent.design_workflow import (
    DesignAutomation,
    DiscoveryLedger,
    acknowledge,
    discovery_plan,
    fixture_request,
)
from portfolio_agent.github import GitHubError, PublicRepository
from portfolio_agent.pages import PageError


@pytest.fixture
def design_request(tmp_path):
    return fixture_request(tmp_path / "work")


class RecordingProvider:
    identity = ProviderIdentity(
        name="test-replay", kind="local_model", model="test", contract="test-v1"
    )

    def __init__(self, design_request):
        self.draft = synthetic_design(design_request)
        self.calls = []

    def generate_structured(self, design_request, schema):
        self.calls.append(design_request)
        if design_request.contract == "project-design-request-v1":
            return self.draft.plan.model_dump_json().encode()
        return json.dumps(
            {"shapes": [s.model_dump(mode="json") for s in self.draft.drawings["hero"].frames[0]]}
        ).encode()


def test_model_plan_drives_distinct_non_basketball_design(design_request, tmp_path):
    provider = RecordingProvider(design_request)
    draft = generate_design(
        design_request,
        provider,
        GenerationConfig(),
        author="Colin Bertrand",
        library_root=tmp_path / "art",
    )
    assert draft.provider.kind == "local_model"
    assert draft.plan.layout == "field_notes"
    assert "basketball" not in draft.plan.subject.lower()
    assert len(provider.calls) == 4
    assert draft.font == "Pixelify Sans"
    assert not draft.publication_authorized
    assert (tmp_path / "art").exists()


def test_no_mock_fallback(design_request):
    from portfolio_agent.providers import MockProvider

    with pytest.raises(DesignError, match="real_provider_required"):
        generate_design(design_request, MockProvider(), GenerationConfig(), "Author")


def test_design_png_hash_does_not_depend_on_platform_compression(design_request, monkeypatch):
    from io import BytesIO

    from PIL import Image

    from portfolio_agent import design_render
    from portfolio_agent.pixel_drawing import render_drawing

    drawing = synthetic_design(design_request).drawings["hero"]
    original = render_drawing(drawing)
    with Image.open(BytesIO(original)) as image:
        expected_pixels = image.tobytes()
        versions = []
        for level in (1, 9):
            output = BytesIO()
            image.save(output, format="PNG", compress_level=level)
            versions.append(output.getvalue())
    assert versions[0] != versions[1]
    monkeypatch.setattr(design_render, "render_drawing", lambda _: versions[0])
    first = design_render.design_png(drawing)
    monkeypatch.setattr(design_render, "render_drawing", lambda _: versions[1])
    assert design_render.design_png(drawing) == first
    with Image.open(BytesIO(first)) as image:
        assert image.tobytes() == expected_pixels


@pytest.mark.parametrize(
    "corruption",
    [
        "unknown_evidence",
        "script_recipe",
        "invalid_geometry",
        "four_corners",
        "repeated_shapes",
        "unknown_color",
        "oversized",
        "duplicate_fields",
    ],
)
def test_rejects_unsafe_or_unbound_model_output(design_request, corruption):
    class Bad(RecordingProvider):
        def generate_structured(self, design_request, schema):
            if corruption == "oversized":
                return b"x" * 100000
            if corruption == "duplicate_fields":
                return b'{"layout":"chapters","layout":"trail"}'
            value = json.loads(super().generate_structured(design_request, schema))
            if design_request.contract == "project-design-request-v1":
                if corruption == "unknown_evidence":
                    value["chapters"][0]["evidence_paths"] = [".env"]
            elif corruption == "script_recipe":
                value["shapes"][0] = {"kind": "exec", "code": "alert(1)"}
            elif corruption == "invalid_geometry":
                value["shapes"][0]["points"] = [[400, 0], [401, 10]]
            elif corruption == "four_corners":
                value["shapes"][0]["points"] = [[10, 10], [10, 190], [190, 190], [190, 10]]
            elif corruption == "repeated_shapes":
                value["shapes"] = [value["shapes"][0]] * 24
            elif corruption == "unknown_color":
                value["shapes"][0]["color"] = "unavailable"
            return json.dumps(value).encode()

    with pytest.raises(DesignError):
        generate_design(design_request, Bad(design_request), GenerationConfig(), "Author")


def test_request_and_source_scope_are_not_forgeable(design_request):
    value = design_request.model_dump(mode="json")
    value["context"]["repository"] = "another/project"
    with pytest.raises(ValidationError):
        type(design_request).model_validate(value)


def test_palette_is_extracted_from_theme_and_nonstandard_css():
    import hashlib
    from types import SimpleNamespace

    from portfolio_agent.design_generation import context_from_capture

    theme = b'{"primary":"#FF5F05","secondary":"#13294B"}'
    css = b":root { --leaf: #4f8968; }"
    captured = SimpleNamespace(
        downloaded={"README.md": b"# Garden notes", "colors/theme.json": theme},
        source=SimpleNamespace(repository_id=12, commit_sha="a" * 40),
    )
    report = SimpleNamespace(repository="colin/garden", dependencies=(), encode=lambda: "{}")
    context = context_from_capture(captured, report, {"app/globals.css": css})
    assert any(c.role == "primary" and c.color.lower() == "#ff5f05" for c in context.colors)
    assert any(
        c.path == "app/globals.css" and c.sha256 == hashlib.sha256(css).hexdigest()
        for c in context.colors
    )


def test_basketball_reference_is_not_recycled_into_other_projects(design_request):
    class Leaking(RecordingProvider):
        def generate_structured(self, req, schema):
            value = json.loads(super().generate_structured(req, schema))
            if req.contract == "project-design-request-v1":
                value["subject"] = "Illini basketball"
            return json.dumps(value).encode()

    with pytest.raises(DesignError, match="reference_subject_leakage"):
        generate_design(design_request, Leaking(design_request), GenerationConfig(), "Author")


def test_low_contrast_rejected():
    with pytest.raises(ValidationError, match="contrast"):
        DesignPalette(
            background="#ffffff",
            surface="#eeeeee",
            ink="#ffffff",
            accent="#ff0000",
            highlight="#000000",
            shadow="#111111",
        )


@pytest.mark.parametrize("layout", ["chapters", "exhibit", "field_notes", "timeline", "trail"])
def test_canonical_package_roundtrip_and_model_text_escaped(design_request, tmp_path, layout):
    draft = synthetic_design(design_request, layout=layout)
    value = draft.model_dump(mode="json")
    value["plan"]["chapters"][0]["text"] = "<script>alert(1)</script>"
    draft = DesignDraft.model_validate(value)
    output = tmp_path / layout
    write_design(draft, output)
    loaded, payloads = read_design(output)
    assert loaded == draft
    document = payloads["index.html"].decode()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in document
    assert f"layout-{layout}" in document
    assert payloads["assets/pixelify.ttf"][:4] in (b"\x00\x01\x00\x00", b"OTTO")
    assert "<script>alert(1)" not in document
    with pytest.raises(PageError, match="output_exists"):
        write_design(draft, output)
    (output / "index.html").write_text("tampered")
    with pytest.raises(PageError):
        read_design(output)


def repo(identifier, name="garden", **updates):
    return PublicRepository(
        id=identifier,
        full_name="colin/" + name,
        private=False,
        fork=False,
        archived=False,
        size=10,
        default_branch="main",
    ).model_copy(update=updates)


class API:
    def __init__(self, repos, ledger=None):
        self.repos = repos
        self.ledger = ledger
        self.writes = []

    def repositories(self, *args):
        return self.repos

    def _request(self, method, path, body=None):
        if method == "GET":
            if self.ledger is None:
                raise GitHubError("github_not_found")
            return {
                "sha": "a" * 40,
                "content": base64.b64encode(self.ledger.model_dump_json().encode()).decode(),
            }
        self.writes.append((method, path, body))
        return {}

    def publication_ref(self, *args):
        return {"object": {"sha": "b" * 40}}

    def publication_create_ref(self, *args):
        self.writes.append(("ref", args))


@pytest.fixture
def policy():
    return DesignAutomation(
        account="colin",
        agent_repository="colin/agent",
        author="Colin",
        generation=GenerationConfig(),
        exclude_repositories=("colin/site",),
    )


def test_first_scan_is_read_only_baseline_not_a_mass_generation(policy):
    api = API(
        [repo(1), repo(2, "site"), repo(3, "private", private=True), repo(4, "fork", fork=True)]
    )
    plan = discovery_plan(api, policy)
    assert plan["mode"] == "initialize"
    assert plan["ledger"]["completed"] == {"1": None}
    assert plan["repositories"] == []
    assert api.writes == []


def test_new_repo_detection_retries_failures_and_defers_empty_repo(policy):
    ledger = DiscoveryLedger(account="colin", completed={"1": None})
    api = API([repo(1), repo(2, "new"), repo(3, "empty", size=0)], ledger)
    plan = discovery_plan(api, policy)
    assert [r["id"] for r in plan["repositories"]] == [2]
    assert discovery_plan(api, policy) == plan  # no acknowledgement on failed generation
    assert api.writes == []


def test_ack_only_writes_agent_state_and_uses_compare_and_swap(policy, monkeypatch):
    ledger = DiscoveryLedger(account="colin", completed={"1": None})
    api = API([repo(1), repo(2, "new")], ledger)
    plan = discovery_plan(api, policy)
    monkeypatch.setenv("GITHUB_REPOSITORY", "colin/agent")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    acknowledge(api, policy, plan, [{"repository_id": 2, "repository": "colin/new"}], "123")
    assert len(api.writes) == 1
    method, path, body = api.writes[0]
    assert method == "PUT" and path.startswith("/repos/colin/agent/")
    assert body["sha"] == "a" * 40 and body["branch"] == "portfolio-design-state"
    assert json.loads(base64.b64decode(body["content"]))["completed"]["2"] == "123"
    stale = deepcopy(plan)
    stale["revision"] = "c" * 40
    with pytest.raises(ValueError, match="revision_changed"):
        acknowledge(api, policy, stale, [], "124")


def test_ack_cannot_write_to_original_source_or_unknown_repo(policy, monkeypatch):
    api = API([repo(2, "new")], DiscoveryLedger(account="colin"))
    plan = discovery_plan(api, policy)
    monkeypatch.setenv("GITHUB_REPOSITORY", "colin/new")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "schedule")
    with pytest.raises(ValueError, match="scope_mismatch"):
        acknowledge(api, policy, plan, [], "123")
    monkeypatch.setenv("GITHUB_REPOSITORY", "colin/agent")
    with pytest.raises(ValueError, match="unplanned"):
        acknowledge(api, policy, plan, [{"repository_id": 99, "repository": "colin/new"}], "123")
    assert api.writes == []


def test_discovery_write_rejects_nonproduction_refs(policy, monkeypatch):
    api = API([repo(1)])
    plan = discovery_plan(api, policy)
    monkeypatch.setenv("GITHUB_REPOSITORY", "colin/agent")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/untrusted")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    with pytest.raises(ValueError, match="scope_mismatch"):
        acknowledge(api, policy, plan, [], "123")
    assert api.writes == []


@pytest.mark.skipif(os.environ.get("PORTFOLIO_BROWSER_TESTS") != "1", reason="real Chromium opt-in")
@pytest.mark.parametrize("layout", ["chapters", "exhibit", "field_notes", "timeline", "trail"])
def test_generated_design_keyboard_mobile_motion_and_font(design_request, tmp_path, layout):
    from portfolio_agent.design_review import validate_design

    output = tmp_path / "design"
    write_design(synthetic_design(design_request, layout=layout), output)
    report = validate_design(output, tmp_path / "checks")
    assert report["status"] == "passed"
    assert len(report["screenshots"]) == 4
    assert not report["design_approved"]
