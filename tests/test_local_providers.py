import json
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from pydantic import ValidationError

from portfolio_agent.analysis import LocalAnalyzer
from portfolio_agent.cli import main
from portfolio_agent.config import AgentConfig, GenerationConfig
from portfolio_agent.content_models import DraftRequest, DraftSource
from portfolio_agent.generation import (
    GenerationError,
    build_request,
    generate_preview,
    selection_schema,
)
from portfolio_agent.local_providers import LocalProvider, LocalTransport
from portfolio_agent.providers import MockProvider, ProviderError, configured_provider


@pytest.fixture
def sample(tmp_path):
    (tmp_path / "app.py").write_text("def main():\n    pass\n", encoding="utf-8")
    report = LocalAnalyzer().inspect(tmp_path, "owner/project")
    source = DraftSource(
        kind="analysis_file",
        repository=report.repository,
        report_sha256="a" * 64,
        analysis_input_sha256=report.input_sha256,
        targets=("card", "case_study"),
    )
    return report, source


class FakeTransport:
    def __init__(self, kind, content=None):
        self.kind, self.content, self.calls = kind, content, []

    def request(self, method, path, payload, deadline, max_bytes):
        self.calls.append((method, path, payload, deadline, max_bytes))
        if path == "/api/tags":
            return {"models": [{"name": "fixture:latest"}]}
        if path == "/health":
            return {"status": "ok"}
        if path == "/v1/models":
            return {"data": [{"id": "fixture"}]}
        if self.kind == "ollama":
            return {
                "model": "fixture:latest",
                "response": self.content,
                "done": True,
                "done_reason": "stop",
            }
        return {
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "role": "assistant",
                        "content": self.content,
                    },
                }
            ]
        }


@pytest.mark.parametrize("kind", ["ollama", "llama_cpp"])
def test_local_provider_payload_and_validated_preview(sample, kind):
    report, source = sample
    config = GenerationConfig(provider=kind, model="fixture", timeout_seconds=30)
    transport = FakeTransport(kind)
    provider = LocalProvider(config, transport)
    request = build_request(report, source, config, provider)
    transport.content = MockProvider().generate_structured(request, {}).decode()
    draft = generate_preview(report, source, config, provider)
    assert draft.provider.kind == "local_model" and draft.provider.model == "fixture"
    assert "Mock output" not in draft.model_dump_json()
    assert "fixed evidence templates" in draft.limitations[0]
    assert draft.summary and draft.sections and len(draft.clarification_questions) == 8
    assert provider.health()["status"] == "ready"
    post = next(call for call in transport.calls if call[0] == "POST")
    payload = post[2]
    assert payload["model"] == "fixture" and payload["stream"] is False
    if kind == "ollama":
        assert payload["format"] == selection_schema(request)
        assert payload["options"]["num_predict"] == 2048
        prompt = payload["prompt"]
        assert post[1] == "/api/generate"
    else:
        assert payload["response_format"]["json_schema"]["schema"] == selection_schema(request)
        assert payload["max_tokens"] == 2048 and "tools" not in payload
        prompt = payload["messages"][1]["content"]
        assert post[1] == "/v1/chat/completions"
    assert json.loads(prompt)["request_sha256"] == draft.request_sha256
    # Preflight and inference share one absolute deadline.
    assert len({c[3] for c in transport.calls[: (2 if kind == "ollama" else 3)]}) == 1


@pytest.mark.parametrize("kind", ["ollama", "llama_cpp"])
def test_models_must_be_available_and_failures_are_safe(kind, sample):
    config = GenerationConfig(provider=kind, model="missing")
    transport = FakeTransport(kind)
    provider = LocalProvider(config, transport)
    with pytest.raises(ProviderError, match="provider_model_not_available"):
        provider.health()
    report, source = sample
    with pytest.raises(GenerationError, match="^provider_model_not_available$"):
        generate_preview(report, source, config, provider)
    assert not any(c[0] == "POST" for c in transport.calls)


