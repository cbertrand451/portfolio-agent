"""Read-only public GitHub sources, pinned once and verified without extraction."""

import base64
import binascii
import hashlib
import json
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from .analysis import (
    CONTRACT,
    EXCLUDED_DIRECTORIES,
    TEXT_SUFFIXES,
    AnalysisError,
    AnalysisReport,
    LocalAnalyzer,
    Record,
    _sensitive,
    inventory_order,
)
from .config import AnalysisLimits, RepositoryName, SourceLimits
from .github import PublicRepository

SOURCE_CONTRACT = "github-repository-analysis-v2"
GitSHA = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class SourceError(AnalysisError):
    """Fixed safe codes only; no remote bodies, refs or content in exception text."""


class SourceAPI(Protocol):
    def repository(self, repository: str) -> PublicRepository: ...
    def source_commit(self, repository: str, ref: str) -> dict: ...
    def source_tree(self, repository: str, sha: str) -> dict: ...
    def source_blob(self, repository: str, sha: str) -> dict: ...


class Response(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class ObjectID(Response):
    sha: GitSHA


class CommitData(Response):
    tree: ObjectID


class Commit(Response):
    sha: GitSHA
    commit: CommitData


class TreeEntry(Response):
    path: str = Field(min_length=1, max_length=4096)
    mode: Literal["100644", "100755", "040000", "120000", "160000"]
    type: Literal["blob", "tree", "commit"]
    sha: GitSHA
    size: int | None = Field(default=None, ge=0, strict=True)


class Tree(Response):
    sha: GitSHA
    tree: list[TreeEntry] = Field(max_length=50000)
    truncated: bool = Field(strict=True)


class Blob(Response):
    sha: GitSHA
    encoding: Literal["base64"]
    size: int = Field(ge=0, le=1048576, strict=True)
    content: str = Field(max_length=1500000)


class Provenance(Record):
    repository_id: int = Field(gt=0, strict=True)
    commit_sha: GitSHA
    tree_sha: GitSHA
    blob_shas: dict[str, GitSHA]
    verified_blob_paths: tuple[str, ...]


class GitHubAnalysisReport(AnalysisReport):
    contract: Literal["github-repository-analysis-v2"] = SOURCE_CONTRACT
    source_kind: Literal["github_commit"] = "github_commit"
    inventory_contract: Literal["local-repository-analysis-v2"] = CONTRACT
    source: Provenance
    source_limits: SourceLimits
    requests_made: int = Field(ge=0, strict=True)
    limitations: tuple[str, ...] = AnalysisReport.model_fields["limitations"].default[1:] + (
        "commit_to_tree_binding_is_trusted_to_github_https_api_not_signature_verification",
        "only_selected_blobs_are_downloaded_and_verified",
    )


@dataclass(frozen=True)
class GitFile:
    path: str
    size: int
    sha: str


@dataclass(frozen=True)
class CapturedSource:
    repository: str
    source: Provenance
    files: list[GitFile]
    skipped: Counter
    downloaded: dict[str, bytes]
    limits: AnalysisLimits
    source_limits: SourceLimits
    requests_made: int


def analyze_capture(captured: CapturedSource, monotonic=time.monotonic, check_external=None):
    deadline = monotonic() + captured.limits.timeout_seconds

    def check_time():
        if check_external is not None:
            check_external()
        if monotonic() >= deadline:
            raise SourceError("analysis_deadline_exceeded")

    inventory = LocalAnalyzer(captured.limits).inspect_inventory(
        captured.repository,
        list(captured.files),
        captured.skipped.copy(),
        lambda file: captured.downloaded[file.path],
        check_time,
    )
    fingerprint = {
        "contract": SOURCE_CONTRACT,
        "source": captured.source.model_dump(),
        "source_limits": captured.source_limits.model_dump(),
        "inventory_sha256": inventory.input_sha256,
    }
    report = GitHubAnalysisReport.model_validate(
        {
            **inventory.model_dump(
                exclude={"contract", "source_kind", "input_sha256", "limitations"}
            ),
            "input_sha256": hashlib.sha256(
                json.dumps(fingerprint, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "source": captured.source,
            "source_limits": captured.source_limits,
            "requests_made": captured.requests_made,
        }
    )
    report.encode()
    check_time()
    return report


def git_sha(kind: str, value: bytes) -> str:
    return hashlib.sha1(
        f"{kind} {len(value)}\0".encode() + value, usedforsecurity=False
    ).hexdigest()


def verify_tree(row: Tree, expected: str) -> None:
    if row.truncated:
        raise SourceError("source_tree_truncated")
    names = set()
    for entry in row.tree:
        if (
            entry.path in names
            or entry.path in {".", ".."}
            or "/" in entry.path
            or "\0" in entry.path
        ):
            raise SourceError("source_invalid_tree_entry")
        names.add(entry.path)
        expected_type = {"040000": "tree", "160000": "commit"}.get(entry.mode, "blob")
        if entry.type != expected_type or (entry.type == "blob" and entry.size is None):
            raise SourceError("source_invalid_tree_entry")
    # Git sorts directory names as if followed by '/', not as plain filenames.
    entries = sorted(
        row.tree, key=lambda item: (item.path + ("/" if item.type == "tree" else "")).encode()
    )
    value = b"".join(
        item.mode.lstrip("0").encode() + b" " + item.path.encode() + b"\0" + bytes.fromhex(item.sha)
        for item in entries
    )
    if row.sha != expected or git_sha("tree", value) != expected:
        raise SourceError("source_tree_integrity_failed")


class GitHubAnalyzer:
    def __init__(
        self,
        api: SourceAPI,
        limits: AnalysisLimits | None = None,
        source_limits: SourceLimits | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self.api, self.limits = api, limits or AnalysisLimits()
        self.source_limits, self.monotonic = source_limits or SourceLimits(), monotonic

    def inspect(self, repository: str, ref: str | None = None) -> GitHubAnalysisReport:
        deadline = self.monotonic() + self.source_limits.timeout_seconds

        def check_time():
            if self.monotonic() >= deadline:
                raise SourceError("source_deadline_exceeded")

        captured = self.capture(repository, ref)
        return analyze_capture(captured, self.monotonic, check_time)

    def capture(
        self,
        repository: str,
        ref: str | None = None,
        *,
        expected: tuple[int, str, str] | None = None,
        check_external=None,
    ) -> "CapturedSource":
        try:
            repository = TypeAdapter(RepositoryName).validate_python(repository).casefold()
            if ref is not None:
                self._ref(ref)
            deadline = self.monotonic() + self.source_limits.timeout_seconds
            requests = 0

            def check_time():
                if check_external is not None:
                    check_external()
                if self.monotonic() >= deadline:
                    raise SourceError("source_deadline_exceeded")

            def call(method, *args):
                nonlocal requests
                check_time()
                if requests >= self.source_limits.max_requests:
                    raise SourceError("source_request_limit_exceeded")
                requests += 1
                value = method(repository, *args)
                check_time()
                return value

            metadata = self._metadata(repository, call(self.api.repository))
            if expected is not None and metadata.id != expected[0]:
                raise SourceError("source_repository_changed")
            ref = ref if ref is not None else metadata.default_branch
            if ref is None:
                raise SourceError("source_empty_repository")
            self._ref(ref)
            commit = Commit.model_validate(call(self.api.source_commit, ref))
            if re.fullmatch(r"[0-9a-fA-F]{40}", ref) and ref.casefold() != commit.sha:
                raise SourceError("source_commit_mismatch")
            if expected is not None and (
                commit.sha != expected[1] or commit.commit.tree.sha != expected[2]
            ):
                raise SourceError("source_commit_mismatch")
            files, skipped = self._inventory(commit.commit.tree.sha, call, check_time)
            selected = sorted(files, key=inventory_order)[: self.limits.max_files]
            remaining, downloaded = self.limits.max_total_bytes, {}
            for file in selected:
                check_time()
                if file.size > min(self.limits.max_file_bytes, remaining):
                    continue
                blob = Blob.model_validate(call(self.api.source_blob, file.sha))
                if (
                    blob.sha != file.sha
                    or blob.size != file.size
                    or len(blob.content) > file.size * 2 + 100
                ):
                    raise SourceError("source_blob_integrity_failed")
                try:
                    value = base64.b64decode("".join(blob.content.split()), validate=True)
                except (ValueError, binascii.Error):
                    raise SourceError("source_blob_invalid_encoding") from None
                if len(value) != file.size or git_sha("blob", value) != file.sha:
                    raise SourceError("source_blob_integrity_failed")
                downloaded[file.path] = value
                remaining -= len(value)
            current = self._metadata(repository, call(self.api.repository))
            if current.id != metadata.id:
                raise SourceError("source_repository_changed")
            source = Provenance(
                repository_id=metadata.id,
                commit_sha=commit.sha,
                tree_sha=commit.commit.tree.sha,
                blob_shas={file.path: file.sha for file in selected},
                verified_blob_paths=tuple(sorted(downloaded)),
            )
            return CapturedSource(
                repository,
                source,
                files,
                skipped,
                downloaded,
                self.limits,
                self.source_limits,
                requests,
            )
        except (ValidationError, UnicodeError):
            raise SourceError("source_invalid_response") from None

    @staticmethod
    def _ref(ref):
        if (
            not isinstance(ref, str)
            or not 1 <= len(ref) <= 200
            or ref != ref.strip()
            or not all(char.isprintable() for char in ref)
            or any(part in {"", ".", ".."} for part in ref.split("/"))
        ):
            raise SourceError("source_invalid_ref")

    @staticmethod
    def _metadata(repository, value):
        metadata = PublicRepository.model_validate(value)
        if metadata.private or metadata.full_name.casefold() != repository:
            raise SourceError("source_public_repository_required")
        return metadata

    def _inventory(self, root_sha, call, check_time):
        files, skipped, stack, count, cache = [], Counter(), [("", root_sha, 0)], 0, {}
        while stack:
            prefix, sha, depth = stack.pop()
            check_time()
            if sha not in cache:
                row = Tree.model_validate(call(self.api.source_tree, sha))
                if count + len(row.tree) > self.limits.max_entries:
                    raise SourceError("analysis_entry_limit_exceeded")
                verify_tree(row, sha)
                cache[sha] = row
            for entry in sorted(cache[sha].tree, key=lambda item: item.path):
                check_time()
                count += 1
                if count > self.limits.max_entries:
                    raise SourceError("analysis_entry_limit_exceeded")
                path = prefix + entry.path
                if (
                    len(path) > 240
                    or "\\" in path
                    or ":" in path
                    or not all(char.isprintable() for char in path)
                ):
                    skipped["unsupported_path"] += 1
                elif _sensitive(entry.path) or entry.path.casefold() in EXCLUDED_DIRECTORIES:
                    skipped["excluded"] += 1
                elif entry.mode == "120000":
                    skipped["link"] += 1
                elif entry.mode == "160000":
                    skipped["submodule"] += 1
                elif entry.type == "tree":
                    if depth >= self.limits.max_depth:
                        skipped["depth_limit"] += 1
                    else:
                        stack.append((path + "/", entry.sha, depth + 1))
                elif PurePosixPath(path).suffix.casefold() in TEXT_SUFFIXES or entry.path in {
                    "Dockerfile",
                    "Makefile",
                }:
                    files.append(GitFile(path, entry.size, entry.sha))
                else:
                    skipped["unsupported_type"] += 1
        return files, skipped
