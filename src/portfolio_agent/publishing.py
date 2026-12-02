"""Read-only destination planning from exact approved packages; no website or Git writes."""

import hashlib
import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, model_validator

from .analysis import _linked
from .card_reviews import CardReviews
from .cards import read_card
from .config import RepositoryName
from .content_models import Digest
from .design_reviews import DesignReviews
from .evidence import Record, json_object
from .frontend import package_digest
from .pages import PageError, _bounded_file, _safe_directory, read_package
from .project_scenes import read_project_scene
from .scene_reviews import SceneReviews

NAMESPACE = "portfolio-generated"
INDEX_PATH = NAMESPACE + "/index.json"
MAX_BUNDLE_BYTES = 20 * 1024 * 1024
PROTECTED = {".git", ".codex", ".agents", ".aws", ".ssh", ".env"}
RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
Target = Literal["card", "case_study"]
Kind = Literal["card", "reader", "project_scene"]


def safe_path(value):
    if len(value) > 400 or not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*", value):
        raise ValueError("invalid generated path")
    if any(
        part.casefold() in PROTECTED | {".", ".."}
        or part.endswith(".")
        or part.split(".", 1)[0].casefold() in RESERVED
        for part in value.split("/")
    ):
        raise ValueError("protected generated path")
    return value


RelativePath = Annotated[str, AfterValidator(safe_path)]


def target_prefix(repository, target):
    return safe_path(
        f"{NAMESPACE}/{repository.casefold()}/{'card' if target == 'card' else 'case-study'}"
    )


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()


def identity(record):
    return digest_bytes(json.dumps(record, sort_keys=True, separators=(",", ":")).encode())


class ManagedFile(Record):
    path: RelativePath
    sha256: Digest
    size: int = Field(ge=0, le=1024 * 1024, strict=True)


class ManagedTarget(Record):
    repository: RepositoryName
    target: Target
    kind: Kind
    package_sha256: Digest
    review_sha256: Digest
    files: tuple[ManagedFile, ...] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def scoped(self):
        prefix = target_prefix(self.repository, self.target) + "/"
        paths = [f.path.casefold() for f in self.files]
        if (
            self.repository != self.repository.casefold()
            or (self.target == "card") != (self.kind == "card")
            or len(paths) != len(set(paths))
            or any(not f.path.startswith(prefix) for f in self.files)
        ):
            raise ValueError("invalid target ownership")
        return self


class SiteIndex(Record):
    contract: Literal["portfolio-managed-output-v1"] = "portfolio-managed-output-v1"
    targets: tuple[ManagedTarget, ...] = Field(default=(), max_length=500)

    @model_validator(mode="after")
    def unique_ownership(self):
        keys = [(t.repository, t.target) for t in self.targets]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate managed target")
        return self


class PackageBinding(Record):
    directory: str = Field(min_length=1, max_length=2000)
    repository: RepositoryName
    kind: Kind
    target: Target
    package_sha256: Digest
    review_sha256: Digest

    @model_validator(mode="after")
    def target_kind(self):
        if (self.target == "card") != (self.kind == "card"):
            raise ValueError("package scope mismatch")
        return self


class Precondition(Record):
    path: RelativePath
    sha256: Digest | None


class PlannedChange(Record):
    path: RelativePath
    action: Literal["write", "delete"]
    sha256: Digest | None = None
    size: int = Field(default=0, ge=0, le=1024 * 1024, strict=True)

    @model_validator(mode="after")
    def coherent(self):
        if (self.action == "write") != (self.sha256 is not None) or (
            self.action == "delete" and self.size
        ):
            raise ValueError("invalid planned operation")
        return self


class PlanConflict(Record):
    path: RelativePath
    reason: Literal[
        "manual_edit", "managed_file_missing", "unowned_file_collision", "destination_changed"
    ]


class PublicationPlan(Record):
    contract: Literal["portfolio-publication-plan-v1"] = "portfolio-publication-plan-v1"
    plan_sha256: Digest
    destination: str = Field(min_length=1, max_length=2000)
    status: Literal["ready_for_review", "blocked", "no_changes"]
    packages: tuple[PackageBinding, ...] = Field(min_length=1, max_length=2)
    preconditions: tuple[Precondition, ...] = Field(min_length=1, max_length=401)
    changes: tuple[PlannedChange, ...] = Field(max_length=401)
    conflicts: tuple[PlanConflict, ...] = Field(max_length=400)
    publication_authorized: Literal[False] = False

    @model_validator(mode="after")
    def consistent(self):
        expected = (
            "blocked" if self.conflicts else ("ready_for_review" if self.changes else "no_changes")
        )
        keys = [(p.repository.casefold(), p.target) for p in self.packages]
        if (
            len(set(keys)) != len(keys)
            or len({p.repository.casefold() for p in self.packages}) != 1
        ):
            raise ValueError("one project with independent targets required")
        prefixes = [target_prefix(p.repository, p.target) + "/" for p in self.packages]
        for group in (self.preconditions, self.changes, self.conflicts):
            paths = [item.path.casefold() for item in group]
            if len(paths) != len(set(paths)) or any(
                item.path != INDEX_PATH and not any(item.path.startswith(p) for p in prefixes)
                for item in group
            ):
                raise ValueError("invalid plan paths")
        if not {c.path for c in self.changes} <= {c.path for c in self.preconditions}:
            raise ValueError("missing destination precondition")
        if self.status != expected or self.plan_sha256 != identity(
            self.model_dump(exclude={"plan_sha256"})
        ):
            raise ValueError("invalid plan identity")
        return self


