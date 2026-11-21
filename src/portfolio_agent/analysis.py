"""Bounded local technical inventory. Source is data, never executable instructions."""

import hashlib
import json
import os
import re
import stat
import time
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .artifacts import MAX_ARTIFACT_BYTES
from .config import AnalysisLimits, RepositoryName

CONTRACT = "local-repository-analysis-v1"
EXCLUDED_DIRECTORIES = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "vendor",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        ".tox",
        ".cache",
        ".aws",
        ".ssh",
        ".codex",
        ".agents",
        ".portfolio-agent",
        ".next",
        "dist",
        "build",
        "coverage",
        "htmlcov",
        "data",
        "datasets",
        "models",
        "checkpoints",
    }
)
LANGUAGES = {
    ".py": "Python",
    ".js": "JavaScript",
    ".jsx": "JavaScript",
    ".mjs": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".kt": "Kotlin",
    ".go": "Go",
    ".rs": "Rust",
    ".c": "C",
    ".h": "C/C++",
    ".cpp": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".rb": "Ruby",
    ".php": "PHP",
    ".swift": "Swift",
    ".scala": "Scala",
    ".r": "R",
    ".sh": "Shell",
    ".ps1": "PowerShell",
    ".sql": "SQL",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
}
TEXT_SUFFIXES = frozenset(LANGUAGES) | {
    ".md",
    ".rst",
    ".txt",
    ".json",
    ".toml",
    ".ini",
    ".cfg",
    ".yaml",
    ".yml",
    ".ipynb",
}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z")
PACKAGE = re.compile(r"(?:@[a-z0-9_.-]+/)?[A-Za-z0-9][A-Za-z0-9_.-]{0,99}\Z")
PYTHON_REQUIREMENT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]{0,99})(?=\s|\[|[<>=!~;@]|$)")
TARGET = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\Z", re.ASCII)


class AnalysisError(Exception):
    """Only fixed error codes may leave this boundary."""


def _json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate manifest field")
        result[key] = value
    return result


def _python_name(value: str) -> str:
    # Do not turn prose into package facts or resolve includes/URLs.
    declaration = value.split(";", 1)[0].split("#", 1)[0].strip()
    match = PYTHON_REQUIREMENT.match(declaration)
    if not match:
        return ""
    name = match[1]
    rest = declaration[len(name) :].strip()
    if rest.startswith("["):
        end = rest.find("]")
        if end < 0 or end > 200 or not re.fullmatch(r"[A-Za-z0-9_,.-]+", rest[1:end]):
            return ""
        rest = rest[end + 1 :].strip()
    if rest:
        if rest.startswith("@"):
            if not rest[1:].strip() or any(char.isspace() for char in rest[1:].strip()):
                return ""
        elif rest[0] not in "<>=!~" or not re.fullmatch(r"[A-Za-z0-9*+_.!<>=~, \t-]+", rest):
            return ""
    return name


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Evidence(Record):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    locator: str  # A manifest field or 'file'; source bodies are never copied.


class FileRecord(Record):
    path: str
    size: int
    role: Literal["source", "manifest", "documentation", "test", "configuration"]
    language_hint: str | None = None
    sha256: str | None = None
    status: Literal["inspected", "too_large", "byte_budget", "binary", "non_utf8"]


class Dependency(Record):
    ecosystem: Literal["python", "node"]
    name: str
    scope: str
    evidence: Evidence


class ProjectDeclaration(Record):
    name: str
    evidence: Evidence


class EntryPoint(Record):
    name: str
    target: str | None = None
    evidence: Evidence


class AnalysisReport(Record):
    schema_version: Literal[1] = 1
    contract: Literal["local-repository-analysis-v1"] = CONTRACT
    repository: RepositoryName
    source_kind: Literal["local_directory"] = "local_directory"
    input_sha256: str
    fingerprint_scope: Literal["reported_inventory_and_inspected_bytes"] = (
        "reported_inventory_and_inspected_bytes"
    )
    limits: AnalysisLimits
    files: tuple[FileRecord, ...]
    language_hints: dict[str, int]
    dependencies: tuple[Dependency, ...]
    project_declarations: tuple[ProjectDeclaration, ...]
    entry_points: tuple[EntryPoint, ...]
    skipped: dict[str, int]
    manifest_errors: tuple[str, ...]  # Paths only, never parser error bodies.
    unknown_fields: tuple[str, ...] = (
        "purpose",
        "category",
        "intended_users",
        "maturity",
        "architecture",
        "engineering_decisions",
        "deployment_status",
        "performance_metrics",
    )
    limitations: tuple[str, ...] = (
        "local_directory_is_not_an_atomic_or_verified_git_revision",
        "excluded_and_unsupported_paths_are_not_inspected",
        "language_hints_are_based_on_filenames",
        "dependencies_are_declarations_not_verified_installations_or_usage",
        "test_files_do_not_prove_passing_tests",
        "secret_exclusion_is_not_a_complete_secret_scanner",
    )

    def encode(self) -> str:
        value = self.model_dump_json(indent=2)
        if len(value.encode()) > MAX_ARTIFACT_BYTES:
            raise AnalysisError("analysis_report_too_large")
        return value


@dataclass(frozen=True)
class Candidate:
    path: str
    metadata: os.stat_result


def _linked(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    )


def _sensitive(name: str) -> bool:
    value = name.casefold()
    return (
        value.startswith(".env")
        or ".local." in value
        or value.endswith(".local")
        or any(part in value for part in ("credential", "secret", "private_key"))
        or Path(value).suffix in {".pem", ".key", ".p12", ".pfx", ".keystore"}
    )


def _role(path: str) -> str:
    item = PurePosixPath(path)
    name = item.name.casefold()
    if name in {"pyproject.toml", "package.json"} or (
        name.startswith("requirements") and name.endswith(".txt")
    ):
        return "manifest"
    if (
        name.startswith("test_")
        or name.endswith(("_test.py", "_test.go", ".test.js", ".test.ts", ".spec.ts"))
        or "tests" in item.parts
        or "test" in item.parts
    ):
        return "test"
    if item.suffix.casefold() in {".md", ".rst"}:
        return "documentation"
    return "source" if item.suffix.casefold() in LANGUAGES else "configuration"


class LocalAnalyzer:
    def __init__(
        self, limits: AnalysisLimits | None = None, monotonic: Callable[[], float] = time.monotonic
    ):
        self.limits, self.monotonic = limits or AnalysisLimits(), monotonic

    def inspect(self, source: Path, repository: str) -> AnalysisReport:
        repository = TypeAdapter(RepositoryName).validate_python(repository)
        deadline = self.monotonic() + self.limits.timeout_seconds

        def check_time():
            if self.monotonic() >= deadline:
                raise AnalysisError("analysis_deadline_exceeded")

        try:
            if _linked(source.lstat()) or not source.is_dir():
                raise AnalysisError("analysis_invalid_source")
            root = source.resolve(strict=True)
            candidates, skipped = self._inventory(root, check_time)
            records, bodies, remaining = [], {}, self.limits.max_total_bytes
            # Read manifests/docs first under finite file/byte budgets, then stable path order.
            candidates.sort(
                key=lambda file: (
                    {"manifest": 0, "documentation": 1}.get(_role(file.path), 2),
                    file.path,
                )
            )
            skipped["file_limit"] += max(0, len(candidates) - self.limits.max_files)
            for candidate in candidates[: self.limits.max_files]:
                check_time()
                size = candidate.metadata.st_size
                status, digest = "too_large", None
                if size <= self.limits.max_file_bytes:
                    status = "byte_budget"
                    if size <= remaining:
                        value = self._read(root, candidate)
                        remaining -= len(value)
                        status = "binary"
                        if b"\0" not in value:
                            status = "non_utf8"
                            try:
                                text = value.decode("utf-8-sig")
                            except UnicodeDecodeError:
                                pass
                            else:
                                status, digest = "inspected", hashlib.sha256(value).hexdigest()
                                if _role(candidate.path) == "manifest":
                                    bodies[candidate.path] = text
                records.append(
                    FileRecord(
                        path=candidate.path,
                        size=size,
                        role=_role(candidate.path),
                        language_hint=LANGUAGES.get(
                            PurePosixPath(candidate.path).suffix.casefold()
                        ),
                        status=status,
                        sha256=digest,
                    )
                )
            records.sort(key=lambda record: record.path)
            dependencies, projects, entry_points, errors = [], [], [], []
            for record in records:
                check_time()
                if record.path in bodies:
                    prior = (len(dependencies), len(projects), len(entry_points))
                    prior_skipped = skipped.copy()
                    try:
                        self._manifest(
                            record,
                            bodies[record.path],
                            dependencies,
                            projects,
                            entry_points,
                            skipped,
                            check_time,
                        )
                    except (ValueError, TypeError, RecursionError):
                        del dependencies[prior[0] :]
                        del projects[prior[1] :]
                        del entry_points[prior[2] :]
                        skipped = prior_skipped
                        errors.append(record.path)
            dependencies.sort(
                key=lambda dep: (dep.evidence.path, dep.ecosystem, dep.scope, dep.name)
            )
            fingerprint = {
                "contract": CONTRACT,
                "repository": repository,
                "limits": self.limits.model_dump(),
                "files": [record.model_dump() for record in records],
                "skipped": dict(sorted(skipped.items())),
            }
            check_time()
            report = AnalysisReport(
                repository=repository,
                input_sha256=hashlib.sha256(
                    json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest(),
                limits=self.limits,
                files=tuple(records),
                language_hints=dict(
                    sorted(
                        Counter(
                            record.language_hint
                            for record in records
                            if record.language_hint and record.status == "inspected"
                        ).items()
                    )
                ),
                dependencies=tuple(dependencies[: self.limits.max_dependencies]),
                project_declarations=tuple(projects),
                entry_points=tuple(entry_points),
                skipped=dict(sorted(skipped.items())),
                manifest_errors=tuple(errors),
            )
            report.encode()
            return report
        except OSError:
            raise AnalysisError("analysis_source_unavailable") from None

    def _inventory(self, root, check_time):
        candidates, skipped, stack, entries = [], Counter(), [(root, 0)], 0
        while stack:
            directory, depth = stack.pop()
            check_time()
            if _linked(directory.lstat()) or not directory.resolve().is_relative_to(root):
                raise AnalysisError("analysis_source_changed")
            with os.scandir(directory) as children:
                for child in children:
                    check_time()
                    entries += 1
                    if entries > self.limits.max_entries:
                        raise AnalysisError("analysis_entry_limit_exceeded")
                    relative = Path(child.path).relative_to(root).as_posix()
                    if len(relative) > 240 or any(not char.isprintable() for char in relative):
                        skipped["unsupported_path"] += 1
                        continue
                    if _sensitive(child.name) or child.name.casefold() in EXCLUDED_DIRECTORIES:
                        skipped["excluded"] += 1
                        continue
                    info = child.stat(follow_symlinks=False)
                    if _linked(info):
                        skipped["link"] += 1
                    elif stat.S_ISDIR(info.st_mode):
                        if depth >= self.limits.max_depth:
                            skipped["depth_limit"] += 1
                        else:
                            stack.append((Path(child.path), depth + 1))
                    elif stat.S_ISREG(info.st_mode):
                        if Path(child.name).suffix.casefold() in TEXT_SUFFIXES or child.name in {
                            "Dockerfile",
                            "Makefile",
                        }:
                            # DirEntry.stat() reports zero file identity on Windows.
                            candidates.append(Candidate(relative, Path(child.path).lstat()))
                        else:
                            skipped["unsupported_type"] += 1
                    else:
                        skipped["special_file"] += 1
        return candidates, skipped

    def _read(self, root: Path, candidate: Candidate) -> bytes:
        path = root / candidate.path
        if not path.resolve().is_relative_to(root) or _linked(path.lstat()):
            raise AnalysisError("analysis_source_changed")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            before = os.fstat(stream.fileno())

            def signature(info):
                return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns)

            if not stat.S_ISREG(before.st_mode) or signature(before) != signature(
                candidate.metadata
            ):
                raise AnalysisError("analysis_source_changed")
            value = stream.read(candidate.metadata.st_size + 1)
            after = os.fstat(stream.fileno())
            if len(value) != before.st_size or signature(before) != signature(after):
                raise AnalysisError("analysis_source_changed")
            return value

    def _manifest(self, record, text, dependencies, projects, entry_points, skipped, check_time):
        def evidence(locator):
            return Evidence(path=record.path, sha256=record.sha256, locator=locator)

        def dependency(value, ecosystem, scope, locator):
            check_time()
            if isinstance(value, str):
                if ecosystem == "python":
                    value = _python_name(value)
                if PACKAGE.fullmatch(value):
                    if len(dependencies) >= self.limits.max_dependencies:
                        skipped["dependency_limit"] += 1
                        return
                    dependencies.append(
                        Dependency(
                            ecosystem=ecosystem, name=value, scope=scope, evidence=evidence(locator)
                        )
                    )

        def entry(name, locator, target=None):
            check_time()
            if len(entry_points) >= 100:
                skipped["entry_point_limit"] += 1
                return
            entry_points.append(EntryPoint(name=name, target=target, evidence=evidence(locator)))

        name = PurePosixPath(record.path).name.casefold()
        if name.startswith("requirements"):
            for index, line in enumerate(text.splitlines(), 1):
                dependency(line, "python", "requirements", f"line:{index}")
            return
        data = (
            tomllib.loads(text)
            if name == "pyproject.toml"
            else json.loads(text, object_pairs_hook=_json_object)
        )
        if not isinstance(data, dict):
            raise ValueError("invalid manifest")
        project = data.get("project", {}) if name == "pyproject.toml" else data
        if not isinstance(project, dict):
            raise ValueError("invalid project")
        project_name = project.get("name")
        if isinstance(project_name, str) and PACKAGE.fullmatch(project_name):
            projects.append(
                ProjectDeclaration(
                    name=project_name,
                    evidence=evidence("project.name" if name == "pyproject.toml" else "name"),
                )
            )
        if name == "pyproject.toml":
            direct = project.get("dependencies", [])
            optional = project.get("optional-dependencies", {})
            scripts = project.get("scripts", {})
            if (
                not isinstance(direct, list)
                or not isinstance(optional, dict)
                or not isinstance(scripts, dict)
            ):
                raise ValueError("invalid python declarations")
            for index, value in enumerate(direct):
                dependency(value, "python", "runtime", f"project.dependencies[{index}]")
            for scope, values in sorted(optional.items()):
                if NAME.fullmatch(scope) and isinstance(values, list):
                    for index, value in enumerate(values):
                        dependency(
                            value,
                            "python",
                            f"optional:{scope}",
                            f"project.optional-dependencies.{scope}[{index}]",
                        )
            for script, target in sorted(scripts.items()):
                if (
                    NAME.fullmatch(script)
                    and isinstance(target, str)
                    and len(target) <= 200
                    and TARGET.fullmatch(target)
                ):
                    entry(script, f"project.scripts.{script}", target)
        else:
            for scope in (
                "dependencies",
                "devDependencies",
                "peerDependencies",
                "optionalDependencies",
            ):
                values = data.get(scope, {})
                if not isinstance(values, dict):
                    raise ValueError("invalid node declarations")
                for value in sorted(values):
                    dependency(value, "node", scope, f"{scope}.{value}")
            scripts = data.get("scripts", {})
            if not isinstance(scripts, dict):
                raise ValueError("invalid node scripts")
            for script in sorted(scripts):
                if NAME.fullmatch(script):
                    entry(script, f"scripts.{script}")
