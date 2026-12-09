"""Read-only merge pipeline evidence for an authorized testing handoff."""

import json
import re

from uer_state.mcp_gateway import ToolCall
from uer_state.storage import StorageReadError


_WAITING = frozenset({"created", "waiting_for_resource", "preparing", "pending", "running", "scheduled"})


def _read(read_call: ToolCall, tool: str, arguments: dict, expected_type: type) -> dict | list:
    response = read_call(tool, arguments)
    if not isinstance(response, dict) or response.get("isError") is True:
        raise StorageReadError("GitLab MCP did not provide deployment evidence")
    blocks = response.get("content")
    if (not isinstance(blocks, list) or len(blocks) != 1 or
            not isinstance(blocks[0], dict) or blocks[0].get("type") != "text"):
        raise StorageReadError("Invalid GitLab MCP deployment response")
    value = json.loads(blocks[0].get("text", ""))
    if not isinstance(value, expected_type) or (
            expected_type is list and not all(isinstance(item, dict) for item in value)):
        raise StorageReadError("Invalid GitLab MCP deployment evidence")
    return value


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def check_merge_pipeline(
    read_call: ToolCall,
    project_id: int,
    mr_iid: int,
    expected_merge_sha: str,
    *,
    required_job: str | None = None,
    expected_target_branch: str | None = None,
) -> dict:
    """Check the latest push pipeline of the merged MR and, if required, its deploy job."""
    if not isinstance(expected_merge_sha, str) or not re.fullmatch(r"[a-f0-9]{40}", expected_merge_sha):
        raise ValueError("expected_merge_sha must be a full Git SHA")
    if required_job is not None and (not isinstance(required_job, str) or not required_job.strip()):
        raise ValueError("required_job must be a non-empty GitLab job name")
    project = {"projectId": str(project_id)}
    mr = _read(read_call, "get_mr_details", {**project, "mrIid": mr_iid}, dict)
    target_branch = mr.get("target_branch")
    valid_target = isinstance(target_branch, str) and re.fullmatch(r"[^\s]+", target_branch) is not None
    evidence = {
        "merge_sha": expected_merge_sha,
        "target_branch": expected_target_branch or (target_branch if valid_target else None),
    }

    def result(status: str, reason: str, **observed_ids: int) -> dict:
        return {**evidence, **observed_ids, "status": status, "reason": reason}

    if (mr.get("project_id") != project_id or mr.get("target_project_id", project_id) != project_id or
            mr.get("iid") != mr_iid or mr.get("state") != "merged" or not valid_target or
            (expected_target_branch is not None and target_branch != expected_target_branch) or
            mr.get("merge_commit_sha") != expected_merge_sha):
        return result("BLOCKED", "MERGE_SNAPSHOT_MISMATCH")

    def check_latest_pipeline() -> dict:
        pipelines = _read(read_call, "list_project_pipelines",
                          {**project, "ref": target_branch, "sha": expected_merge_sha}, list)
        if not pipelines:
            return result("PENDING", "PIPELINE_NOT_CREATED")
        if any(not _positive_id(pipeline.get("id")) or pipeline.get("project_id") != project_id or
               pipeline.get("ref") != target_branch or pipeline.get("sha") != expected_merge_sha or
               pipeline.get("source") != "push" or not isinstance(pipeline.get("status"), str)
               for pipeline in pipelines) or len({p["id"] for p in pipelines}) != len(pipelines):
            return result("BLOCKED", "PIPELINE_SNAPSHOT_MISMATCH")
        pipeline = max(pipelines, key=lambda item: item["id"])
        if pipeline["status"] in _WAITING:
            return result("PENDING", "PIPELINE_IN_PROGRESS", pipeline_id=pipeline["id"])
        if pipeline["status"] != "success":
            return result("BLOCKED", "PIPELINE_NOT_SUCCESSFUL", pipeline_id=pipeline["id"])
        return result("READY", "PIPELINE_SUCCEEDED", pipeline_id=pipeline["id"])

    pipeline = check_latest_pipeline()
    if pipeline["status"] != "READY" or required_job is None:
        return pipeline
    pipeline_id = pipeline["pipeline_id"]
    jobs = _read(read_call, "list_pipeline_jobs", {**project, "pipelineId": pipeline_id}, list)
    deploys = [job for job in jobs if job.get("name") == required_job]
    if any(not _positive_id(job.get("id")) or job.get("ref") != target_branch or
           not isinstance(job.get("pipeline"), dict) or job["pipeline"].get("id") != pipeline_id or
           not isinstance(job.get("commit"), dict) or job["commit"].get("id") != expected_merge_sha or
           not isinstance(job.get("status"), str) or
           type(job.get("retried", False)) is not bool for job in deploys
           ) or len({job["id"] for job in deploys}) != len(deploys):
        return result("BLOCKED", "DEPLOY_SNAPSHOT_MISMATCH", pipeline_id=pipeline_id)
    current_deploys = [job for job in deploys if not job.get("retried", False)]
    if not current_deploys:
        return result("BLOCKED", "DEPLOY_JOB_MISSING", pipeline_id=pipeline_id)
    deploy = max(current_deploys, key=lambda item: item["id"])
    deploy_ids = {"pipeline_id": pipeline_id, "job_id": deploy["id"]}
    if deploy["status"] in _WAITING:
        return result("PENDING", "DEPLOY_IN_PROGRESS", **deploy_ids)
    if deploy["status"] != "success":
        return result("BLOCKED", "DEPLOY_NOT_SUCCESSFUL", **deploy_ids)

    latest = check_latest_pipeline()
    if latest["status"] != "READY":
        return latest
    if latest["pipeline_id"] != pipeline_id:
        return result("PENDING", "PIPELINE_CHANGED", pipeline_id=latest["pipeline_id"])
    return result("READY", "DEPLOY_SUCCEEDED", **deploy_ids)


def check_paritet_deployment(read_call: ToolCall, project_id: int, mr_iid: int, expected_merge_sha: str) -> dict:
    """Keep the existing Paritet-specific branch and deployment contract."""
    return check_merge_pipeline(read_call, project_id, mr_iid, expected_merge_sha,
                                required_job="deploy_paritet", expected_target_branch="master")
