import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from portfolio_agent import component_trials as trials
from portfolio_agent import hosted


def test_rectangles_have_real_pixel_geometry_and_reject_out_of_canvas():
    case = trials.CASES["basketball"]
    layer = trials.Layer(rects=[{"x": 2, "y": 4, "w": 5, "h": 3, "c": "orange"}])
    recipe = trials.drawing(case, layer)
    assert recipe.frames[0][0].points == ((2, 4), (6, 6))
    bad = trials.Layer(rects=[{"x": 60, "y": 4, "w": 5, "h": 3, "c": "orange"}])
    with pytest.raises(ValueError, match="out_of_canvas"):
        trials.drawing(case, bad)


def test_freezing_base_preserves_it_across_detail_revisions():
    base = trials.Layer(rects=[{"x": 8, "y": 8, "w": 40, "h": 40, "c": "orange"}])
    detail = trials.Layer(rects=[{"x": 14, "y": 14, "w": 4, "h": 4, "c": "cream"}])
    revised = trials.Layer(rects=[{"x": 12, "y": 12, "w": 2, "h": 2, "c": "white"}])
    before = trials.drawing(trials.CASES["basketball"], base, detail)
    after = trials.drawing(trials.CASES["basketball"], base, revised)
    assert before.frames[0][0] == after.frames[0][0]
    assert before.frames[0][1] != after.frames[0][1]


def test_component_escapes_model_prose_and_never_uses_it_as_code():
    plan = trials.Plan(
        title="<script>alert(1)</script>",
        description="<img onerror=x>",
        composition="A ball",
        layers=["base", "light"],
        layout="overlap",
        title_position="center",
        motion="float",
    )
    text = trials.component_html(plan, "card", "first").decode()
    assert "<script>alert" not in text
    assert "&lt;script&gt;" in text
    assert "script-src 'none'" in text


def test_trial_client_sends_visual_inputs_and_records_real_metrics(tmp_path):
    client = trials.TrialClient("qwen35-4b", tmp_path)
    calls = []

    class Transport:
        def request(self, method, path, payload, deadline, cap):
            calls.append(payload)
            return {
                "model": client.name,
                "done": True,
                "done_reason": "stop",
                "eval_count": 42,
                "message": {
                    "content": json.dumps(
                        {
                            "observed": "A pixel ball",
                            "findings": ["Small highlight"],
                            "next_change": "Refine seams",
                        }
                    )
                },
            }

    client.transport = Transport()
    client.ask("review", "Inspect", {}, trials.Critique, (b"image-bytes",))
    assert calls[0]["messages"][1]["images"] == ["aW1hZ2UtYnl0ZXM="]
    assert client.calls[0]["metrics"]["eval_count"] == 42
    assert (tmp_path / "review/image-inputs.json").is_file()
    assert "aW1hZ" not in (tmp_path / "review/request.json").read_text()


def test_trial_rejects_local_provisioning_and_untrusted_push(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    with pytest.raises(hosted.HostedError):
        hosted.require_runner("component_trial")
    monkeypatch.setenv("GITHUB_REPOSITORY", "wrong/repo")
    assert (
        trials.main(
            ["--model", "qwen35-4b", "--case", "basketball", "--output", str(tmp_path / "output")]
        )
        == 1
    )
    report = json.loads((tmp_path / "output/report.json").read_text())
    assert report["error"] == "trial_repository_mismatch"
    assert not report["publication_authorized"]


@pytest.mark.skipif(os.environ.get("PORTFOLIO_BROWSER_TESTS") != "1", reason="Chromium opt-in")
@pytest.mark.parametrize("layout", ["stack", "split", "overlap"])
def test_component_runtime_in_real_browser(tmp_path, layout):
    plan = trials.Plan(
        title="Synthetic test",
        description="A test fixture, not model art.",
        composition="A small shape",
        layers=["base", "light"],
        layout=layout,
        title_position="center",
        motion="float",
    )
    layer = trials.Layer(rects=[{"x": 8, "y": 8, "w": 40, "h": 40, "c": "orange"}])
    trials.save_component(
        tmp_path, plan, "card", "first", trials.drawing(trials.CASES["basketball"], layer)
    )
    (tmp_path / "pixelify.ttf").write_bytes(trials.resource("pixelify.ttf"))
    subprocess.run(
        [sys.executable, str(Path("scripts/check_component_trial.py").resolve()), str(tmp_path)],
        check=True,
        timeout=60,
    )
    report = json.loads((tmp_path / "browser/report.json").read_text())
    assert report["status"] == "passed" and len(report["screenshots"]) == 2


def test_full_trial_uses_same_model_for_each_task_and_retains_versions(tmp_path, monkeypatch):
    stages = []

    def ask(self, stage, instructions, data, schema, images=()):
        stages.append((self.name, stage, len(images)))
        if schema is trials.Plan:
            return trials.Plan(
                title="Synthetic",
                description="Test fixture",
                composition="An object",
                layers=["base", "detail"],
                layout="stack",
                title_position="center",
                motion="none",
            )
        if schema is trials.Critique:
            return trials.Critique(
                observed="Test image", findings=["Fixture only"], next_change="Smaller highlight"
            )
        return trials.Layer(rects=[{"x": len(stages), "y": 8, "w": 10, "h": 10, "c": "orange"}])

    monkeypatch.setattr(trials.TrialClient, "ask", ask)
    report = trials.trial("qwen35-4b", "basketball", tmp_path)
    assert [s[1] for s in stages] == [
        "01-plan",
        "02-base",
        "03-details",
        "04-review",
        "05-revision",
    ]
    assert len({s[0] for s in stages}) == 1
    assert stages[3][2] == 2
    assert all(
        (tmp_path / (name + ".recipe.json")).exists() for name in ("base", "first", "revised")
    )
    assert not report["design_approved"] and report["revised_detail_changed"]
