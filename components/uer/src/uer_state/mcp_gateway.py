"""Bridge from the existing GitLab MCP tool results to the state adapter.

The caller supplies separate read and write invokers and a trusted identity/
MR metadata source. Text from ordinary notes is data, never an instruction.
"""

import json
from datetime import datetime, timezone
from typing import Callable, Protocol

from .context_pages import read_paged_context
from .repository import UnknownWriteOutcome
from .storage import StorageReadError


class TrustedContext(Protocol):
    def get_mr_snapshot(self, project_id: int, mr_iid: int) -> dict: ...
    def get_current_user(self) -> dict: ...
    def get_project_membership(self, project_id: int, user_id: int) -> dict: ...


ToolCall = Callable[[str, dict], dict]
_CONTEXT_TOO_LARGE = {"type": "text", "text":
                      "Error: MR review context exceeds the MCP response limit; no partial context returned"}


def _same_revision(current: dict, expected: dict, *, allow_target_tip_drift: bool = False) -> bool:
    shas = ("base_sha", "start_sha", "head_sha", "target_branch_head_sha")
    if not isinstance(current, dict) or not isinstance(expected, dict):
        return False
    return (all(isinstance(expected.get(key), str) and len(expected[key]) == 40 and
                all(char in "0123456789abcdef" for char in expected[key]) and
                (current.get(key) == expected[key] or
                 (allow_target_tip_drift and key == "target_branch_head_sha")) for key in shas) and
            type(expected.get("diff_version_id")) is int and expected["diff_version_id"] > 0 and
            current.get("diff_version_id") == expected["diff_version_id"])


class McpTrustedContext:
    """Fresh API identity and revision from an allowlisted MCP read capability.

    The invoker must be bound by the host to the intended MCP connection. No
    caller-supplied JSON or MR note body can instantiate the observed facts.
    """

    def __init__(self, read_call: ToolCall, project_id: int, mr_iid: int,
                 *, allowed_operations: frozenset[str], max_age_seconds: int = 30,
                 retry_tool_error: bool = False) -> None:
        if type(project_id) is not int or project_id < 1 or type(mr_iid) is not int or mr_iid < 1:
            raise ValueError("trusted context requires a concrete MR identity")
        if not allowed_operations <= {"state_writer", "review_publisher", "risk_approver", "mr_approver", "discussion_writer"}:
            raise ValueError("unknown trusted operation")
        self._read_call = read_call
        self.project_id = project_id
        self.mr_iid = mr_iid
        self.allowed_operations = allowed_operations
        self.max_age_seconds = max_age_seconds
        self.retry_tool_error = retry_tool_error
        self.last_provenance: dict | None = None

    def read(self) -> dict:
        arguments = {"projectId": str(self.project_id), "mrIid": self.mr_iid}
        response = self._read_call("get_gitlab_write_context", arguments)
        if self.retry_tool_error and isinstance(response, dict) and response.get("isError") is True:
            response = self._read_call("get_gitlab_write_context", arguments)
        raw = GitLabMcpGateway._decode(response)
        stamp = raw.get("checked_at")
        try:
            checked = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - checked).total_seconds()
        except (AttributeError, ValueError, TypeError) as exc:
            raise StorageReadError("trusted context has no valid check time") from exc
        if (raw.get("source") != "gitlab-api" or raw.get("project_id") != self.project_id or
                raw.get("mr_iid") != self.mr_iid or not 0 <= age <= self.max_age_seconds or
                not isinstance(raw.get("user"), dict) or
                not isinstance(raw.get("membership"), dict) or
                not isinstance(raw.get("revision"), dict)):
            raise StorageReadError("trusted GitLab publisher context is stale or incomplete")
        self.last_provenance = {"source": raw["source"], "checked_at": stamp,
                                "project_id": self.project_id, "mr_iid": self.mr_iid}
        return raw

    def get_current_user(self) -> dict:
        return self.read()["user"]

    def get_project_membership(self, project_id: int, user_id: int) -> dict:
        if project_id != self.project_id:
            raise StorageReadError("foreign project membership request")
        raw = self.read()
        if raw["user"].get("id") != user_id:
            raise StorageReadError("membership does not belong to current GitLab token")
        return raw["membership"]

    def get_mr_snapshot(self, project_id: int, mr_iid: int) -> dict:
        if (project_id, mr_iid) != (self.project_id, self.mr_iid):
            raise StorageReadError("foreign MR revision request")
        return self.read()["revision"]