def _local_root(path):
    path = path.absolute()
    _safe_directory(path)
    return path.resolve()


def _probe(root, relative, limit=1024 * 1024):
    safe_path(relative)
    # Walk outward from the already verified root; never follow links or reparse points.
    current = root
    for component in relative.split("/")[:-1]:
        current /= component
        try:
            current.lstat()
        except FileNotFoundError:
            return None
        _safe_directory(current)
    path = root / relative
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if _linked(info):
        raise PageError("publication_unsafe_destination")
    return _bounded_file(path, limit)


def _index(root):
    data = _probe(root, INDEX_PATH, 512 * 1024)
    try:
        return (
            SiteIndex.model_validate(json.loads(data, object_pairs_hook=json_object))
            if data is not None
            else SiteIndex()
        ), data
    except (ValueError, RecursionError):
        raise PageError("publication_invalid_managed_index") from None


class Publishing:
    def __init__(self, config, database, artifacts):
        self.config, self.database, self.artifacts = config, database, artifacts

    def _approved(self, directory, kind):
        directory = _local_root(directory)
        service_type, reader = {
            "card": (CardReviews, read_card),
            "reader": (DesignReviews, read_package),
            "project_scene": (SceneReviews, read_project_scene),
        }[kind]
        service = service_type(self.config, self.database, self.artifacts)
        _, page, digest, _ = service._package(directory)
        with self.database.transaction(readonly=True) as db:
            review = service._get(db, digest)
        if review is None or review.state != "approved":
            raise PageError("publication_requires_exact_design_approval")
        if review.author_context_review != "absent":
            raise PageError("publication_author_context_unreviewed")
        payloads = reader(directory)[1]
        if package_digest(payloads) != digest or service._status_digest(directory) != digest:
            raise PageError("publication_source_changed")
        binding = PackageBinding(
            directory=str(directory.absolute()),
            repository=page.draft.source.repository,
            kind=kind,
            target="card" if kind == "card" else "case_study",
            package_sha256=digest,
            review_sha256=identity(review.model_dump(mode="json")),
        )
        return binding, payloads

    def prepare(self, destination, output, *, card=None, reader=None, scene=None):
        if not any((card, reader, scene)) or (reader and scene):
            raise PageError("publication_select_card_and_or_one_case_study")
        root = _local_root(destination)
        output = output.absolute()
        card, reader, scene = (
            _local_root(p) if p is not None else None for p in (card, reader, scene)
        )
        # The planner must not write into a website checkout or source package.
        for source in (root, *(p.absolute() for p in (card, reader, scene) if p)):
            if output.resolve().is_relative_to(source):
                raise PageError("publication_output_overlaps_input")
        bindings, packages = [], {}
        for kind, directory in (("card", card), ("reader", reader), ("project_scene", scene)):
            if directory:
                binding, payloads = self._approved(directory, kind)
                bindings.append(binding)
                packages[(binding.repository.casefold(), binding.target)] = payloads
        if len({p.repository.casefold() for p in bindings}) != 1:
            raise PageError("publication_project_mismatch")
        plan, staged = self._compile(root, bindings, packages)
        if self._check(plan):
            raise PageError("publication_destination_changed")
        _write_bundle(output, plan, staged)
        return plan

    @staticmethod
    def _compile(root, bindings, packages):
        index, old_index_bytes = _index(root)
        targets = {(t.repository, t.target): t for t in index.targets}
        observed = {INDEX_PATH: old_index_bytes}
        desired, conflicts = {}, []
        total = 0
        for binding in bindings:
            key = (binding.repository.casefold(), binding.target)
            prefix = target_prefix(*key)
            payloads = packages[key]
            paths = {safe_path(prefix + "/" + path): data for path, data in payloads.items()}
            previous = targets.get(key)
            owned = {f.path: f for f in previous.files} if previous else {}
            for path in sorted(paths.keys() | owned.keys()):
                data = _probe(root, path)
                observed[path] = data
                total += len(data or b"")
                if total > MAX_BUNDLE_BYTES:
                    raise PageError("publication_destination_budget_exceeded")
                if path in owned:
                    if data is None:
                        conflicts.append(PlanConflict(path=path, reason="managed_file_missing"))
                    elif digest_bytes(data) != owned[path].sha256 or len(data) != owned[path].size:
                        conflicts.append(PlanConflict(path=path, reason="manual_edit"))
                elif data is not None:
                    conflicts.append(PlanConflict(path=path, reason="unowned_file_collision"))
            desired.update(paths)
            targets[key] = ManagedTarget(
                repository=key[0],
                target=key[1],
                kind=binding.kind,
                package_sha256=binding.package_sha256,
                review_sha256=binding.review_sha256,
                files=tuple(
                    ManagedFile(path=p, size=len(data), sha256=digest_bytes(data))
                    for p, data in sorted(paths.items())
                ),
            )
        desired[INDEX_PATH] = (
            SiteIndex(targets=tuple(targets[k] for k in sorted(targets)))
            .model_dump_json(indent=2)
            .encode()
        )
        if (
            len(desired[INDEX_PATH]) > 512 * 1024
            or sum(map(len, desired.values())) > MAX_BUNDLE_BYTES
        ):
            raise PageError("publication_bundle_too_large")
        changes, staged = [], {}
        for path, old in sorted(observed.items()):
            new = desired.get(path)
            if old == new:
                continue
            if new is None:
                changes.append(PlannedChange(path=path, action="delete"))
            else:
                staged["files/" + path] = new
                changes.append(
                    PlannedChange(
                        path=path, action="write", sha256=digest_bytes(new), size=len(new)
                    )
                )
        value = dict(
            destination=str(root),
            status="blocked" if conflicts else ("ready_for_review" if changes else "no_changes"),
            packages=tuple(bindings),
            preconditions=tuple(
                Precondition(path=p, sha256=digest_bytes(b) if b is not None else None)
                for p, b in sorted(observed.items())
            ),
            changes=tuple(changes),
            conflicts=tuple(conflicts),
            publication_authorized=False,
            contract="portfolio-publication-plan-v1",
        )
        serial = {
            k: ([item.model_dump(mode="json") for item in v] if isinstance(v, tuple) else v)
            for k, v in value.items()
        }
        plan = PublicationPlan(plan_sha256=identity(serial), **value)
        return plan, staged

    def _check(self, plan):
        packages = {}
        for binding in plan.packages:
            current, payloads = self._approved(Path(binding.directory), binding.kind)
            if current != binding:
                raise PageError("publication_source_changed")
            packages[(binding.repository.casefold(), binding.target)] = payloads
        root = _local_root(Path(plan.destination))
        changed = []
        for condition in plan.preconditions:
            data = _probe(
                root, condition.path, 512 * 1024 if condition.path == INDEX_PATH else 1024 * 1024
            )
            if (digest_bytes(data) if data is not None else None) != condition.sha256:
                changed.append(PlanConflict(path=condition.path, reason="destination_changed"))
        if not changed:
            rebuilt, _ = self._compile(root, plan.packages, packages)
            if rebuilt != plan:
                raise PageError("publication_plan_mismatch")
        return changed

    def check(self, directory):
        plan, _ = read_plan(directory)
        changed = self._check(plan)
        return {
            "plan_sha256": plan.plan_sha256,
            "status": "stale" if changed else plan.status,
            "destination_changes": [item.model_dump() for item in changed],
            "publication_authorized": False,
        }


