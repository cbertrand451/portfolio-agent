"""Explicit loopback-only inference. No proxies, redirects, credentials or downloads."""

import http.client
import json
import re
import socket
import time
from threading import Timer
from urllib.parse import urlsplit

from .config import GenerationConfig
from .content_models import ProviderIdentity
from .evidence import json_object
from .providers import ProviderError

MAX_HTTP_BYTES = 512 * 1024


def _json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


class LocalTransport:
    def __init__(self, endpoint, monotonic=time.monotonic):
        self.endpoint = GenerationConfig.local_endpoint(endpoint)
        self.monotonic = monotonic

    def request(self, method, path, payload, deadline, max_bytes):
        def remaining():
            value = deadline - self.monotonic()
            if value <= 0:
                raise ProviderError("provider_deadline_exceeded")
            return value

        parsed = urlsplit(self.endpoint)
        connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=remaining())
        watchdog = None
        try:
            # Connect directly to a normalized literal loopback address, bypassing proxy env vars.
            connection.connect()
            sock = connection.sock

            def interrupt():
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

            # Enforce the overall deadline even if headers/body arrive a byte at a time.
            watchdog = Timer(remaining(), interrupt)
            watchdog.daemon = True
            watchdog.start()
            sock.settimeout(remaining())
            body = None if payload is None else _json(payload)
            if body is not None and len(body) > MAX_HTTP_BYTES:
                raise ProviderError("provider_request_too_large")
            connection.request(
                method,
                path,
                body=body,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            sock.settimeout(remaining())
            response = connection.getresponse()
            if response.status != 200:
                code = {404: "provider_model_or_endpoint_not_found", 503: "provider_unavailable"}
                raise ProviderError(code.get(response.status, "provider_http_error"))
            if (
                response.getheader("Content-Type", "").split(";", 1)[0].lower()
                != "application/json"
                or response.getheader("Content-Encoding", "identity").lower() != "identity"
            ):
                raise ProviderError("provider_invalid_envelope")
            size = response.getheader("Content-Length")
            if size is not None and (not size.isascii() or not size.isdecimal()):
                raise ProviderError("provider_invalid_envelope")
            if size is not None and int(size) > max_bytes:
                raise ProviderError("provider_response_too_large")
            chunks, total = [], 0
            while True:
                if response.isclosed():
                    break
                sock.settimeout(remaining())
                chunk = response.read1(min(8192, max_bytes + 1 - total))
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ProviderError("provider_response_too_large")
                chunks.append(chunk)
            remaining()
            if response.length not in (None, 0):
                raise ProviderError("provider_invalid_envelope")
            value = json.loads(b"".join(chunks).decode("utf-8"), object_pairs_hook=json_object)
            if not isinstance(value, dict):
                raise ValueError("object required")
            return value
        except TimeoutError:
            raise ProviderError("provider_deadline_exceeded") from None
        except (OSError, http.client.HTTPException):
            remaining()
            raise ProviderError("provider_connection_failed") from None
        except (ValueError, TypeError, RecursionError):
            raise ProviderError("provider_invalid_envelope") from None
        finally:
            if watchdog is not None:
                watchdog.cancel()
            connection.close()


def _ollama_name(value):
    return value if ":" in value.rsplit("/", 1)[-1] else value + ":latest"


class LocalProvider:
    def __init__(self, config, transport=None, monotonic=time.monotonic):
        self.config = config
        port = 11434 if config.provider == "ollama" else 8080
        self.endpoint = config.endpoint or f"http://127.0.0.1:{port}"
        self.transport = transport or LocalTransport(self.endpoint, monotonic)
        self.monotonic = monotonic
        self.last_metrics = {}
        self.model_digest = None
        self.identity = ProviderIdentity(
            name=config.provider,
            kind="local_model",
            model=config.model,
            contract=f"{config.provider}-structured-selection-v1",
        )

    def health(self, deadline=None):
        self.model_digest = None
        deadline = (
            deadline if deadline is not None else self.monotonic() + self.config.timeout_seconds
        )
        if self.config.provider == "ollama":
            result = self.transport.request("GET", "/api/tags", None, deadline, MAX_HTTP_BYTES)
            items, key, name_key = result.get("models"), "models", "name"
        else:
            result = self.transport.request("GET", "/health", None, deadline, MAX_HTTP_BYTES)
            if result.get("status") != "ok":
                raise ProviderError("provider_unavailable")
            result = self.transport.request("GET", "/v1/models", None, deadline, MAX_HTTP_BYTES)
            items, key, name_key = result.get("data"), "data", "id"
        if not isinstance(items, list) or len(items) > 1000:
            raise ProviderError("provider_invalid_envelope")
        names = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get(name_key), str):
                raise ProviderError("provider_invalid_envelope")
            if item.get("remote_host") or item.get("remote_model"):
                continue
            names.append(item[name_key])
            matches = (
                _ollama_name(item[name_key]) == _ollama_name(self.config.model)
                if key == "models"
                else item[name_key] == self.config.model
            )
            if matches:
                value = item.get("digest")
                self.model_digest = (
                    value
                    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value)
                    else None
                )
        model = self.config.model
        if key == "models":
            names, model = [_ollama_name(name) for name in names], _ollama_name(model)
        if model not in names:
            raise ProviderError("provider_model_not_available")
        return {"status": "ready", "provider": self.identity.model_dump()}

    def benchmark_metadata(self, deadline):
        self.health(deadline)
        version = None
        if self.config.provider == "ollama":
            value = self.transport.request("GET", "/api/version", None, deadline, 8192).get(
                "version"
            )
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9.+_-]{1,100}", value):
                version = value
        return {"backend_version": version, "model_digest": self.model_digest}

    def generate_structured(self, request, schema):
        self.last_metrics = {}
        deadline = self.monotonic() + self.config.timeout_seconds
        self.health(deadline)
        prompt = request.model_dump_json()
        if len(prompt.encode()) > self.config.max_context_bytes:
            raise ProviderError("provider_request_too_large")
        if self.config.provider == "ollama":
            path = "/api/generate"
            payload = {
                "model": self.config.model,
                "system": request.instructions,
                "prompt": prompt,
                "format": schema,
                "stream": False,
                "keep_alive": 0,
                "options": {
                    "temperature": 0,
                    "seed": 0,
                    "num_predict": self.config.max_output_tokens,
                    "num_ctx": self.config.context_tokens,
                },
            }
            if self.config.ollama_gpu_layers is not None:
                payload["options"]["num_gpu"] = self.config.ollama_gpu_layers
        else:
            path = "/v1/chat/completions"
            payload = {
                "model": self.config.model,
                "stream": False,
                "temperature": 0,
                "seed": 0,
                "max_tokens": self.config.max_output_tokens,
                "messages": [
                    {"role": "system", "content": request.instructions},
                    {"role": "user", "content": prompt},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {
                        "name": "portfolio_draft_plan",
                        "strict": True,
                        "schema": schema,
                    },
                },
            }
        cap = min(MAX_HTTP_BYTES, self.config.max_response_bytes * 6 + 16384)
        result = self.transport.request("POST", path, payload, deadline, cap)
        if self.config.provider == "ollama":
            self.last_metrics = {
                key: result[key]
                for key in (
                    "total_duration",
                    "load_duration",
                    "prompt_eval_count",
                    "prompt_eval_duration",
                    "eval_count",
                    "eval_duration",
                )
                if type(result.get(key)) is int and 0 <= result[key] <= 10**15
            }
        if self.config.provider == "ollama":
            if (
                result.get("done") is not True
                or result.get("done_reason") != "stop"
                or not isinstance(result.get("model"), str)
                or _ollama_name(result["model"]) != _ollama_name(self.config.model)
            ):
                raise ProviderError("provider_incomplete_or_mismatched_result")
            content = result.get("response")
        else:
            choices = result.get("choices")
            if (
                not isinstance(choices, list)
                or len(choices) != 1
                or not isinstance(choices[0], dict)
            ):
                raise ProviderError("provider_invalid_envelope")
            choice = choices[0]
            message = choice.get("message")
            if (
                choice.get("finish_reason") != "stop"
                or not isinstance(message, dict)
                or message.get("role") != "assistant"
                or message.get("tool_calls")
                or message.get("refusal")
            ):
                raise ProviderError("provider_incomplete_or_mismatched_result")
            content = message.get("content")
        if not isinstance(content, str):
            raise ProviderError("provider_invalid_envelope")
        value = content.encode("utf-8")
        if len(value) > self.config.max_response_bytes:
            raise ProviderError("provider_response_too_large")
        return value
