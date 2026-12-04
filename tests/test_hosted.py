import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from portfolio_agent import hosted
from portfolio_agent.benchmarks import BenchmarkOptions


@pytest.fixture
def runner(tmp_path, monkeypatch):
    for key, value in {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/develop",
        "RUNNER_OS": "Linux",
        "RUNNER_ARCH": "X64",
        "RUNNER_TEMP": str(tmp_path),
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(hosted.platform, "system", lambda: "Linux")
    monkeypatch.setattr(hosted.platform, "machine", lambda: "x86_64")
    return tmp_path


@pytest.mark.parametrize(
    "key,value",
    [
        ("GITHUB_ACTIONS", "false"),
        ("RUNNER_OS", "Windows"),
        ("RUNNER_ARCH", "ARM64"),
        ("GITHUB_REF", "refs/pull/1/head"),
        ("GITHUB_EVENT_NAME", "pull_request_target"),
        ("GITHUB_EVENT_NAME", "schedule"),
    ],
)
def test_untrusted_or_unsupported_runner_never_provisions(runner, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    monkeypatch.setattr(hosted, "HostedOllama", lambda *a: pytest.fail("setup"))
    output = runner / "report.json"
    assert hosted.hosted_benchmark(BenchmarkOptions(), output) == 1
    report = json.loads(output.read_text())
    assert report["error"] == "hosted_requires_trusted_ubuntu_runner"
    assert report["benchmark"] is None


def test_push_is_only_allowed_for_explicit_validation_lane(runner, monkeypatch):
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    with pytest.raises(hosted.HostedError):
        hosted.require_runner("benchmark")
    monkeypatch.setenv("GITHUB_REF", hosted.VALIDATION_REF)
    assert hosted.require_runner("benchmark") == runner.resolve()
    with pytest.raises(hosted.HostedError):
        hosted.require_runner("worker")


@pytest.mark.parametrize(
    "event,ref,mode,allowed",
    [
        ("push", "codex/design-generation-check", "design_qualify", True),
        ("push", "codex/design-generation-check", "design_generate", False),
        ("push", "main", "design_qualify", False),
        ("schedule", "main", "design_generate", True),
        ("schedule", "develop", "design_generate", False),
        ("schedule", "main", "design_qualify", False),
        ("push", "codex/component-model-trials", "component_trial", True),
        ("push", "codex/component-model-trials", "design_generate", False),
        ("push", "develop", "component_trial", False),
        ("schedule", "main", "component_trial", False),
    ],
)
def test_hosted_design_lanes_are_scoped(runner, monkeypatch, event, ref, mode, allowed):
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_REF", "refs/heads/" + ref)
    if allowed:
        assert hosted.require_runner(mode) == runner.resolve()
    else:
        with pytest.raises(hosted.HostedError, match="trusted_ubuntu_runner"):
            hosted.require_runner(mode)


def test_server_environment_is_local_and_contains_no_github_credentials(runner, monkeypatch):
    monkeypatch.setenv("PORTFOLIO_STATE_TOKEN", "SECRET")
    monkeypatch.setenv("GITHUB_TOKEN", "SECRET")
    monkeypatch.setenv("OLLAMA_HOST", "https://remote.example")
    env = hosted.public_environment(runner)
    assert "PORTFOLIO_STATE_TOKEN" not in env and "GITHUB_TOKEN" not in env
    assert env["OLLAMA_HOST"] == "127.0.0.1:11434"
    assert env["OLLAMA_NO_CLOUD"] == "1" and env["CUDA_VISIBLE_DEVICES"] == "-1"
    assert env["OLLAMA_MODELS"] == str(runner / "models")


def test_archive_is_verified_before_extraction(runner, monkeypatch):
    body = b"trusted archive fixture"
    monkeypatch.setattr(hosted, "ARCHIVE_BYTES", len(body))
    monkeypatch.setattr(hosted, "ARCHIVE_SHA256", hashlib.sha256(body).hexdigest())
    instance = hosted.HostedOllama(runner)
    instance.root = runner
    calls = []

    def command(arguments, code):
        calls.append(arguments)
        if arguments[0] == "curl":
            (runner / "ollama.tar.zst").write_bytes(body)

    monkeypatch.setattr(instance, "command", command)
    instance.download()
    assert [args[0] for args in calls] == ["curl", "tar"]
    assert calls[1][-1] == str(runner)
    assert not (runner / "ollama.tar.zst").exists()
    monkeypatch.setattr(hosted, "ARCHIVE_SHA256", "0" * 64)
    calls.clear()
    with pytest.raises(hosted.HostedError, match="archive_integrity"):
        instance.download()
    assert [args[0] for args in calls] == ["curl"]


def test_subprocess_setup_has_a_deadline_and_no_shell(runner, monkeypatch):
    instance = hosted.HostedOllama(runner)
    instance.root = runner

    def run(arguments, **kwargs):
        assert "shell" not in kwargs and 0 < kwargs["timeout"] <= hosted.SETUP_SECONDS
        raise subprocess.TimeoutExpired(arguments, kwargs["timeout"])

    monkeypatch.setattr(hosted.subprocess, "run", run)
    with pytest.raises(hosted.HostedError, match="setup_deadline"):
        instance.command(["curl", "fixed-url"], "hosted_download_failed")


def test_model_digest_must_match_pinned_manifest(runner, monkeypatch):
    instance = hosted.HostedOllama(runner)
    instance.root = runner
    commands = []
    monkeypatch.setattr(instance, "command", lambda args, code: commands.append(args))

    class Provider:
        model_digest = "0" * 64

        def health(self):
            pass

    monkeypatch.setattr(hosted, "configured_provider", lambda config: Provider())
    with pytest.raises(hosted.HostedError, match="model_integrity"):
        instance.pull()
    assert commands == [[str(runner / "bin" / "ollama"), "pull", hosted.MODEL]]


class Runtime:
    closed = 0

    def __init__(self, directory):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        Runtime.closed += 1


def test_hosted_report_records_success_and_failure_with_cleanup(runner, monkeypatch):
    monkeypatch.setattr(hosted, "HostedOllama", Runtime)
    monkeypatch.setattr(hosted, "benchmark", lambda config, options: {"status": "passed"})
    output = runner / "benchmark.json"
    assert hosted.hosted_benchmark(BenchmarkOptions(), output) == 0
    report = json.loads(output.read_text())
    assert report["status"] == "passed" and report["stage"] == "benchmark"
    assert report["model_digest"] == hosted.MODEL_DIGEST
    closed = Runtime.closed

    def fail(*args):
        raise hosted.ProviderError("SECRET_BACKEND_BODY")

    monkeypatch.setattr(hosted, "benchmark", fail)
    assert hosted.hosted_benchmark(BenchmarkOptions(), output) == 1
    assert Runtime.closed == closed + 1
    assert "SECRET" not in output.read_text()
    assert json.loads(output.read_text())["error"] == "hosted_setup_failed"


def test_failed_setup_closes_only_owned_server_and_temp_directory(runner, monkeypatch):
    instance = hosted.HostedOllama(runner)
    stopped = []
    monkeypatch.setattr(hosted.os, "killpg", lambda pid, sig: stopped.append(pid), raising=False)
    monkeypatch.setattr(hosted.signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(instance, "download", lambda: None)

    def start():
        instance.server = SimpleNamespace(pid=1234, wait=lambda timeout: None)

    def pull():
        raise hosted.HostedError("hosted_model_pull_failed")

    monkeypatch.setattr(instance, "start", start)
    monkeypatch.setattr(instance, "pull", pull)
    with pytest.raises(hosted.HostedError):
        instance.__enter__()
    assert stopped == [1234, 1234]
    assert instance.directory is None and instance.server is None
    assert not list(runner.glob("portfolio-ollama-*"))


def test_worker_context_is_checked_before_setup(runner, monkeypatch):
    monkeypatch.setattr(
        hosted.actions, "plan", lambda mode: (_ for _ in ()).throw(SystemExit("bad context"))
    )
    monkeypatch.setattr(hosted, "HostedOllama", lambda *a: pytest.fail("setup before validation"))
    with pytest.raises(SystemExit, match="bad context"):
        hosted.hosted_worker()


def test_mock_worker_skips_download_and_local_worker_uses_profile(runner, monkeypatch):
    from portfolio_agent.config import AgentConfig, GenerationConfig

    config = AgentConfig()
    monkeypatch.setattr(hosted.actions, "plan", lambda mode: (config, []))
    monkeypatch.setattr(hosted.actions, "run", lambda mode: 7)
    monkeypatch.setattr(hosted, "HostedOllama", Runtime)
    closed = Runtime.closed
    assert hosted.hosted_worker() == 7 and Runtime.closed == closed
    config = AgentConfig(generation=hosted.generation_profile())
    assert hosted.hosted_worker() == 7 and Runtime.closed == closed + 1
    config = AgentConfig(generation=GenerationConfig(provider="ollama", model="unqualified"))
    with pytest.raises(hosted.HostedError, match="profile_mismatch"):
        hosted.hosted_worker()


def test_workflow_is_bounded_and_has_no_automatic_production_trigger():
    path = Path(__file__).resolve().parents[1] / ".github/workflows/provider-benchmark.yml"
    value = path.read_text()
    assert "pull_request" not in value and "schedule:" not in value
    assert "branches: [codex/hosted-inference-check]" in value
    assert "timeout-minutes: 25" in value and "retention-days: 1" in value
    assert "secrets." not in value and "persist-credentials: false" in value
    assert "contents: read" in value
