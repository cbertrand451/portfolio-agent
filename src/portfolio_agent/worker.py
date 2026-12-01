"""Pure, deterministic simulated execution; no network, subprocesses, or LLMs."""

import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from .models import Snapshot, Task, TaskState


def stage_input_hash(task: Task) -> str:
    """Versioned simulated-stage contract; exclude leases and retry bookkeeping."""
    values = {
        "contract": "simulated-stage-v1",
        "task_id": task.id,
        "repository": task.repository,
        "stages": task.stages,
        "checkpoint": task.checkpoint,
        "outputs": task.outputs,
        "fail_once": task.fail_once,
        "failure_seen": task.simulated_failure_seen,
    }
    if task.analysis_job is not None:
        values["contract"] = "analysis-stage-v1"
        values["analysis_job"] = task.analysis_job.model_dump(mode="json")
    if task.generation_job is not None:
        values["contract"] = "generation-stage-v1"
        values["generation_job"] = task.generation_job.model_dump(mode="json")
        values["reviewed_draft_sha256"] = task.reviewed_draft_sha256
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def require_owner(snapshot: Snapshot, claim: Task, now: float) -> Task:
    task = snapshot.tasks[claim.id]
    if (
        task.state != TaskState.RUNNING
        or task.owner_token != claim.owner_token
        or (task.lease_until or 0) <= now
        or stage_input_hash(task) != stage_input_hash(claim)
    ):
        raise ValueError("stale or expired worker ownership")
    return task


@dataclass(frozen=True)
class StageResult:
    outcome: Literal["completed", "approval", "failure"]
    output: str | None = None
    analysis: str | None = None
    draft: str | None = None


class SimulatedWorker:
    def execute(self, task: Task) -> StageResult:
        if task.analysis_job is not None or task.generation_job is not None:
            raise ValueError("real jobs cannot use a simulated worker")
        if task.fail_once and not task.simulated_failure_seen:
            return StageResult("failure")
        if task.checkpoint == len(task.stages):
            return StageResult("completed")
        stage = task.stages[task.checkpoint]
        if stage == "approval":
            return StageResult("approval")
        return StageResult("completed", f"simulated:{stage}:{task.repository}")
