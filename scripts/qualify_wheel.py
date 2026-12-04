"""Install a local wheel into a fresh target and probe its installed resources/CLI.

No GitHub clients, credentials, model downloads or real project approvals are used.
The probe runs under -I and verifies every loaded application module's location.
"""

import argparse
import contextlib
import hashlib
import importlib.metadata
import io
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path


def require(condition, code):
    if not condition:
        raise RuntimeError(code)


def clean_environment():
    return {
        key: value
        for key, value in os.environ.items()
        if not any(
            word in key.upper()
            for word in ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "PYTHONPATH", "PYTHONHOME")
        )
    }


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def probe(installed, output, browser, wheel_sha256, revision):
    sys.path.insert(0, str(installed))
    result = {
        "contract": "portfolio-wheel-qualification-v1",
        "status": "running",
        "scope": "isolated_installed_wheel_synthetic_checks",
        "wheel_sha256": wheel_sha256,
        "source_revision_label": revision,
        "python": platform.python_version(),
        "os": platform.system(),
        "browser_requested": browser,
        "checks": [],
        "publication_authorized": False,
        "limitations": [
            "Synthetic checks do not qualify live GitHub operation or final art.",
            "Dependencies come from the invoking environment; none are downloaded.",
        ],
    }
    stage = "installed_imports"
    try:
        import portfolio_agent
        from portfolio_agent.analysis import LocalAnalyzer
        from portfolio_agent.artwork import ArtworkLibrary
        from portfolio_agent.benchmarks import BenchmarkOptions, benchmark
        from portfolio_agent.card_frontend import validate_card
        from portfolio_agent.cards import build_card_demo, read_card
        from portfolio_agent.cli import main
        from portfolio_agent.config import AgentConfig, GenerationConfig
        from portfolio_agent.content_models import DraftSource
        from portfolio_agent.database import LocalDatabase
        from portfolio_agent.feedback import FeedbackMemory
        from portfolio_agent.frontend import package_digest, validate_frontend
        from portfolio_agent.generation import generate_preview
        from portfolio_agent.pages import build_demo, read_package
        from portfolio_agent.pixel_examples import study_world
        from portfolio_agent.project_frontend import validate_project_scene
        from portfolio_agent.project_scenes import build_project_demo, read_project_scene
        from portfolio_agent.providers import configured_provider
        from portfolio_agent.refinement import SelectionReplay, compile_selection

        require(
            Path(portfolio_agent.__file__).resolve().is_relative_to(installed),
            "source_checkout_imported",
        )
        distribution = importlib.metadata.distribution("github-portfolio-agent")
        require(
            Path(distribution.locate_file("")).resolve().is_relative_to(installed),
            "source_distribution_metadata_used",
        )
        require(
            any(
                e.name == "portfolio-agent" and e.value == "portfolio_agent.cli:main"
                for e in distribution.entry_points
            ),
            "console_entry_point_missing",
        )
        result["package_version"] = distribution.version
        require(
            distribution.metadata.get("License-Expression") == "MIT",
            "license_expression_metadata_missing",
        )
        require(
            any(
                str(path).endswith(".dist-info/licenses/LICENSE")
                for path in distribution.files or ()
            ),
            "packaged_license_missing",
        )
        result["license_expression"] = distribution.metadata["License-Expression"]
        result["checks"].append(stage)

        def cli(arguments):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                require(main(arguments) == 0, "installed_cli_failed")
            return json.loads(stream.getvalue())

        stage = "feedback_and_styled_artwork_cli"
        state = output / "state.sqlite3"
        state_args = ["--state", str(state)]
        require(cli([*state_args, "status"]) == [], "fresh_state_not_empty")
        history = cli([*state_args, "feedback-history"])
        preference = {
            "category": "layout",
            "key": "card_description",
            "target": "card",
            "disposition": "prefer",
            "value": "Below the card in this synthetic probe.",
        }
        feedback_path = output / "feedback.json"
        write_json(feedback_path, preference)
        command = [
            *state_args,
            "record-feedback",
            "--file",
            str(feedback_path),
            "--revision",
            history["revision"],
        ]
        require(cli(command)["apply_required"], "feedback_preview_not_read_only")
        require(cli([*state_args, "feedback-history"]) == history, "preview_changed_history")
        require(cli([*command, "--apply"])["changed"], "feedback_not_recorded")
        brief = cli([*state_args, "style-brief", "qualification/example", "--target", "card"])
        require(
            any(
                item["key"] == "card_description" and item["value"] == preference["value"]
                for item in brief["items"]
            ),
            "scoped_feedback_not_resolved",
        )
        memory = FeedbackMemory(AgentConfig(state_path=state), LocalDatabase(state))
        require(
            any(
                item.key == "card_description" and item.value != preference["value"]
                for item in memory.brief("qualification/example", "case_study").items
            ),
            "card_feedback_leaked_into_case_study",
        )
        brief_path = output / "brief.json"
        write_json(brief_path, brief)
        art = cli(
            [
                "artwork-generate",
                "--library",
                str(output / "artwork"),
                "--project",
                "qualification/example",
                "--key",
                "proposal",
                "--role",
                "hero_scene",
                "--prompt",
                "Synthetic installed-wheel placeholder",
                "--style-brief",
                str(brief_path),
            ]
        )
        record, _ = ArtworkLibrary(output / "artwork").get(art["id"])
        require(json.loads(record.request_json)["style_brief"] == brief, "brief_not_frozen")
        require(cli([*state_args, "status"]) == [], "probe_scheduled_real_work")
        result["style_memory_revision"] = brief["memory_revision"]
        result["checks"].append(stage)

        stage = "mock_benchmark"
        measured = benchmark(GenerationConfig(), BenchmarkOptions(repetitions=2))
        write_json(output / "benchmark.json", measured)
        require(measured["summary"]["quality_passed_trials"] == 6, "mock_benchmark_failed")
        result["mock_trials_passed"] = 6
        result["checks"].append(stage)

        stage = "section_preserving_refresh"
        source_dir = output / "synthetic-source"
        source_dir.mkdir()
        manifest = source_dir / "pyproject.toml"
        manifest.write_text('[project]\nname="qualification"\ndependencies=["numpy"]\n')
        (source_dir / "app.py").write_text(
            'raise RuntimeError("QUALIFICATION_SOURCE_MUST_NOT_EXECUTE")\n'
            "def main():\n    return 1\n"
        )

        def inspect():
            report = LocalAnalyzer().inspect(source_dir, "qualification/example")
            source = DraftSource(
                kind="analysis_file",
                repository=report.repository,
                report_sha256=hashlib.sha256(report.encode().encode()).hexdigest(),
                analysis_input_sha256=report.input_sha256,
                targets=("card", "case_study"),
            )
            return report, source

        old_report, old_source = inspect()
        policy = GenerationConfig()
        old_draft = generate_preview(old_report, old_source, policy)
        manifest.write_text('[project]\nname="qualification"\ndependencies=["pandas"]\n')
        new_report, new_source = inspect()
        selection = compile_selection(
            new_report, new_source, policy, old_draft, ("technical_stack",)
        )
        updated = generate_preview(
            new_report,
            new_source,
            policy,
            SelectionReplay(configured_provider(policy).identity, selection),
        )
        old_text, new_text = (
            {p.key: p.text for p in draft.narrative} for draft in (old_draft, updated)
        )
        require(
            "pandas" in new_text["technical_stack"] and "numpy" not in new_text["technical_stack"],
            "changed_section_not_refreshed",
        )
        require(
            all(
                new_text.get(key) == value
                for key, value in old_text.items()
                if key != "technical_stack"
            ),
            "unaffected_content_changed",
        )
        write_json(output / "refined-draft.json", updated.model_dump(mode="json"))
        result["checks"].append(stage)

        stage = "installed_preview_resources"
        outputs = {}
        for name, build, read, validate in (
            ("reader", build_demo, read_package, validate_frontend),
            ("card", build_card_demo, read_card, validate_card),
            ("scene", build_project_demo, read_project_scene, validate_project_scene),
        ):
            path = output / name
            build(path)
            _, payloads = read(path)
            outputs[name] = {
                "package_sha256": package_digest(payloads),
                "file_count": len(payloads),
            }
            if browser:
                stage = "browser_" + name
                validation = validate(path, output / (name + "-checks"))
                outputs[name]["browser_validation"] = validation.model_dump(mode="json")
        result["packages"] = outputs
        stage = "installed_pixel_world_resources"
        world = output / "pixel-world"
        build_project_demo(world, world=study_world())
        _, world_payloads = read_project_scene(world)
        require("assets/pixel-world.js" in world_payloads, "world_runtime_not_packaged")
        outputs["pixel-world"] = {
            "package_sha256": package_digest(world_payloads),
            "file_count": len(world_payloads),
        }
        if browser:
            validation = validate_project_scene(world, output / "pixel-world-checks")
            require(len(validation.world_evidence) == 2, "world_interactions_not_qualified")
            outputs["pixel-world"]["browser_validation"] = validation.model_dump(mode="json")
        result["checks"].append(stage)
        result["checks"].append("installed_preview_resources")
        stage = "installed_automatic_design_resources"
        from portfolio_agent.design_generation import synthetic_design
        from portfolio_agent.design_render import read_design, write_design
        from portfolio_agent.design_workflow import fixture_request

        design = output / "automatic-design"
        write_design(synthetic_design(fixture_request(output / "automatic-design-work")), design)
        design_draft, design_payloads = read_design(design)
        require(design_draft.font == "Pixelify Sans", "shared_font_not_packaged")
        require("assets/pixelify.ttf" in design_payloads, "design_font_missing")
        if browser:
            from portfolio_agent.design_review import validate_design

            validate_design(design, output / "automatic-design-checks")
        result["checks"].append(stage)
        if browser:
            result["checks"].append("chromium_desktop_mobile_all_packages")
        stage = "installed_module_locations"
        modules = [
            module
            for name, module in sys.modules.items()
            if name == "portfolio_agent" or name.startswith("portfolio_agent.")
        ]
        require(
            all(Path(module.__file__).resolve().is_relative_to(installed) for module in modules),
            "application_module_loaded_from_checkout",
        )
        result["installed_module_count"] = len(modules)
        result["checks"].append(stage)
        result["status"] = "passed"
    except (Exception, SystemExit) as error:
        result.update(status="failed", failed_stage=stage, error_type=type(error).__name__)
        if isinstance(error, RuntimeError):
            result["error_code"] = str(error)
    write_json(output / "qualification.json", result)
    print(
        json.dumps(
            {
                "status": result["status"],
                "report": str(output / "qualification.json"),
                "checks": result["checks"],
            }
        )
    )
    return 0 if result["status"] == "passed" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="new output directory")
    parser.add_argument("--browser", action="store_true")
    parser.add_argument("--source-revision", default=None)
    parser.add_argument("--probe-installed", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--wheel-sha256", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.source_revision is not None and not re.fullmatch(r"[0-9a-f]{40}", args.source_revision):
        parser.error("source revision must be a full Git SHA")
    output = args.output.resolve()
    if args.probe_installed is not None:
        return probe(
            args.probe_installed.resolve(),
            output,
            args.browser,
            args.wheel_sha256,
            args.source_revision,
        )
    if args.wheel is None or args.wheel.suffix != ".whl" or not args.wheel.is_file():
        parser.error("provide an existing local .whl file")
    output.mkdir(parents=True, exist_ok=False)
    wheel = args.wheel.resolve()
    installed = output / "installed"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            "--no-compile",
            "--target",
            str(installed),
            str(wheel),
        ],
        check=True,
        env=clean_environment(),
    )
    command = [
        sys.executable,
        "-I",
        str(Path(__file__).resolve()),
        "--probe-installed",
        str(installed),
        "--output",
        str(output),
        "--wheel-sha256",
        hashlib.sha256(wheel.read_bytes()).hexdigest(),
    ]
    if args.browser:
        command.append("--browser")
    if args.source_revision:
        command.extend(("--source-revision", args.source_revision))
    return subprocess.run(command, cwd=output, env=clean_environment(), check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
