"""Versionable visual reference decisions, alongside the immutable artwork library."""

import json
import os
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator

from .artwork import ArtworkLibrary, identity
from .config import RepositoryName
from .content_models import Digest
from .evidence import Record, json_object
from .pages import PageError, _bounded_file, _safe_directory
from .pixel_drawing import Color


class VisualReference(Record):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{0,59}$")
    kind: Literal["artwork", "palette", "animation", "rule", "feedback"]
    project: RepositoryName | None = None
    description: str = Field(min_length=1, max_length=2000)
    tags: tuple[str, ...] = Field(default=(), max_length=16)
    colors: tuple[Color, ...] = Field(default=(), max_length=64)
    asset_ids: tuple[Digest, ...] = Field(default=(), max_length=8)
    source: str = Field(default="", max_length=1000)
    source_sha256: Digest | None = None
    permission: Literal["inspiration_only", "portfolio_use_declared"] = "inspiration_only"
    status: Literal["unreviewed", "accepted", "rejected"] = "unreviewed"
    decision_note: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def meaningful(self):
        if any(len(tag) > 60 for tag in self.tags):
            raise ValueError("tag too long")
        if self.kind == "palette" and not self.colors:
            raise ValueError("palette colors required")
        if self.status != "unreviewed" and not self.decision_note.strip():
            raise ValueError("reference decision needs a note")
        return self


class ReferenceRevision(Record):
    item: VisualReference
    previous: Digest | None = None
    actor: Literal["trusted_cli", "agent_proposal"] = "agent_proposal"

    @model_validator(mode="after")
    def decision(self):
        if self.actor == "agent_proposal" and self.item.status != "unreviewed":
            raise ValueError("agent proposals cannot approve references")
        return self


class ReferenceCatalog(Record):
    contract: Literal["pixel-visual-memory-v1"] = "pixel-visual-memory-v1"
    history: tuple[ReferenceRevision, ...] = Field(default=(), max_length=512)

    @model_validator(mode="after")
    def chain(self):
        latest = {}
        for revision in self.history:
            key = (revision.item.project, revision.item.key)
            if revision.previous != latest.get(key):
                raise ValueError("broken reference history")
            latest[key] = identity(revision.model_dump(mode="json"))
        return self

    @property
    def revision(self):
        return identity(self.model_dump(mode="json"))


class VisualMemory:
    def __init__(self, root):
        self.root = root.absolute()
        if any(
            p.casefold() in {"..", ".git", ".agents", ".codex", ".ssh", ".aws"}
            for p in self.root.parts
        ):
            raise PageError("visual_memory_unsafe_path")

    def read(self):
        _safe_directory(self.root)
        return ReferenceCatalog.model_validate(
            json.loads(
                _bounded_file(self.root / "catalog.json", 1024 * 1024),
                object_pairs_hook=json_object,
            )
        )

    def initialize(self):
        _safe_directory(self.root, create=True)
        path = self.root / "catalog.json"
        with path.open("xb") as stream:
            stream.write(ReferenceCatalog().model_dump_json(indent=2).encode())
        return self.read()

    def append(self, item, revision, *, decision=False):
        if item.status != "unreviewed" and not decision:
            raise PageError("visual_memory_explicit_decision_required")
        _safe_directory(self.root)
        lock = self.root / ".catalog-lock"
        try:
            stream = lock.open("xb")
        except FileExistsError:
            raise PageError("visual_memory_busy") from None
        temporary = self.root / f"catalog-next-{uuid4().hex}.json"
        try:
            stream.close()
            catalog = self.read()
            if catalog.revision != revision:
                raise PageError("visual_memory_stale_revision")
            for asset_id in item.asset_ids:
                record, _ = ArtworkLibrary(self.root / "artwork").get(asset_id)
                if item.project and record.project.casefold() != item.project.casefold():
                    raise PageError("visual_memory_asset_scope_mismatch")
            previous = next(
                (
                    identity(row.model_dump(mode="json"))
                    for row in reversed(catalog.history)
                    if (row.item.project, row.item.key) == (item.project, item.key)
                ),
                None,
            )
            updated = ReferenceCatalog(
                history=(
                    *catalog.history,
                    ReferenceRevision(
                        item=item,
                        previous=previous,
                        actor="trusted_cli" if decision else "agent_proposal",
                    ),
                )
            )
            data = updated.model_dump_json(indent=2).encode()
            if len(data) > 1024 * 1024:
                raise PageError("visual_memory_full")
            with temporary.open("xb") as target:
                target.write(data)
                target.flush()
                os.fsync(target.fileno())
            if self.read().revision != revision:
                raise PageError("visual_memory_stale_revision")
            os.replace(temporary, self.root / "catalog.json")
            return updated
        finally:
            temporary.unlink(missing_ok=True)
            lock.unlink()

    def brief(self, project):
        catalog = self.read()
        latest = {}
        for row in catalog.history:
            latest[(row.item.project, row.item.key)] = row.item
        selected = {}
        for scope in (None, project):
            for (item_scope, key), item in latest.items():
                if item_scope == scope:
                    selected[key] = item
        # Rejected entries remain visible as avoid rules. Unreviewed entries are proposals.
        return {
            "contract": "pixel-reference-brief-v1",
            "project": project,
            "revision": catalog.revision,
            "items": [item.model_dump(mode="json") for item in selected.values()],
            "publication_authorized": False,
        }
