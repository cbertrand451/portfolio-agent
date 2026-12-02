"""Explicit authorization, human-merge observation and static Pages verification."""

import time
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import AwareDatetime, Field, TypeAdapter

from .content_models import Digest
from .design_reviews import DesignReviews
from .live_site import LiveSite
from .pages import PageError
from .publication_git import RemoteGit
from .publication_prs import PublicationPRs, Pull, PullAuthor, validate_request_sources
from .publishing import INDEX_PATH, identity, read_plan, target_prefix
from .release_models import (
    CheckEvidence,
    CheckRequirement,
    PagesURL,
    PublicationRelease,
    StaticVerification,
    release_summary,
)
from .source import GitSHA, ObjectID, Response


class App(Response):
    id: int = Field(gt=0, strict=True)


class CheckRun(Response):
    id: int = Field(gt=0, strict=True)
    name: str
    head_sha: GitSHA
    status: str
    conclusion: str | None
    app: App


class Checks(Response):
    total_count: int = Field(ge=0, le=100, strict=True)
    check_runs: tuple[CheckRun, ...] = Field(max_length=100)


class ReleasePull(Pull):
    merged: bool = Field(strict=True)
    merge_commit_sha: GitSHA | None = None
    merged_by: PullAuthor | None = None
    merged_at: AwareDatetime | None = None


class MergeCommit(Response):
    sha: GitSHA
    tree: ObjectID
    parents: tuple[ObjectID, ...] = Field(min_length=1, max_length=2)


class Pages(Response):
    html_url: PagesURL


class Deployment(Response):
    id: int = Field(gt=0, strict=True)
    sha: GitSHA
    environment: str


class DeploymentStatus(Response):
    id: int = Field(gt=0, strict=True)
    state: str
    environment_url: str
    deployment_url: str