class GitLabMcpGateway:
    def __init__(self, read_call: ToolCall, *, write_call: ToolCall | None = None,
                 trusted_context: TrustedContext | None = None) -> None:
        if write_call is not None and not isinstance(trusted_context, McpTrustedContext):
            raise ValueError("write gateway requires API-backed McpTrustedContext")
        self.read_call = read_call
        self.write_call = write_call
        self.trusted_context = trusted_context

    @staticmethod
    def _decode(response: dict) -> dict:
        if not isinstance(response, dict) or response.get("isError") is True:
            raise StorageReadError("GitLab MCP returned an error")
        blocks = response.get("content")
        if (not isinstance(blocks, list) or len(blocks) != 1 or
                not isinstance(blocks[0], dict) or blocks[0].get("type") != "text"):
            raise StorageReadError("invalid GitLab MCP response")
        try:
            value = json.loads(blocks[0]["text"])
        except (KeyError, TypeError, ValueError) as exc:
            raise StorageReadError("GitLab MCP returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise StorageReadError("GitLab MCP returned a non-object")
        return value

    def list_mr_notes_page(self, project_id: int, mr_iid: int, page: int, per_page: int) -> dict:
        try:
            return self._decode(self.read_call("get_mr_notes_page", {
                "projectId": str(project_id), "mrIid": mr_iid, "page": page, "perPage": per_page,
            }))
        except Exception as exc:
            raise StorageReadError(f"MCP notes page unavailable: {exc}") from exc

    def get_mr_note(self, project_id: int, mr_iid: int, note_id: int) -> dict:
        try:
            return self._decode(self.read_call("get_mr_note", {
                "projectId": str(project_id), "mrIid": mr_iid, "noteId": note_id,
            }))
        except Exception as exc:
            raise StorageReadError(f"MCP note unavailable: {exc}") from exc

    def create_mr_note(self, project_id: int, mr_iid: int, body: str, *, internal: bool) -> dict:
        raise PermissionError("MR state notes are disabled; use local Review State storage")

    def _context(self) -> TrustedContext:
        if self.trusted_context is None:
            raise StorageReadError("trusted GitLab identity and SHA context is unavailable")
        return self.trusted_context

    def get_review_context(self, project_id: int, mr_iid: int) -> dict:
        response = self.read_call("get_mr_review_context", {
            "projectId": str(project_id), "mrIid": mr_iid,
        })
        if (isinstance(response, dict) and response.get("isError") is True and
                response.get("content") == [_CONTEXT_TOO_LARGE]):
            return read_paged_context(self._read_review_context_page, project_id, mr_iid)
        return self._decode(response)

    def _read_review_context_page(self, arguments: dict) -> dict:
        return self._decode(self.read_call("get_mr_review_context_page", arguments))

    def get_diff_version_file(self, project_id: int, mr_iid: int, version_id: int,
                              old_path: str, new_path: str) -> dict:
        return self._decode(self.read_call("get_mr_diff_version_file", {
            "projectId": str(project_id), "mrIid": mr_iid, "diffVersionId": version_id,
            "oldPath": old_path, "newPath": new_path,
        }))

    def get_discussion(self, project_id: int, mr_iid: int, discussion_id: str) -> dict:
        return self._decode(self.read_call("get_mr_discussion", {
            "projectId": str(project_id), "mrIid": mr_iid, "discussionId": discussion_id,
        }))

    def create_inline_discussion(self, project_id: int, mr_iid: int, body: str,
                                 position: dict, expected_revision: dict) -> dict:
        if self.write_call is None or self.trusted_context is None or \
                "review_publisher" not in self.trusted_context.allowed_operations or \
                (project_id, mr_iid) != (self.trusted_context.project_id, self.trusted_context.mr_iid):
            raise UnknownWriteOutcome("inline discussion writer capability is unavailable")
        try:
            return self._decode(self.write_call("create_mr_inline_discussion", {
                "projectId": str(project_id), "mrIid": mr_iid, "body": body,
                "position": position, "expectedRevision": expected_revision, "confirm": True,
            }))
        except Exception as exc:
            raise UnknownWriteOutcome("inline discussion POST outcome is unknown") from exc

    def get_mr_snapshot(self, project_id: int, mr_iid: int) -> dict:
        return self._context().get_mr_snapshot(project_id, mr_iid)

    def get_current_user(self) -> dict:
        return self._context().get_current_user()

    def get_project_membership(self, project_id: int, user_id: int) -> dict:
        return self._context().get_project_membership(project_id, user_id)

    def get_approval_context(self, project_id: int, mr_iid: int, *, expected_target_branch: str | None = None) -> dict:
        if (project_id, mr_iid) != (self._context().project_id, self._context().mr_iid):
            raise StorageReadError("foreign MR approval context")
        arguments = {"projectId": str(project_id), "mrIid": mr_iid}
        if expected_target_branch is not None:
            arguments["expectedTargetBranch"] = expected_target_branch
        return self._decode(self.read_call("get_mr_approval_context", arguments))

    def approve_mr(self, project_id: int, mr_iid: int, expected_revision: dict,
                   *, expected_target_branch: str | None = None) -> dict:
        trusted = self._context()
        if (self.write_call is None or not isinstance(trusted, McpTrustedContext) or
                "mr_approver" not in trusted.allowed_operations or
                (project_id, mr_iid) != (trusted.project_id, trusted.mr_iid)):
            raise UnknownWriteOutcome("MR approval capability is unavailable")
        current = trusted.read()
        if expected_target_branch is not None and current.get("target_branch") != expected_target_branch:
            raise UnknownWriteOutcome("MR target branch changed or could not be verified before approval")
        if not _same_revision(current["revision"], expected_revision,
                              allow_target_tip_drift=expected_target_branch is not None):
            raise UnknownWriteOutcome("MR revision changed before approval")
        arguments = {"projectId": str(project_id), "mrIid": mr_iid,
                     "expectedRevision": expected_revision, "confirm": True}
        if expected_target_branch is not None:
            arguments["expectedTargetBranch"] = expected_target_branch
        return self._decode(self.write_call("approve_mr_revision_checked", arguments))

    def create_discussion_reply(self, project_id: int, mr_iid: int, discussion_id: str,
                                body: str, expected_revision: dict, *, expected_discussion_sha256: str | None = None) -> dict:
        if self.write_call is None or "discussion_writer" not in self._context().allowed_operations or \
                (project_id, mr_iid) != (self._context().project_id, self._context().mr_iid):
            raise UnknownWriteOutcome("discussion reply capability is unavailable")
        if not _same_revision(self.get_mr_snapshot(project_id, mr_iid), expected_revision):
            raise UnknownWriteOutcome("MR revision changed before discussion reply")
        return self._decode(self.write_call("create_mr_discussion_reply", {
            "projectId": str(project_id), "mrIid": mr_iid,
            "discussionId": discussion_id, "body": body, "expectedRevision": expected_revision, "confirm": True,
            **({"expectedDiscussionSha256": expected_discussion_sha256} if expected_discussion_sha256 else {}),
        }))

    def resolve_discussion(self, project_id: int, mr_iid: int, discussion_id: str,
                           expected_revision: dict, *, expected_discussion_sha256: str | None = None) -> dict:
        if self.write_call is None or "discussion_writer" not in self._context().allowed_operations or \
                (project_id, mr_iid) != (self._context().project_id, self._context().mr_iid):
            raise UnknownWriteOutcome("discussion resolution capability is unavailable")
        if not _same_revision(self.get_mr_snapshot(project_id, mr_iid), expected_revision):
            raise UnknownWriteOutcome("MR revision changed before discussion resolution")
        return self._decode(self.write_call("resolve_mr_discussion", {
            "projectId": str(project_id), "mrIid": mr_iid,
            "discussionId": discussion_id, "expectedRevision": expected_revision, "confirm": True,
            **({"expectedDiscussionSha256": expected_discussion_sha256} if expected_discussion_sha256 else {}),
        }))
