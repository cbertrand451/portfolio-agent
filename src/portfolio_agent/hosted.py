"""Explicit ephemeral GitHub Ubuntu inference; no laptop service or system installation."""

import argparse
import hashlib
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from . import actions
from .benchmarks import CASES, SAFE_ERRORS, BenchmarkOptions, benchmark
from .config import GenerationConfig
from .local_providers import LocalTransport
from .providers import ProviderError, configured_provider

OLLAMA_VERSION = "0.40.19"
ARCHIVE_SHA256 = "8eb99f9dd91c82f4c51a2c891415bfbdf07bd43f627d82514c47dfd613d2070f"
ARCHIVE_BYTES = 1649689331
ARCHIVE_URL = f"https://github.com/ollama/ollama/releases/download/v{OLLAMA_VERSION}/ollama-linux-amd64.tar.zst"
MODEL = "qwen2.5:1.5b"
MODEL_DIGEST = "65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b"
SETUP_SECONDS = 600
VALIDATION_REF = "refs/heads/codex/hosted-inference-check"
HOSTED_ERRORS = frozenset(
    """
hosted_requires_trusted_ubuntu_runner hosted_runner_temp_unavailable
hosted_setup_deadline_exceeded hosted_download_failed hosted_archive_integrity_failed
hosted_extract_failed hosted_port_already_in_use hosted_server_start_failed
hosted_server_version_mismatch hosted_server_not_ready hosted_model_pull_failed
hosted_model_integrity_failed hosted_invalid_temp_directory hosted_worker_profile_mismatch
""".split()
)


class HostedError(Exception):
    """Fixed safe setup codes; backend logs are never report artifacts."""


def generation_profile():
    return GenerationConfig(
        provider="ollama",
        model=MODEL,
        endpoint="http://127.0.0.1:11434",
        ollama_gpu_layers=0,
        context_tokens=8192,
        max_output_tokens=2048,
        max_facts=24,
        max_claims=12,
        timeout_seconds=180.0,
    )


def require_runner(mode):
    event = os.environ.get("GITHUB_EVENT_NAME")
    ref = os.environ.get("GITHUB_REF", "")
    if (
        os.environ.get("GITHUB_ACTIONS") != "true"
        or os.environ.get("RUNNER_OS") != "Linux"
        or os.environ.get("RUNNER_ARCH") != "X64"
        or platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or not ref.startswith("refs/heads/")
        or event not in {"workflow_dispatch", "push", "schedule"}
        or (
            event == "push"
            and not (
                (mode == "benchmark" and ref == VALIDATION_REF)
                or (mode == "design_qualify" and ref == "refs/heads/codex/design-generation-check")
                or (mode == "component_trial" and ref == "refs/heads/codex/component-model-trials")
            )
        )
        or (event == "schedule" and not (mode == "design_generate" and ref == "refs/heads/main"))
    ):
        raise HostedError("hosted_requires_trusted_ubuntu_runner")
    directory = Path(os.environ.get("RUNNER_TEMP", "")).resolve(strict=True)
    if not directory.is_dir() or not os.environ.get("RUNNER_TEMP"):
        raise HostedError("hosted_runner_temp_unavailable")
    return directory


def public_environment(root):
    env = {
        key: value
        for key, value in os.environ.items()
        if not any(part in key.upper() for part in ("TOKEN", "SECRET", "PASSWORD", "API_KEY"))
    }
    env.update(
        OLLAMA_HOST="127.0.0.1:11434",
        OLLAMA_MODELS=str(root / "models"),
        OLLAMA_NO_CLOUD="1",
        OLLAMA_NUM_PARALLEL="1",
        OLLAMA_MAX_LOADED_MODELS="1",
        OLLAMA_KEEP_ALIVE="0",
        CUDA_VISIBLE_DEVICES="-1",
    )
    return env