class Releases:
    schema, table, audit, backup_label = (
        "release_schema",
        "publication_releases",
        "release_audit",
        "publication-releases",
    )

    def __init__(self, config, database, artifacts, api=None, clock=time.time, live_site=None):
        self.config, self.database, self.artifacts, self.api, self.clock = (
            config,
            database,
            artifacts,
            api,
            clock,
        )
        self.prs = PublicationPRs(config, database, artifacts, api, clock=clock)
        self.live_site = live_site or LiveSite()

    @staticmethod
    def _initialize(db):
        db.execute("CREATE TABLE IF NOT EXISTS release_schema(version INTEGER NOT NULL)")
        rows = db.execute("SELECT version FROM release_schema").fetchall()
        if not rows:
            db.execute("INSERT INTO release_schema VALUES (1)")
        elif len(rows) != 1 or rows[0][0] != 1:
            raise PageError("publication_release_unsupported_schema")
        db.execute(
            "CREATE TABLE IF NOT EXISTS publication_releases("
            "authorization_sha256 TEXT PRIMARY KEY,payload TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS release_audit(sequence INTEGER PRIMARY KEY,"
            "authorization_sha256 TEXT NOT NULL,event TEXT NOT NULL,timestamp INTEGER NOT NULL)"
        )

    @staticmethod
    def _get(db, key):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='release_schema'").fetchone():
            return None
        row = db.execute(
            "SELECT payload FROM publication_releases WHERE authorization_sha256=?", (key,)
        ).fetchone()
        return PublicationRelease.model_validate_json(row[0]) if row else None

    def get(self, key):
        key = TypeAdapter(Digest).validate_python(key)
        with self.database.transaction(readonly=True) as db:
            record = self._get(db, key)
        if record is None:
            raise PageError("publication_authorization_not_found")
        return record

    def status(self, key):
        release = self.get(key)
        request = self.prs.get(release.request_sha256)
        return {
            **release_summary(release),
            "targets": [
                {
                    "repository": p.repository,
                    "target": p.target,
                    "kind": p.kind,
                    "package_sha256": p.package_sha256,
                }
                for p in request.packages
            ],
        }

    @staticmethod
    def _checks(remote, head, names, policy=None):
        names = tuple(sorted(names))
        if (
            not names
            or len(names) > 10
            or len(set(names)) != len(names)
            or any(
                not name.strip()
                or len(name) > 200
                or any(ord(c) < 32 or ord(c) == 127 for c in name)
                for name in names
            )
        ):
            raise PageError("publication_required_checks_invalid")
        rows = Checks.model_validate(remote.call("publication_checks", remote.repository, head))
        if rows.total_count != len(rows.check_runs):
            raise PageError("publication_required_checks_incomplete")
        evidence = []
        for name in names:
            found = [run for run in rows.check_runs if run.name == name]
            if len(found) != 1:
                raise PageError("publication_required_check_missing_or_ambiguous")
            run = found[0]
            if run.head_sha != head or run.status != "completed" or run.conclusion != "success":
                raise PageError("publication_required_check_not_successful")
            evidence.append(
                CheckEvidence(name=name, app_id=run.app.id, run_id=run.id, head_sha=head)
            )
        if policy is not None and [(p.name, p.app_id) for p in evidence] != [
            (p.name, p.app_id) for p in policy
        ]:
            raise PageError("publication_check_producer_changed")
        return tuple(evidence)

    @staticmethod
    def _site(remote, request, site_url):
        site_url = TypeAdapter(PagesURL).validate_python(site_url)
        owner, name = request.repository.split("/", 1)
        parsed = urlsplit(site_url)
        path = "/" if name == owner + ".github.io" else f"/{name}/"
        if parsed.hostname != owner + ".github.io" or parsed.path.casefold() != path:
            raise PageError("publication_pages_scope_mismatch")
        pages = Pages.model_validate(remote.call("publication_pages", request.repository))
        if pages.html_url != site_url:
            raise PageError("publication_pages_url_changed")
        return site_url

    @staticmethod
    def _pull_identity(pull, request, body):
        if (
            pull.number != request.pr_number
            or pull.html_url.casefold() != request.pr_url
            or pull.user.id != request.actor_id
            or pull.title != body["title"]
            or pull.body != body["body"]
        ):
            raise PageError("publication_release_pr_changed")
        for side, ref in ((pull.head, request.branch), (pull.base, request.base_branch)):
            if (
                side.ref != ref
                or side.repo.id != request.repository_id
                or side.repo.full_name.casefold() != request.repository
            ):
                raise PageError("publication_release_pr_changed")
        if pull.head.sha != request.commit_sha:
            raise PageError("publication_release_head_changed")

    def authorize(
        self,
        request_key,
        head_sha,
        site_url,
        required_checks,
        *,
        apply=False,
        authorization_sha256=None,
    ):
        from .publication_models import pull_body

        request = self.prs.get(request_key)
        if request.state != "opened" or head_sha != request.commit_sha:
            raise PageError("publication_release_exact_opened_commit_required")
        plan, _, remote = self.prs._validated(request)
        pull = ReleasePull.model_validate(
            remote.call("publication_pull", request.repository, request.pr_number)
        )
        self._pull_identity(pull, request, pull_body(request, plan))
        if pull.merged or pull.state != "open" or pull.base.sha != request.base_sha:
            raise PageError("publication_release_pr_not_open")
        if remote.ref(request.branch) != request.commit_sha:
            raise PageError("publication_review_branch_changed")
        checks = self._checks(remote, request.commit_sha, required_checks)
        site_url = self._site(remote, request, site_url)
        context = dict(
            request_sha256=request_key,
            request_digest=identity(request.model_dump(mode="json")),
            repository=request.repository,
            repository_id=request.repository_id,
            actor_id=request.actor_id,
            pr_number=request.pr_number,
            head_sha=request.commit_sha,
            base_sha=request.base_sha,
            tree_sha=request.tree_sha,
            plan_sha256=request.plan_sha256,
            site_url=site_url,
            required_checks=tuple(CheckRequirement(name=c.name, app_id=c.app_id) for c in checks),
        )
        serial = {
            k: [v.model_dump() for v in value] if k == "required_checks" else value
            for k, value in context.items()
        }
        key = identity(serial)
        if apply and authorization_sha256 != key:
            raise PageError("publication_authorization_digest_mismatch")
        with self.database.transaction(readonly=True) as db:
            prior = self._get(db, key)
        if prior:
            return {**release_summary(prior), "already_recorded": True}
        release = PublicationRelease(
            authorization_sha256=key,
            authorization_checks=checks,
            authorized_at=int(self.clock()),
            **context,
        )
        if not apply:
            return {
                **release_summary(release),
                "publication_authorized": False,
                "apply_required": True,
            }
        if (
            remote.ref(request.base_branch) != request.base_sha
            or remote.ref(request.branch) != request.commit_sha
        ):
            raise PageError("publication_ref_changed")
        DesignReviews._backup(self)
        with self.database.transaction() as db:
            self._initialize(db)
            prior = self._get(db, key)
            if prior:
                return release_summary(prior)
            self._current_request(db, request)
            db.execute(
                "INSERT INTO publication_releases VALUES (?,?)", (key, release.model_dump_json())
            )
            db.execute(
                "INSERT INTO release_audit(authorization_sha256,event,timestamp) VALUES (?,?,?)",
                (key, "authorized", release.authorized_at),
            )
        return release_summary(release)

    @staticmethod
    def _current_request(db, request):
        if PublicationPRs._get(db, request.request_sha256) != request:
            raise PageError("publication_request_changed")
        validate_request_sources(db, request)

    def _context(self, release):
        from .publication_models import pull_body

        request = self.prs.get(release.request_sha256)
        if identity(request.model_dump(mode="json")) != release.request_digest:
            raise PageError("publication_request_changed")
        plan, _ = read_plan(Path(request.plan_directory))
        if plan.plan_sha256 != release.plan_sha256 or plan.packages != request.packages:
            raise PageError("publication_plan_changed")
        payloads = {}
        for binding in request.packages:
            current, files = self.prs.publishing._approved(Path(binding.directory), binding.kind)
            if current != binding:
                raise PageError("publication_source_changed")
            prefix = target_prefix(binding.repository, binding.target)
            payloads.update({prefix + "/" + path: data for path, data in files.items()})
        remote = RemoteGit(self.api, request.repository)
        self.prs._repository(remote, request.repository_id)
        if self.prs._actor(remote) != release.actor_id:
            raise PageError("publication_actor_changed")
        self._site(remote, request, release.site_url)
        pull = ReleasePull.model_validate(
            remote.call("publication_pull", request.repository, request.pr_number)
        )
        self._pull_identity(pull, request, pull_body(request, plan))
        self._checks(
            remote,
            release.head_sha,
            [p.name for p in release.required_checks],
            release.required_checks,
        )
        return request, pull, payloads, remote

    def _transition(self, release, request, event, **fields):
        with self.database.transaction() as db:
            current = self._get(db, release.authorization_sha256)
            if current != release:
                raise PageError("publication_release_changed")
            self._current_request(db, request)
            updated = PublicationRelease.model_validate({**release.model_dump(), **fields})
            db.execute(
                "UPDATE publication_releases SET payload=? WHERE authorization_sha256=?",
                (updated.model_dump_json(), release.authorization_sha256),
            )
            stamp = {
                "revoked": updated.revoked_at,
                "merged": updated.merged_at,
                "verified": updated.verification.checked_at if updated.verification else None,
            }[event]
            db.execute(
                "INSERT INTO release_audit(authorization_sha256,event,timestamp) VALUES (?,?,?)",
                (release.authorization_sha256, event, stamp),
            )
            if event == "verified":
                self._record_registry(db, request, release.authorization_sha256)
        return updated

    @staticmethod
    def _record_registry(db, request, authorization):
        import json

        from .github import PublicRepository
        from .models import Snapshot
        from .projects import ProjectCommands, ProjectState

        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='project_schema'").fetchone():
            return
        snapshot = Snapshot.model_validate_json(
            db.execute("SELECT payload FROM state WHERE id=1").fetchone()[0]
        )
        seen = set()
        for package in request.packages:
            table = {
                "card": "card_design_reviews",
                "reader": "design_reviews",
                "project_scene": "scene_design_reviews",
            }[package.kind]
            review = json.loads(
                db.execute(
                    f"SELECT payload FROM {table} WHERE package_sha256=?", (package.package_sha256,)
                ).fetchone()[0]
            )
            task = snapshot.tasks[review["generation_task_id"]]
            repository_id = task.generation_job.analysis_job.repository_id
            if repository_id in seen:
                continue
            seen.add(repository_id)
            registry = db.execute(
                "SELECT payload,present FROM repositories WHERE id=?", (repository_id,)
            ).fetchone()
            project = db.execute(
                "SELECT state FROM projects WHERE repository_id=?", (repository_id,)
            ).fetchone()
            if (
                registry
                and registry["present"]
                and project
                and project["state"] in {"draft", "published"}
                and PublicRepository.model_validate_json(registry["payload"]).full_name.casefold()
                == package.repository.casefold()
            ):
                ProjectCommands._change(
                    db,
                    repository_id,
                    project["state"],
                    ProjectState.PUBLISHED,
                    "publication_verified:" + authorization,
                    "publication-cli",
                )

    def revoke(self, key, *, apply=False):
        release = self.get(key)
        if release.state == "revoked":
            return release_summary(release)
        if release.state != "authorized":
            raise PageError("publication_release_already_completed")
        if not apply:
            return {**release_summary(release), "apply_required": True}
        request = self.prs.get(release.request_sha256)
        remote = RemoteGit(self.api, request.repository)
        self.prs._repository(remote, request.repository_id)
        if self.prs._actor(remote) != release.actor_id:
            raise PageError("publication_actor_changed")
        pull = ReleasePull.model_validate(
            remote.call("publication_pull", request.repository, request.pr_number)
        )
        if pull.number != request.pr_number or pull.base.repo.id != request.repository_id:
            raise PageError("publication_release_pr_changed")
        if pull.merged:
            raise PageError("publication_release_already_merged")
        updated = self._transition(
            release,
            request,
            "revoked",
            state="revoked",
            revoked_at=max(int(self.clock()), release.authorized_at),
        )
        return release_summary(updated)

    def observe_merge(self, key):
        release = self.get(key)
        if release.state == "revoked":
            raise PageError("publication_authorization_revoked")
        request, pull, _, remote = self._context(release)
        if not pull.merged:
            if release.state in {"merged", "verified"}:
                raise PageError("publication_merge_changed")
            if (
                pull.state != "open"
                or pull.base.sha != release.base_sha
                or remote.ref(request.base_branch) != release.base_sha
            ):
                raise PageError("publication_release_base_changed")
            return {**release_summary(release), "observation_status": "awaiting_manual_merge"}
        if (
            pull.state != "closed"
            or pull.draft
            or pull.merge_commit_sha is None
            or pull.merged_by is None
            or pull.merged_at is None
            or pull.merged_at.timestamp() < release.authorized_at
        ):
            raise PageError("publication_merge_evidence_invalid")
        merged = MergeCommit.model_validate(
            remote.call("publication_commit", release.repository, pull.merge_commit_sha)
        )
        parents = [p.sha for p in merged.parents]
        if (
            merged.sha != pull.merge_commit_sha
            or merged.tree.sha != release.tree_sha
            or parents not in ([release.base_sha], [release.base_sha, release.head_sha])
            or remote.ref(request.base_branch) != merged.sha
        ):
            raise PageError("publication_merged_tree_or_base_changed")
        # Verify the tree object itself; commit-to-tree identity is trusted to GitHub HTTPS.
        remote.tree(merged.tree.sha)
        if release.state in {"merged", "verified"}:
            if release.merge_commit_sha != merged.sha:
                raise PageError("publication_merge_changed")
            return {**release_summary(release), "observation_status": "merge_verified"}
        updated = self._transition(
            release,
            request,
            "merged",
            state="merged",
            merged_at=max(int(self.clock()), release.authorized_at),
            merge_commit_sha=merged.sha,
            merger_id=pull.merged_by.id,
        )
        return {**release_summary(updated), "observation_status": "merge_verified"}

    @staticmethod
    def _deployment(remote, release, deployment_id):
        deployment = Deployment.model_validate(
            remote.call("publication_deployment", release.repository, deployment_id)
        )
        if (
            deployment.id != deployment_id
            or deployment.sha != release.merge_commit_sha
            or deployment.environment != "github-pages"
        ):
            raise PageError("publication_deployment_identity_mismatch")
        rows = remote.call("publication_deployment_statuses", release.repository, deployment_id)
        if not rows:
            return None
        statuses = [DeploymentStatus.model_validate(row) for row in rows]
        latest = max(statuses, key=lambda status: status.id)
        if (
            latest.deployment_url.casefold()
            != f"https://api.github.com/repos/{release.repository}/deployments/{deployment_id}"
        ):
            raise PageError("publication_deployment_identity_mismatch")
        if latest.state != "success":
            return latest
        if TypeAdapter(PagesURL).validate_python(latest.environment_url) != release.site_url:
            raise PageError("publication_deployment_url_changed")
        return latest

    def verify(self, key, deployment_id):
        if type(deployment_id) is not int or deployment_id <= 0:
            raise PageError("publication_deployment_id_invalid")
        observation = self.observe_merge(key)
        if observation["observation_status"] != "merge_verified":
            return observation
        release = self.get(key)
        request, _, payloads, remote = self._context(release)
        if remote.ref(request.base_branch) != release.merge_commit_sha:
            raise PageError("publication_release_base_changed")
        status = self._deployment(remote, release, deployment_id)
        if status is None or status.state != "success":
            return {
                **release_summary(release),
                "observation_status": "deployment_not_successful",
                "currently_verified": False,
            }
        entry = remote.lookup(release.tree_sha, INDEX_PATH)
        if entry is None or entry.mode != "100644" or entry.type != "blob":
            raise PageError("publication_deployed_index_invalid")
        payloads[INDEX_PATH] = remote.blob(entry.sha)
        try:
            files = self.live_site.verify(release.site_url, payloads)
        except PageError as error:
            return {
                **release_summary(release),
                "observation_status": "served_output_check_failed",
                "currently_verified": False,
                "reason": str(error),
            }
        latest = self._deployment(remote, release, deployment_id)
        self._site(remote, request, release.site_url)
        if latest != status or remote.ref(request.base_branch) != release.merge_commit_sha:
            raise PageError("publication_deployment_changed_during_verification")
        proof = StaticVerification(
            deployment_id=deployment_id,
            deployment_status_id=status.id,
            commit_sha=release.merge_commit_sha,
            site_url=release.site_url,
            files=files,
            checked_at=max(int(self.clock()), release.merged_at),
        )
        if release.state != "verified":
            release = self._transition(
                release, request, "verified", state="verified", verification=proof
            )
        return {
            **release_summary(release),
            "observation_status": "static_output_verified",
            "currently_verified": True,
        }


