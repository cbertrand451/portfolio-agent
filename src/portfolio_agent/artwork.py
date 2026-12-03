"""Local, versionable artwork library. Originals are immutable and replacements explicit."""

import hashlib
import json
import os
from contextlib import contextmanager
from io import BytesIO
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import uuid4

from pydantic import Field, model_validator

from .config import RepositoryName
from .content_models import Digest
from .evidence import Record, json_object
from .pages import PageError, _bounded_file, _safe_directory

AssetKey = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,59}$")]
AssetRole = Literal["hero_title", "hero_scene", "reference"]
MAX_ASSET_BYTES = 1024 * 1024


def identity(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class ArtworkRecord(Record):
    id: Digest
    project: RepositoryName
    role: AssetRole
    origin: Literal["user_created", "generated"]
    creator: str = Field(min_length=1, max_length=200)
    alt_text: str = Field(min_length=1, max_length=240)
    license: str = Field(min_length=1, max_length=100)
    license_note: str = Field(default="", max_length=1000)
    source_url: str | None = Field(default=None, max_length=500)
    sha256: Digest
    size: int = Field(gt=0, le=MAX_ASSET_BYTES, strict=True)
    format: Literal["PNG", "JPEG"]
    width: int = Field(gt=0, le=2048, strict=True)
    height: int = Field(gt=0, le=2048, strict=True)
    references: tuple[Digest, ...] = Field(default=(), max_length=8)
    provider: Literal["mock-pixel-v1", "procedural-pixel-v1"] | None = None
    request_sha256: Digest | None = None
    request_json: str | None = Field(default=None, max_length=24576)
    status: Literal["unreviewed_artwork"] = "unreviewed_artwork"

    @model_validator(mode="after")
    def coherent(self):
        if not self.creator.strip() or not self.license.strip():
            raise ValueError("attribution required")
        if not self.alt_text.strip() or (self.role == "hero_title" and len(self.alt_text) > 100):
            raise ValueError("readable title/alternative text required")
        if self.license == "custom" and not self.license_note.strip():
            raise ValueError("custom license requires a note")
        if self.source_url:
            parsed = urlsplit(self.source_url)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username
                or parsed.password
            ):
                raise ValueError("source URL must be an HTTPS attribution link")
        generated = self.provider is not None and self.request_sha256 is not None
        if (self.origin == "generated" and not generated) or (
            self.origin == "user_created"
            and (self.provider is not None or self.request_sha256 is not None)
        ):
            raise ValueError("generated provenance required")
        if self.origin == "generated":
            from .art_generation import parse_artwork_request

            if self.request_json is None:
                raise ValueError("generation request required")
            request = parse_artwork_request(
                json.loads(self.request_json, object_pairs_hook=json_object)
            )
            expected_provider = (
                "procedural-pixel-v1"
                if request.contract == "pixel-artwork-request-v3"
                else "mock-pixel-v1"
            )
            if self.provider != expected_provider:
                raise ValueError("artwork provider/request mismatch")
            if identity(request.model_dump()) != self.request_sha256 or (
                request.project,
                request.role,
                request.references,
            ) != (self.project, self.role, self.references):
                raise ValueError("generation request identity mismatch")
        elif self.request_json is not None:
            raise ValueError("manual artwork cannot claim a generation request")
        if len(self.references) != len(set(self.references)) or self.id != identity(
            self.model_dump(exclude={"id"})
        ):
            raise ValueError("invalid artwork identity")
        return self

    @property
    def filename(self):
        return self.sha256 + (".png" if self.format == "PNG" else ".jpg")


class ArtworkSlot(Record):
    key: AssetKey
    project: RepositoryName
    role: AssetRole
    revisions: tuple[Digest, ...] = Field(min_length=1, max_length=16)


class ArtworkIndex(Record):
    contract: Literal["portfolio-artwork-library-v1"] = "portfolio-artwork-library-v1"
    slots: tuple[ArtworkSlot, ...] = Field(default=(), max_length=64)
    records: tuple[ArtworkRecord, ...] = Field(default=(), max_length=1024)

    @model_validator(mode="after")
    def valid_references(self):
        records = {record.id: record for record in self.records}
        if len(records) != len(self.records) or len({s.key for s in self.slots}) != len(self.slots):
            raise ValueError("duplicate artwork identity or key")
        for slot in self.slots:
            if len(slot.revisions) != len(set(slot.revisions)):
                raise ValueError("duplicate revision")
            for revision in slot.revisions:
                record = records.get(revision)
                if record is None or (record.project, record.role) != (slot.project, slot.role):
                    raise ValueError("slot identity mismatch")
        for record in self.records:
            if any(
                ref not in records or records[ref].project != record.project or ref == record.id
                for ref in record.references
            ):
                raise ValueError("invalid reference artwork")
        return self


def inspect_image(data):
    try:
        from PIL import Image
    except ImportError:
        raise PageError("artwork_setup_required") from None
    if not data or len(data) > MAX_ASSET_BYTES:
        raise PageError("artwork_file_too_large_or_empty")
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
            width, height = image.size
            kind = image.format
            if width > 2048 or height > 2048 or getattr(image, "is_animated", False):
                raise PageError("artwork_dimensions_or_animation_unsupported")
            image.verify()
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
            image.load()
            if image.getexif().get(274, 1) != 1:
                raise PageError("artwork_orientation_must_be_normal")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise PageError("artwork_invalid_image") from None
    return kind, width, height


