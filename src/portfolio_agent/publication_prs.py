"""Explicit draft-PR delivery with durable reservation and conservative reconciliation."""

import base64
import time
from pathlib import Path

from pydantic import Field, TypeAdapter

from .config import RepositoryName
from .content_models import Digest
from .design_reviews import DesignReviews
from .github import GitHubError, PublicRepository
from .pages import PageError
from .publication_git import RemoteGit
from .publication_models import (
    BaseBranch,
    PublicationRequest,
    commit_body,
    pull_body,
    request_summary,
)
from .publishing import Publishing, identity, read_plan
from .source import GitSHA, ObjectID, Response, git_sha


class PullRepository(Response):
    id: int = Field(gt=0, strict=True)
    full_name: RepositoryName


class PullSide(Response):
    ref: str
    sha: GitSHA
    repo: PullRepository


class PullAuthor(Response):
    id: int = Field(gt=0, strict=True)


class CommitPerson(Response):
    name: str = Field(max_length=200)
    email: str = Field(max_length=254)
    date: str = Field(max_length=40)


class CreatedCommit(Response):
    sha: GitSHA
    tree: ObjectID
    parents: tuple[ObjectID, ...] = Field(min_length=1, max_length=1)
    message: str = Field(max_length=1000)
    author: CommitPerson
    committer: CommitPerson


class Pull(Response):
    number: int = Field(gt=0, strict=True)
    title: str = Field(max_length=1000)
    body: str | None = Field(max_length=60000)
    html_url: str
    draft: bool = Field(strict=True)
    state: str
    merged_at: str | None = None
    user: PullAuthor
    head: PullSide
    base: PullSide