def validate_release_rows(db):
    records = {}
    for row in db.execute("SELECT * FROM publication_releases"):
        release = PublicationRelease.model_validate_json(row["payload"])
        request = PublicationPRs._get(db, release.request_sha256)
        if (
            row["authorization_sha256"] != release.authorization_sha256
            or request is None
            or request.state != "opened"
            or identity(request.model_dump(mode="json")) != release.request_digest
        ):
            raise PageError("publication_release_request_mismatch")
        for name, value in {
            "repository": request.repository,
            "repository_id": request.repository_id,
            "actor_id": request.actor_id,
            "pr_number": request.pr_number,
            "head_sha": request.commit_sha,
            "base_sha": request.base_sha,
            "tree_sha": request.tree_sha,
            "plan_sha256": request.plan_sha256,
        }.items():
            if getattr(release, name) != value:
                raise PageError("publication_release_request_mismatch")
        records[release.authorization_sha256] = release
        if release.authorized_at < request.bound_at:
            raise PageError("publication_release_timestamp_invalid")
        if release.verification:
            prefixes = [target_prefix(p.repository, p.target) + "/" for p in request.packages]
            if any(
                f.path != INDEX_PATH and not any(f.path.startswith(prefix) for prefix in prefixes)
                for f in release.verification.files
            ):
                raise PageError("publication_release_file_scope_invalid")
    events = {key: [] for key in records}
    for row in db.execute("SELECT * FROM release_audit ORDER BY sequence"):
        if (
            row["authorization_sha256"] not in records
            or type(row["sequence"]) is not int
            or row["sequence"] <= 0
            or type(row["timestamp"]) is not int
        ):
            raise PageError("publication_release_audit_invalid")
        events[row["authorization_sha256"]].append((row["event"], row["timestamp"]))
    for key, release in records.items():
        expected = [("authorized", release.authorized_at)]
        if release.state == "revoked":
            expected.append(("revoked", release.revoked_at))
        if release.state in {"merged", "verified"}:
            expected.append(("merged", release.merged_at))
        if release.state == "verified":
            expected.append(("verified", release.verification.checked_at))
        if events[key] != expected:
            raise PageError("publication_release_audit_invalid")