class ArtworkLibrary:
    def __init__(self, root):
        self.root = root.absolute()
        if any(
            part.casefold() in {"..", ".git", ".codex", ".agents", ".ssh", ".aws"}
            for part in self.root.parts
        ):
            raise PageError("artwork_unsafe_path")

    def index(self):
        _safe_directory(self.root)
        try:
            data = _bounded_file(self.root / "library.json", 1024 * 1024)
            return ArtworkIndex.model_validate(json.loads(data, object_pairs_hook=json_object))
        except (OSError, ValueError, RecursionError):
            raise PageError("artwork_invalid_library") from None

    @contextmanager
    def _write_lock(self):
        _safe_directory(self.root, create=True)
        lock = self.root / ".asset-lock"
        try:
            stream = lock.open("xb")
        except FileExistsError:
            raise PageError("artwork_library_busy") from None
        try:
            with stream:
                stream.write(b"portfolio-artwork-library-v1\n")
            if not (self.root / "library.json").exists():
                if any(path.name != ".asset-lock" for path in self.root.iterdir()):
                    raise PageError("artwork_library_directory_not_empty")
                with (self.root / "library.json").open("xb") as target:
                    target.write(ArtworkIndex().model_dump_json(indent=2).encode())
            yield
        finally:
            lock.unlink()

    def get(self, key):
        index = self.index()
        slot = next((slot for slot in index.slots if slot.key == key), None)
        record = next(
            (
                record
                for record in index.records
                if record.id == (slot.revisions[-1] if slot else key)
            ),
            None,
        )
        if record is None:
            raise PageError("artwork_not_found")
        _safe_directory(self.root / "blobs")
        data = _bounded_file(self.root / "blobs" / record.filename, MAX_ASSET_BYTES)
        if len(data) != record.size or hashlib.sha256(data).hexdigest() != record.sha256:
            raise PageError("artwork_integrity_mismatch")
        if inspect_image(data) != (record.format, record.width, record.height):
            raise PageError("artwork_image_metadata_mismatch")
        return record, data

    def import_file(
        self,
        path,
        *,
        key,
        project,
        role,
        creator,
        alt_text,
        license,
        license_note="",
        source_url=None,
        replace_id=None,
    ):
        _safe_directory(path.absolute().parent)
        data = _bounded_file(path, MAX_ASSET_BYTES)
        return self._store(
            data,
            key=key,
            project=project,
            role=role,
            creator=creator,
            alt_text=alt_text,
            license=license,
            license_note=license_note,
            source_url=source_url,
            origin="user_created",
            replace_id=replace_id,
        )

    def _store(self, data, *, key, replace_id=None, **metadata):
        kind, width, height = inspect_image(data)
        raw = dict(
            metadata,
            sha256=hashlib.sha256(data).hexdigest(),
            size=len(data),
            format=kind,
            width=width,
            height=height,
        )
        # Defaults are part of the stable record identity.
        raw = {
            "license_note": "",
            "source_url": None,
            "references": (),
            "provider": None,
            "request_sha256": None,
            "request_json": None,
            "status": "unreviewed_artwork",
            **raw,
        }
        record = ArtworkRecord(id=identity(raw), **raw)
        slot = ArtworkSlot(
            key=key, project=record.project, role=record.role, revisions=(record.id,)
        )
        with self._write_lock():
            index = self.index()
            prior = next((item for item in index.slots if item.key == key), None)
            if prior:
                if (prior.project, prior.role) != (record.project, record.role):
                    raise PageError("artwork_slot_scope_mismatch")
                if prior.revisions[-1] == record.id:
                    self.get(key)
                    return record
                if replace_id != prior.revisions[-1]:
                    raise PageError("artwork_replacement_requires_current_id")
                if record.id in prior.revisions:
                    raise PageError("artwork_revision_already_recorded")
                slot = ArtworkSlot(
                    **{**prior.model_dump(), "revisions": (*prior.revisions, record.id)}
                )
            elif replace_id is not None:
                raise PageError("artwork_replacement_target_missing")
            updated = ArtworkIndex(
                slots=tuple(item for item in index.slots if item.key != key) + (slot,),
                records=index.records
                + (() if any(r.id == record.id for r in index.records) else (record,)),
            )
            payload = updated.model_dump_json(indent=2).encode()
            if len(payload) > 1024 * 1024:
                raise PageError("artwork_library_full")
            _safe_directory(self.root / "blobs", create=True)
            blob = self.root / "blobs" / record.filename
            try:
                with blob.open("xb") as target:
                    target.write(data)
                    target.flush()
                    os.fsync(target.fileno())
            except FileExistsError:
                if _bounded_file(blob, MAX_ASSET_BYTES) != data:
                    raise PageError("artwork_integrity_mismatch") from None
            temporary = self.root / f"index-next-{uuid4().hex}.json"
            try:
                with temporary.open("xb") as target:
                    target.write(payload)
                    target.flush()
                    os.fsync(target.fileno())
                if self.index() != index:
                    raise PageError("artwork_library_changed")
                os.replace(temporary, self.root / "library.json")
            finally:
                temporary.unlink(missing_ok=True)
        return record

    def select(self, project, role, key=None):
        if key is not None:
            record, data = self.get(key)
            if (record.project, record.role) != (project, role):
                raise PageError("artwork_selection_scope_mismatch")
            return record, data
        records = [
            self.get(slot.key)
            for slot in self.index().slots
            if (slot.project, slot.role) == (project, role)
        ]
        manual = [item for item in records if item[0].origin == "user_created"]
        candidates = manual or records
        if len(candidates) > 1:
            raise PageError("artwork_selection_ambiguous_choose_key")
        return candidates[0] if candidates else None