class PublicationPRs:
    schema = "publication_schema"
    table = "publication_requests"
    audit = "publication_audit"
    backup_label = "publication-prs"

    def __init__(self, config, database, artifacts, api, clock=time.time):
        self.config, self.database, self.artifacts, self.api, self.clock = (
            config,
            database,
            artifacts,
            api,
            clock,
        )
        self.publishing = Publishing(config, database, artifacts)

    @staticmethod
    def _initialize(db):
        db.execute("CREATE TABLE IF NOT EXISTS publication_schema(version INTEGER NOT NULL)")
        rows = db.execute("SELECT version FROM publication_schema").fetchall()
        if not rows:
            db.execute("INSERT INTO publication_schema VALUES (1)")
        elif len(rows) != 1 or rows[0][0] != 1:
            raise PageError("publication_unsupported_schema")
        db.execute(
            "CREATE TABLE IF NOT EXISTS publication_requests("
            "request_sha256 TEXT PRIMARY KEY,payload TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS publication_audit(sequence INTEGER PRIMARY KEY,"
            "request_sha256 TEXT NOT NULL,event TEXT NOT NULL,timestamp INTEGER NOT NULL)"
        )

    @staticmethod
    def _get(db, key):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='publication_schema'").fetchone():
            return None
        row = db.execute(
            "SELECT payload FROM publication_requests WHERE request_sha256=?", (key,)
        ).fetchone()
        return PublicationRequest.model_validate_json(row[0]) if row else None

    def get(self, key):
        key = TypeAdapter(Digest).validate_python(key)
        with self.database.transaction(readonly=True) as db:
            row = self._get(db, key)
        if row is None:
            raise PageError("publication_request_not_found")
        return row

    def status(self, key):
        return request_summary(self.get(key))

    @staticmethod
    def _repository(remote, expected_id=None):
        repository = PublicRepository.model_validate(remote.call("repository", remote.repository))
        if (
            repository.full_name.casefold() != remote.repository
            or repository.private
            or repository.archived
            or (expected_id is not None and repository.id != expected_id)
        ):
            raise PageError("publication_destination_identity_changed")
        return repository

    @staticmethod
    def _actor(remote):
        row = remote.call("authenticated_user")
        value = row.id if hasattr(row, "id") else PullAuthor.model_validate(row).id
        if type(value) is not int or value <= 0:
            raise PageError("publication_actor_invalid")
        return value

    def bind(self, directory, repository, base_branch):
        repository = TypeAdapter(RepositoryName).validate_python(repository).casefold()
        base_branch = TypeAdapter(BaseBranch).validate_python(base_branch)
        directory = directory.absolute().resolve()
        plan, payloads = read_plan(directory)
        if self.publishing.check(directory)["status"] != "ready_for_review":
            raise PageError("publication_plan_not_ready")
        remote = RemoteGit(self.api, repository)
        metadata = self._repository(remote)
        actor = self._actor(remote)
        base_sha = remote.ref(base_branch)
        base_tree = remote.commit(base_sha)
        remote.verify_preconditions(plan, base_tree)
        tree_sha = remote.overlay(base_tree, plan.changes, payloads)
        context = dict(
            plan_sha256=plan.plan_sha256,
            repository=repository,
            repository_id=metadata.id,
            base_branch=base_branch,
            base_sha=base_sha,
            base_tree=base_tree,
            tree_sha=tree_sha,
            actor_id=actor,
        )
        key = identity(context)
        with self.database.transaction(readonly=True) as db:
            previous = self._get(db, key)
        if previous is not None:
            return previous
        if (
            remote.ref(base_branch) != base_sha
            or self.publishing.check(directory)["status"] != "ready_for_review"
        ):
            raise PageError("publication_base_changed")
        self._repository(remote, metadata.id)
        request = PublicationRequest(
            request_sha256=key,
            plan_directory=str(directory),
            packages=plan.packages,
            bound_at=int(self.clock()),
            **context,
        )
        DesignReviews._backup(self)
        with self.database.transaction() as db:
            self._initialize(db)
            previous = self._get(db, key)
            if previous is not None:
                return previous
            # Package review decisions are immutable, but must still be authoritative here.
            validate_request_sources(db, request)
            db.execute(
                "INSERT INTO publication_requests VALUES (?,?)", (key, request.model_dump_json())
            )
            db.execute(
                "INSERT INTO publication_audit(request_sha256,event,timestamp) VALUES (?,?,?)",
                (key, "bound", request.bound_at),
            )
        return request

    def _validated(self, request):
        directory = Path(request.plan_directory)
        plan, payloads = read_plan(directory)
        if (
            plan.plan_sha256 != request.plan_sha256
            or plan.packages != request.packages
            or self.publishing.check(directory)["status"] != "ready_for_review"
        ):
            raise PageError("publication_plan_changed")
        remote = RemoteGit(self.api, request.repository)
        self._repository(remote, request.repository_id)
        if self._actor(remote) != request.actor_id:
            raise PageError("publication_actor_changed")
        if (
            remote.ref(request.base_branch) != request.base_sha
            or remote.commit(request.base_sha) != request.base_tree
        ):
            raise PageError("publication_base_changed")
        remote.verify_preconditions(plan, request.base_tree)
        if remote.overlay(request.base_tree, plan.changes, payloads) != request.tree_sha:
            raise PageError("publication_tree_mismatch")
        return plan, payloads, remote

    @staticmethod
    def _ref_or_none(remote, branch):
        try:
            return remote.ref(branch)
        except GitHubError as error:
            if str(error) == "github_not_found":
                return None
            raise

    @staticmethod
    def _commit_matches(remote, request):
        row = CreatedCommit.model_validate(
            remote.call("publication_commit", request.repository, request.commit_sha)
        )
        expected = commit_body(request)
        if (
            row.sha != request.commit_sha
            or row.tree.sha != request.tree_sha
            or [p.sha for p in row.parents] != [request.base_sha]
            # GitHub's read API omits the terminal newline of ordinary Git messages.
            or row.message not in (expected["message"], expected["message"].removesuffix("\n"))
        ):
            raise PageError("publication_commit_mismatch")
        for key in ("author", "committer"):
            if getattr(row, key).model_dump() != expected[key]:
                raise PageError("publication_commit_mismatch")

    def _materialize(self, request, payloads, remote):
        existing = self._ref_or_none(remote, request.branch)
        if existing is not None:
            if existing != request.commit_sha:
                raise PageError("publication_review_branch_changed")
            self._commit_matches(remote, request)
            return
        for data in {git_sha("blob", data): data for data in payloads.values()}.values():
            result = ObjectID.model_validate(
                remote.call("publication_blob", request.repository, base64.b64encode(data).decode())
            )
            if result.sha != git_sha("blob", data):
                raise PageError("publication_created_blob_mismatch")
        for sha, entries in remote.new_trees.items():
            body = [{"path": e.path, "mode": e.mode, "type": e.type, "sha": e.sha} for e in entries]
            result = ObjectID.model_validate(
                remote.call("publication_tree", request.repository, body)
            )
            if result.sha != sha:
                raise PageError("publication_created_tree_mismatch")
        try:
            remote.call("publication_create_commit", request.repository, commit_body(request))
        except GitHubError:
            # Content-addressed immutable objects can be independently verified after uncertainty.
            self._commit_matches(remote, request)
        self._commit_matches(remote, request)
        if remote.ref(request.base_branch) != request.base_sha:
            raise PageError("publication_base_changed")
        self._repository(remote, request.repository_id)
        try:
            remote.call(
                "publication_create_ref", request.repository, request.branch, request.commit_sha
            )
        except GitHubError:
            if self._ref_or_none(remote, request.branch) != request.commit_sha:
                raise
        if remote.ref(request.branch) != request.commit_sha:
            raise PageError("publication_review_branch_changed")

    @staticmethod
    def _pull_matches(row, request, body):
        pull = Pull.model_validate(row)
        if (
            pull.number <= 0
            or pull.html_url.casefold()
            != f"https://github.com/{request.repository}/pull/{pull.number}"
            or pull.state != "open"
            or pull.merged_at is not None
            or not pull.draft
            or pull.user.id != request.actor_id
            or pull.title != body["title"]
            or pull.body != body["body"]
        ):
            raise PageError("publication_pr_identity_conflict")
        for side, ref, sha in (
            (pull.head, request.branch, request.commit_sha),
            (pull.base, request.base_branch, request.base_sha),
        ):
            if (
                side.ref != ref
                or side.sha != sha
                or side.repo.id != request.repository_id
                or side.repo.full_name.casefold() != request.repository
            ):
                raise PageError("publication_pr_identity_conflict")
        return pull.number

    def _opened(self, request, number):
        with self.database.transaction() as db:
            current = self._get(db, request.request_sha256)
            if current is None:
                raise PageError("publication_request_changed")
            if current.state == "opened":
                if current.pr_number != number:
                    raise PageError("publication_pr_identity_conflict")
                return current
            if current.state != "pr_reserved":
                raise PageError("publication_pr_not_reserved")
            updated = PublicationRequest.model_validate(
                {
                    **current.model_dump(),
                    "state": "opened",
                    "pr_number": number,
                    "opened_at": max(int(self.clock()), current.reserved_at),
                }
            )
            db.execute(
                "UPDATE publication_requests SET payload=? WHERE request_sha256=?",
                (updated.model_dump_json(), request.request_sha256),
            )
            db.execute(
                "INSERT INTO publication_audit(request_sha256,event,timestamp) VALUES (?,?,?)",
                (request.request_sha256, "opened", updated.opened_at),
            )
        return updated

    def open(self, key, *, apply=False):
        request = self.get(key)
        plan, payloads, remote = self._validated(request)
        body = pull_body(request, plan)
        if not apply:
            return {
                **request_summary(request),
                "apply_required": request.state != "opened",
                "proposed_pull_request": body,
            }
        if request.state == "opened":
            row = remote.call("publication_pull", request.repository, request.pr_number)
            self._pull_matches(row, request, body)
            return request_summary(request)
        if request.state == "prepared":
            self._materialize(request, payloads, remote)
        elif self._ref_or_none(remote, request.branch) != request.commit_sha:
            raise PageError("publication_review_branch_changed")
        self._repository(remote, request.repository_id)
        rows = remote.call("publication_pulls", request.repository, request.branch)
        if rows:
            if len(rows) != 1:
                raise PageError("publication_pr_identity_conflict")
            number = self._pull_matches(rows[0], request, body)
            if request.state != "pr_reserved":
                raise PageError("publication_unreserved_existing_pr")
            return request_summary(self._opened(request, number))
        if request.state == "pr_reserved":
            return {**request_summary(request), "reconciliation": "uncertain_no_matching_pr"}
        if (
            remote.ref(request.base_branch) != request.base_sha
            or remote.ref(request.branch) != request.commit_sha
        ):
            raise PageError("publication_ref_changed")
        with self.database.transaction() as db:
            current = self._get(db, key)
            if current.state != "prepared":
                return {**request_summary(current), "reconciliation": "reservation_owned_elsewhere"}
            validate_request_sources(db, current)
            request = PublicationRequest.model_validate(
                {
                    **current.model_dump(),
                    "state": "pr_reserved",
                    "reserved_at": max(int(self.clock()), current.bound_at),
                }
            )
            db.execute(
                "UPDATE publication_requests SET payload=? WHERE request_sha256=?",
                (request.model_dump_json(), key),
            )
            db.execute(
                "INSERT INTO publication_audit(request_sha256,event,timestamp) VALUES (?,?,?)",
                (key, "pr_reserved", request.reserved_at),
            )
        # Commit reservation before HTTP; uncertain outcomes must never repeat this POST.
        if (
            remote.ref(request.base_branch) != request.base_sha
            or remote.ref(request.branch) != request.commit_sha
        ):
            raise PageError("publication_ref_changed")
        row = remote.call("publication_create_pull", request.repository, body)
        number = self._pull_matches(row, request, body)
        return request_summary(self._opened(request, number))


