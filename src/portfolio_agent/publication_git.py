"""Bounded Git object inspection and deterministic tree overlays; no checkout or execution."""

import base64
import binascii
import time
from typing import Literal

from .pages import PageError
from .publishing import MAX_BUNDLE_BYTES, digest_bytes
from .source import Blob, GitSHA, ObjectID, Response, Tree, TreeEntry, git_sha, verify_tree


class ReferenceObject(ObjectID):
    type: Literal["commit"]


class GitReference(Response):
    ref: str
    object: ReferenceObject


class GitCommit(Response):
    sha: GitSHA
    tree: ObjectID


def tree_sha(entries):
    ordered = sorted(entries, key=lambda e: (e.path + ("/" if e.type == "tree" else "")).encode())
    body = b"".join(
        e.mode.lstrip("0").encode() + b" " + e.path.encode() + b"\0" + bytes.fromhex(e.sha)
        for e in ordered
    )
    return git_sha("tree", body)


class RemoteGit:
    def __init__(self, api, repository, monotonic=time.monotonic):
        self.api, self.repository, self.monotonic = api, repository, monotonic
        self.deadline, self.requests = monotonic() + 180, 0
        self.trees, self.blobs, self.new_trees = {}, {}, {}
        self.downloaded = 0
        self.entries = 0

    def call(self, method, *args):
        self.requests += 1
        if self.requests > 512 or self.monotonic() >= self.deadline:
            raise PageError("publication_remote_budget_exceeded")
        result = getattr(self.api, method)(*args)
        if self.monotonic() >= self.deadline:
            raise PageError("publication_remote_budget_exceeded")
        return result

    def ref(self, branch):
        row = GitReference.model_validate(self.call("publication_ref", self.repository, branch))
        if row.ref != "refs/heads/" + branch:
            raise PageError("publication_remote_ref_mismatch")
        return row.object.sha

    def commit(self, sha):
        row = GitCommit.model_validate(self.call("publication_commit", self.repository, sha))
        if row.sha != sha:
            raise PageError("publication_remote_commit_mismatch")
        return row.tree.sha

    def tree(self, sha):
        if sha not in self.trees:
            row = Tree.model_validate(self.call("source_tree", self.repository, sha))
            if len(row.tree) > 5000:
                raise PageError("publication_remote_tree_budget_exceeded")
            self.entries += len(row.tree)
            if self.entries > 20000:
                raise PageError("publication_remote_tree_budget_exceeded")
            verify_tree(row, sha)
            self.trees[sha] = {entry.path: entry for entry in row.tree}
        return self.trees[sha]

    def lookup(self, root, path):
        sha = root
        parts = path.split("/")
        for index, name in enumerate(parts):
            entries = self.tree(sha)
            matches = [key for key in entries if key.casefold() == name.casefold()]
            if matches and matches != [name]:
                raise PageError("publication_remote_path_collision")
            entry = entries.get(name)
            if entry is None:
                return None
            if index == len(parts) - 1:
                return entry
            if entry.type != "tree" or entry.mode != "040000":
                raise PageError("publication_remote_unsafe_path")
            sha = entry.sha

    def blob(self, sha):
        if sha not in self.blobs:
            row = Blob.model_validate(self.call("source_blob", self.repository, sha))
            try:
                data = base64.b64decode("".join(row.content.split()), validate=True)
            except (ValueError, binascii.Error):
                raise PageError("publication_remote_blob_invalid") from None
            if row.sha != sha or row.size != len(data) or git_sha("blob", data) != sha:
                raise PageError("publication_remote_blob_invalid")
            self.downloaded += len(data)
            if self.downloaded > MAX_BUNDLE_BYTES:
                raise PageError("publication_remote_blob_budget_exceeded")
            self.blobs[sha] = data
        return self.blobs[sha]

    def verify_preconditions(self, plan, root):
        for condition in plan.preconditions:
            entry = self.lookup(root, condition.path)
            if condition.sha256 is None:
                if entry is not None:
                    raise PageError("publication_remote_destination_mismatch")
            elif (
                entry is None
                or entry.type != "blob"
                or entry.mode != "100644"
                or digest_bytes(self.blob(entry.sha)) != condition.sha256
            ):
                raise PageError("publication_remote_destination_mismatch")

    def overlay(self, root, changes, payloads):
        updates = {}
        for change in changes:
            current = updates
            parts = change.path.split("/")
            for part in parts[:-1]:
                current = current.setdefault(part, {})
            data = payloads.get(change.path)
            current[parts[-1]] = (
                None
                if change.action == "delete"
                else TreeEntry(
                    path=parts[-1],
                    mode="100644",
                    type="blob",
                    sha=git_sha("blob", data),
                    size=len(data),
                )
            )

        def rewrite(sha, updates):
            entries = dict(self.tree(sha)) if sha else {}
            for name, value in updates.items():
                if isinstance(value, dict):
                    prior = entries.get(name)
                    child = rewrite(prior.sha if prior else None, value)
                    value = (
                        TreeEntry(path=name, mode="040000", type="tree", sha=child)
                        if self.new_trees[child]
                        else None
                    )
                if value is None:
                    entries.pop(name, None)
                else:
                    entries[name] = value
            result = list(entries.values())
            key = tree_sha(result)
            self.new_trees[key] = result
            return key

        return rewrite(root, updates)
