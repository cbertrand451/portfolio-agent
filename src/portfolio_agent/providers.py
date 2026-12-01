"""Provider boundary: bounded structured selections, no tool or publication authority."""

import json
from typing import Protocol

from .content_models import DraftRequest, ProviderIdentity


class ProviderError(Exception):
    """Safe fixed transport/backend failure codes."""


def configured_provider(config):
    if config.provider == "mock":
        return MockProvider()
    from .local_providers import LocalProvider

    return LocalProvider(config)


def provider_health(config):
    provider = configured_provider(config)
    if isinstance(provider, MockProvider):
        return {"status": "ready", "provider": provider.identity.model_dump()}
    return provider.health()


class ContentProvider(Protocol):
    identity: ProviderIdentity

    def generate_structured(self, request: DraftRequest, schema: dict) -> bytes: ...


class MockProvider:
    """Offline deterministic fixture. Never downloads a model or calls a service."""

    identity = ProviderIdentity(
        name="deterministic-mock", kind="mock", contract="mock-content-provider-v1"
    )

    def generate_structured(self, request: DraftRequest, schema: dict) -> bytes:
        summary = [
            fact.id for fact in request.facts if fact.kind in {"project", "language_inventory"}
        ][: min(3, request.limits.max_claims)]
        used, remaining = set(summary), request.limits.max_claims - len(summary)
        sections = []
        for key, kinds in (
            ("overview", {"project", "language_inventory"}),
            ("technical_stack", {"dependency", "entry_point"}),
            ("structure", {"structure"}),
        ):
            if "case_study" not in request.source.targets:
                break
            selected = [
                fact.id for fact in request.facts if fact.id not in used and fact.kind in kinds
            ][:remaining]
            if selected:
                sections.append({"key": key, "fact_ids": selected})
                used.update(selected)
                remaining -= len(selected)
        return json.dumps(
            {
                "schema_version": 1,
                "request_sha256": request.request_sha256,
                "summary_fact_ids": summary,
                "sections": sections,
                "clarification_fields": request.unknown_fields,
            },
            separators=(",", ":"),
        ).encode()