def validate_request_sources(db, request):
    from .card_reviews import CardDesignReview
    from .design_models import DesignReview
    from .scene_reviews import SceneDesignReview

    for package in request.packages:
        table, model = {
            "card": ("card_design_reviews", CardDesignReview),
            "reader": ("design_reviews", DesignReview),
            "project_scene": ("scene_design_reviews", SceneDesignReview),
        }[package.kind]
        row = db.execute(
            f"SELECT payload FROM {table} WHERE package_sha256=?", (package.package_sha256,)
        ).fetchone()
        review = model.model_validate_json(row[0]) if row else None
        if (
            review is None
            or review.state != "approved"
            or review.repository != package.repository
            or identity(review.model_dump(mode="json")) != package.review_sha256
            or review.author_context_review != "absent"
        ):
            raise PageError("publication_source_review_changed")


def validate_publication_rows(db):
    requests = {}
    for row in db.execute("SELECT * FROM publication_requests"):
        request = PublicationRequest.model_validate_json(row["payload"])
        if request.request_sha256 != row["request_sha256"]:
            raise PageError("publication_invalid_request")
        validate_request_sources(db, request)
        requests[request.request_sha256] = request
    events = {key: [] for key in requests}
    for row in db.execute("SELECT * FROM publication_audit ORDER BY sequence"):
        if (
            row["request_sha256"] not in requests
            or type(row["sequence"]) is not int
            or row["sequence"] <= 0
            or type(row["timestamp"]) is not int
        ):
            raise PageError("publication_invalid_audit")
        events[row["request_sha256"]].append((row["event"], row["timestamp"]))
    for key, request in requests.items():
        expected = [("bound", request.bound_at)]
        if request.state != "prepared":
            expected.append(("pr_reserved", request.reserved_at))
        if request.state == "opened":
            expected.append(("opened", request.opened_at))
        if events[key] != expected:
            raise PageError("publication_invalid_audit")