class HostedOllama:
    def __init__(self, runner_temp):
        self.runner_temp = runner_temp.resolve()
        self.directory = None
        self.root = None
        self.server = None
        self.log = None
        self.deadline = time.monotonic() + SETUP_SECONDS

    def remaining(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise HostedError("hosted_setup_deadline_exceeded")
        return remaining

    def command(self, arguments, code):
        try:
            result = subprocess.run(
                arguments,
                stdin=subprocess.DEVNULL,
                stdout=self.log,
                stderr=self.log,
                env=public_environment(self.root),
                timeout=self.remaining(),
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise HostedError("hosted_setup_deadline_exceeded") from None
        except OSError:
            raise HostedError(code) from None
        if result.returncode:
            raise HostedError(code)

    def download(self):
        archive = self.root / "ollama.tar.zst"
        self.command(
            [
                "curl",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--connect-timeout",
                "15",
                "--max-time",
                str(max(1, int(self.remaining()))),
                "--max-filesize",
                str(ARCHIVE_BYTES),
                "--output",
                str(archive),
                ARCHIVE_URL,
            ],
            "hosted_download_failed",
        )
        if archive.stat().st_size != ARCHIVE_BYTES:
            raise HostedError("hosted_archive_integrity_failed")
        digest = hashlib.sha256()
        with archive.open("rb") as stream:
            while value := stream.read(1024 * 1024):
                self.remaining()
                digest.update(value)
        if digest.hexdigest() != ARCHIVE_SHA256:
            raise HostedError("hosted_archive_integrity_failed")
        # Extract only the verified upstream archive into this owned temporary directory.
        self.command(
            ["tar", "--zstd", "-xf", str(archive), "-C", str(self.root)], "hosted_extract_failed"
        )
        archive.unlink()

    def start(self):
        with socket.socket() as probe:
            probe.settimeout(0.2)
            if probe.connect_ex(("127.0.0.1", 11434)) == 0:
                raise HostedError("hosted_port_already_in_use")
        self.server = subprocess.Popen(
            [str(self.root / "bin" / "ollama"), "serve"],
            stdin=subprocess.DEVNULL,
            stdout=self.log,
            stderr=self.log,
            env=public_environment(self.root),
            start_new_session=True,
        )
        ready_deadline = min(self.deadline, time.monotonic() + 30)
        transport = LocalTransport("http://127.0.0.1:11434")
        while time.monotonic() < ready_deadline:
            if self.server.poll() is not None:
                raise HostedError("hosted_server_start_failed")
            try:
                result = transport.request(
                    "GET", "/api/version", None, min(ready_deadline, time.monotonic() + 1), 8192
                )
                if result.get("version") != OLLAMA_VERSION:
                    raise HostedError("hosted_server_version_mismatch")
                return
            except ProviderError:
                time.sleep(0.2)
        raise HostedError("hosted_server_not_ready")

    def pull(self):
        self.command([str(self.root / "bin" / "ollama"), "pull", MODEL], "hosted_model_pull_failed")
        policy = generation_profile().model_copy(
            update={"timeout_seconds": min(10, self.remaining())}
        )
        provider = configured_provider(policy)
        provider.health()
        if provider.model_digest != MODEL_DIGEST:
            raise HostedError("hosted_model_integrity_failed")

    def __enter__(self):
        try:
            self.directory = TemporaryDirectory(prefix="portfolio-ollama-", dir=self.runner_temp)
            self.root = Path(self.directory.name).resolve()
            if self.root.parent != self.runner_temp:
                raise HostedError("hosted_invalid_temp_directory")
            self.log = (self.root / "setup.log").open("wb")
            self.download()
            self.start()
            self.pull()
            return self
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.server is not None:
            try:
                try:
                    os.killpg(self.server.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                self.server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(self.server.pid, signal.SIGKILL)
                self.server.wait(timeout=5)
            finally:
                # Stop any remaining model runner in the session created by this helper.
                try:
                    os.killpg(self.server.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.server = None
        if self.log is not None:
            self.log.close()
            self.log = None
        if self.directory is not None:
            # Only the directory created and checked above is removed.
            self.directory.cleanup()
            self.directory = None

    def __exit__(self, *args):
        self.close()


def hosted_benchmark(options, output):
    started = time.perf_counter()
    report = {
        "schema_version": 1,
        "contract": "portfolio-hosted-benchmark-v1",
        "status": "failed",
        "stage": "setup",
        "ollama_version": OLLAMA_VERSION,
        "archive_sha256": ARCHIVE_SHA256,
        "model": MODEL,
        "model_digest": MODEL_DIGEST,
        "runner": {"os": os.environ.get("RUNNER_OS"), "arch": os.environ.get("RUNNER_ARCH")},
        "code_revision": os.environ.get("GITHUB_SHA"),
        "workflow_ref": os.environ.get("GITHUB_REF"),
        "benchmark": None,
    }
    try:
        directory = require_runner("benchmark")
        with HostedOllama(directory):
            report["setup_elapsed_seconds"] = round(time.perf_counter() - started, 3)
            report["stage"] = "benchmark"
            report["benchmark"] = benchmark(generation_profile(), options)
            report["status"] = report["benchmark"]["status"]
    except (HostedError, ProviderError) as error:
        code = str(error)
        report["error"] = code if code in HOSTED_ERRORS | SAFE_ERRORS else "hosted_setup_failed"
    except (OSError, ValueError, subprocess.SubprocessError):
        report["error"] = "hosted_setup_failed"
    report["total_elapsed_seconds"] = round(time.perf_counter() - started, 3)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {"status": report["status"], "stage": report["stage"], "error": report.get("error")}
        )
    )
    return 0 if report["status"] == "passed" else 1


def hosted_worker():
    directory = require_runner("worker")
    config, _ = actions.plan("worker")
    if config.generation.provider == "mock":
        return actions.run("worker")
    policy = config.generation
    if (
        policy.provider != "ollama"
        or policy.model != MODEL
        or policy.ollama_gpu_layers != 0
        or policy.endpoint not in {None, "http://127.0.0.1:11434"}
        or policy.context_tokens > 8192
        or policy.max_output_tokens > 2048
    ):
        raise HostedError("hosted_worker_profile_mismatch")
    with HostedOllama(directory):
        return actions.run("worker")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Explicit GitHub-hosted CPU inference")
    commands = parser.add_subparsers(dest="mode", required=True)
    bench = commands.add_parser("benchmark")
    bench.add_argument("--cases", nargs="+", choices=CASES, default=["python_cli"])
    bench.add_argument("--repetitions", type=int, choices=(1, 2), default=1)
    bench.add_argument("--output", type=Path, required=True)
    commands.add_parser("worker")
    args = parser.parse_args(argv)
    try:
        if args.mode == "benchmark":
            return hosted_benchmark(
                BenchmarkOptions(
                    cases=tuple(args.cases),
                    repetitions=args.repetitions,
                    budget_seconds=600.0,
                ),
                args.output,
            )
        return hosted_worker()
    except (HostedError, ProviderError):
        parser.exit(2, "error: hosted inference setup failed; inspect runner configuration\n")


if __name__ == "__main__":
    sys.exit(main())