@pytest.mark.parametrize(
    "kind,change,code",
    [
        ("ollama", lambda r: r.update(done=False), "provider_incomplete_or_mismatched_result"),
        (
            "ollama",
            lambda r: r.update(done_reason="length"),
            "provider_incomplete_or_mismatched_result",
        ),
        ("ollama", lambda r: r.update(model="other"), "provider_incomplete_or_mismatched_result"),
        ("ollama", lambda r: r.update(response=None), "provider_invalid_envelope"),
        ("ollama", lambda r: r.update(response="x" * 32769), "provider_response_too_large"),
        ("llama_cpp", lambda r: r.update(choices=[]), "provider_invalid_envelope"),
        (
            "llama_cpp",
            lambda r: r["choices"][0].update(finish_reason="length"),
            "provider_incomplete_or_mismatched_result",
        ),
        (
            "llama_cpp",
            lambda r: r["choices"][0]["message"].update(tool_calls=[{}]),
            "provider_incomplete_or_mismatched_result",
        ),
    ],
)
def test_generation_envelopes_are_strict(sample, kind, change, code):
    class Changed(FakeTransport):
        def request(self, *args):
            result = super().request(*args)
            if args[0] == "POST":
                change(result)
            return result

    report, source = sample
    config = GenerationConfig(provider=kind, model="fixture")
    with pytest.raises(GenerationError, match=f"^{code}$"):
        generate_preview(report, source, config, LocalProvider(config, Changed(kind, "{}")))


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1:1234",
        "http://example.com:1234",
        "http://127.0.0.2:1234",
        "http://127.0.0.1:1234/api",
        "http://user:pass@127.0.0.1:1234",
        "http://localhost",
        "http://localhost:0",
        "http://localhost:65536",
        "http://localhost:1234?x=y",
        "http://localhost:1234#secret",
    ],
)
def test_only_explicit_loopback_endpoints_are_accepted(endpoint):
    with pytest.raises(ValidationError):
        GenerationConfig(provider="ollama", model="fixture", endpoint=endpoint)


def test_config_defaults_and_identity():
    assert isinstance(configured_provider(GenerationConfig()), MockProvider)
    for value in (
        {"provider": "ollama"},
        {"provider": "mock", "model": "fixture"},
        {"provider": "ollama", "model": "fixture-cloud"},
        {"context_tokens": 1024, "max_output_tokens": 2048},
    ):
        with pytest.raises(ValidationError):
            GenerationConfig(**value)
    config = GenerationConfig(provider="ollama", model="fixture", endpoint="http://localhost:1234/")
    assert config.endpoint == "http://127.0.0.1:1234"
    assert LocalProvider(config).endpoint == config.endpoint
    assert LocalProvider(GenerationConfig(provider="llama_cpp", model="alias")).endpoint.endswith(
        ":8080"
    )
    assert GenerationConfig.model_validate_json(config.model_dump_json()) == config


@contextmanager
def server(handler):
    instance = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{instance.server_port}"
    finally:
        instance.shutdown()
        instance.server_close()
        thread.join(timeout=2)


class Handler(BaseHTTPRequestHandler):
    body = b'{"status":"ok"}'
    status = 200
    content_type = "application/json"

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(self.status)
        self.send_header("Content-Type", self.content_type)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)


def test_transport_direct_loopback_json_and_no_environment_credentials(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("GITHUB_TOKEN", "SECRET")
    with server(Handler) as endpoint:
        result = LocalTransport(endpoint).request(
            "GET", "/health", None, time.monotonic() + 2, 1024
        )
    assert result == {"status": "ok"}


@pytest.mark.parametrize(
    "body,status,content_type,cap,code",
    [
        (b"SECRET", 302, "application/json", 1024, "provider_http_error"),
        (b"SECRET", 404, "application/json", 1024, "provider_model_or_endpoint_not_found"),
        (b"SECRET", 503, "application/json", 1024, "provider_unavailable"),
        (b"x" * 100, 200, "application/json", 50, "provider_response_too_large"),
        (b"SECRET", 200, "text/plain", 1024, "provider_invalid_envelope"),
        (b"SECRET", 200, "application/json", 1024, "provider_invalid_envelope"),
        (b'{"a":1,"a":2}', 200, "application/json", 1024, "provider_invalid_envelope"),
        (b"[]", 200, "application/json", 1024, "provider_invalid_envelope"),
    ],
)
def test_transport_rejects_unsafe_responses(body, status, content_type, cap, code):
    class Response(Handler):
        pass

    Response.body, Response.status, Response.content_type = body, status, content_type
    with server(Response) as endpoint:
        with pytest.raises(ProviderError, match=f"^{code}$"):
            LocalTransport(endpoint).request("GET", "/health", None, time.monotonic() + 2, cap)


def test_slow_headers_cannot_extend_deadline():
    class Slow(Handler):
        def do_GET(self):
            try:
                for value in b"HTTP/1.0 200 OK\r\nContent-Type: application/json\r\n\r\n{}":
                    self.wfile.write(bytes([value]))
                    self.wfile.flush()
                    time.sleep(0.02)
            except OSError:
                pass

    with server(Slow) as endpoint:
        start = time.monotonic()
        with pytest.raises(ProviderError, match="provider_deadline_exceeded"):
            LocalTransport(endpoint).request("GET", "/health", None, start + 0.15, 1024)
        assert time.monotonic() - start < 1


def test_connection_refused_is_safe(monkeypatch):
    def refused(self):
        raise ConnectionRefusedError("SECRET")

    monkeypatch.setattr(
        "portfolio_agent.local_providers.http.client.HTTPConnection.connect", refused
    )
    with pytest.raises(ProviderError, match="^provider_connection_failed$"):
        LocalTransport("http://127.0.0.1:1").request(
            "GET", "/health", None, time.monotonic() + 1, 1024
        )


def test_health_cli_is_state_free(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])
    assert main(["provider-health"]) == 0
    assert json.loads(capsys.readouterr().out)["provider"]["kind"] == "mock"
    assert not AgentConfig().state_path.exists()
    with pytest.raises(SystemExit):
        main(["--state", "unused.sqlite3", "provider-health"])