def _write_bundle(output, plan, staged):
    raw = plan.model_dump_json(indent=2).encode()
    if len(raw) > 512 * 1024 or len(raw) + sum(map(len, staged.values())) > MAX_BUNDLE_BYTES:
        raise PageError("publication_bundle_too_large")
    if any(part.casefold() in PROTECTED | {".."} for part in output.parts):
        raise PageError("preview_unsafe_path")
    _safe_directory(output.parent, create=True)
    try:
        output.mkdir()
    except FileExistsError:
        raise PageError("preview_output_exists") from None
    try:
        for path, data in staged.items():
            target = output / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(data)
        with (output / "plan.json").open("xb") as stream:
            stream.write(raw)
    except OSError:
        raise PageError("publication_bundle_write_failed") from None


def read_plan(directory):
    directory = _local_root(directory)
    try:
        raw = _bounded_file(directory / "plan.json", 512 * 1024)
        plan = PublicationPlan.model_validate(json.loads(raw, object_pairs_hook=json_object))
        payloads, total = {}, len(raw)
        for change in plan.changes:
            if change.action != "write":
                continue
            data = _probe(directory, "files/" + change.path)
            if data is None or len(data) != change.size or digest_bytes(data) != change.sha256:
                raise PageError("publication_bundle_integrity_mismatch")
            total += len(data)
            if total > MAX_BUNDLE_BYTES:
                raise PageError("publication_bundle_too_large")
            payloads[change.path] = data
        return plan, payloads
    except (OSError, ValueError, RecursionError):
        raise PageError("publication_invalid_plan") from None