@pytest.mark.parametrize("kind", ["ollama", "llama_cpp"])
def test_real_http_preview_and_health_cli(sample, tmp_path, monkeypatch, capsys, kind):
    class Inference(Handler):
        def send_json(self, value):
            self.body = json.dumps(value).encode()
            super().do_GET()

        def do_GET(self):
            assert self.headers.get("Authorization") is None
            if self.path == "/api/tags":
                self.send_json({"models": [{"name": "fixture:latest"}]})
            elif self.path == "/v1/models":
                self.send_json({"data": [{"id": "fixture"}]})
            else:
                assert self.path == "/health"
                self.send_json({"status": "ok"})

        def do_POST(self):
            assert self.headers.get("Authorization") is None
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompt = payload["prompt"] if kind == "ollama" else payload["messages"][1]["content"]
            request = DraftRequest.model_validate_json(prompt)
            content = MockProvider().generate_structured(request, {}).decode()
            if kind == "ollama":
                self.send_json(
                    {
                        "model": "fixture:latest",
                        "done": True,
                        "done_reason": "stop",
                        "response": content,
                    }
                )
            else:
                self.send_json(
                    {
                        "choices": [
                            {
                                "finish_reason": "stop",
                                "message": {
                                    "role": "assistant",
                                    "content": content,
                                },
                            }
                        ]
                    }
                )

    monkeypatch.setattr("portfolio_agent.logging.logger.handlers", [])
    with server(Inference) as endpoint:
        config = GenerationConfig(provider=kind, model="fixture", endpoint=endpoint)
        draft = generate_preview(*sample, config)
        assert draft.provider.name == kind and draft.summary
        config_path = tmp_path / "config.json"
        config_path.write_text(AgentConfig(generation=config).model_dump_json(), encoding="utf-8")
        assert main(["--config", str(config_path), "provider-health"]) == 0
        assert json.loads(capsys.readouterr().out)["provider"]["name"] == kind


def test_health_rejects_remote_and_malformed_model_lists():
    class Remote(FakeTransport):
        def request(self, *args):
            return {"models": [{"name": "fixture", "remote_host": "https://remote.example"}]}

    config = GenerationConfig(provider="ollama", model="fixture")
    with pytest.raises(ProviderError, match="provider_model_not_available"):
        LocalProvider(config, Remote("ollama")).health()
    for value in ({"models": None}, {"models": [{}]}):

        class Invalid(FakeTransport):
            def request(self, *args, value=value):
                return value

        with pytest.raises(ProviderError, match="provider_invalid_envelope"):
            LocalProvider(config, Invalid("ollama")).health()


def test_ollama_cpu_option_metadata_and_metrics(sample):
    class Measured(FakeTransport):
        def request(self, *args):
            if args[1] == "/api/version":
                return {"version": "1.2.3"}
            result = super().request(*args)
            if args[1] == "/api/tags":
                result["models"][0]["digest"] = "a" * 64
            if args[0] == "POST":
                result.update(
                    eval_count=42, load_duration=1000, total_duration=-1, prompt_eval_count=True
                )
            return result

    config = GenerationConfig(provider="ollama", model="fixture", ollama_gpu_layers=0)
    transport = Measured("ollama")
    provider = LocalProvider(config, transport)
    assert provider.benchmark_metadata(time.monotonic() + 5) == {
        "backend_version": "1.2.3",
        "model_digest": "a" * 64,
    }
    request = build_request(*sample, config, provider)
    transport.content = MockProvider().generate_structured(request, {}).decode()
    generate_preview(*sample, config, provider)
    payload = next(c[2] for c in transport.calls if c[0] == "POST")
    assert payload["options"]["num_gpu"] == 0
    assert provider.last_metrics == {"load_duration": 1000, "eval_count": 42}
    for settings in (
        {"provider": "mock", "ollama_gpu_layers": 0},
        {"provider": "ollama", "model": "fixture", "ollama_gpu_layers": -1},
    ):
        with pytest.raises(ValidationError):
            GenerationConfig(**settings)
