"""Parent-only operational receipts, separate from immutable technical Review State."""
import fcntl
import hashlib
import os
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from uer_state.gitlab import ApprovalRequired
from uer_state.repository import UnknownWriteOutcome
from uer_state.validation import canonical_bytes
from .policy import PolicyDenied


class PrivateAudit:
    """Append and fsync before writes; serialize this operator journal across processes."""
    def __init__(self, path: Path) -> None:
        self.path = path
        self._fd = None

    @contextmanager
    def locked(self):
        parent = self.path.parent.lstat()
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or parent.st_mode & 0o077:
            raise PermissionError("audit directory must be private and operator-owned")
        fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise PermissionError("audit must be a private operator-owned regular file")
            fcntl.flock(fd, fcntl.LOCK_EX)
            self._fd = fd
            yield self
        finally:
            self._fd = None
            os.close(fd)

    def append(self, record: dict) -> None:
        if self._fd is None:
            raise RuntimeError("audit lock is required")
        data = canonical_bytes(record) + b"\n"
        while data:
            count = os.write(self._fd, data)
            if count <= 0:
                raise OSError("audit append failed")
            data = data[count:]
        os.fsync(self._fd)


class OperationRunner:
    """Run existing technical gates with no alternate authorization or state model."""
    def __init__(self, executor, audit: PrivateAudit) -> None:
        self.executor, self.audit = executor, audit

    def run(self, action: str, project_id: int, mr_iid: int, *, finding_id: str | None = None,
            body: str | None = None, expected_state_id: str | None = None) -> dict:
        if action not in {"approve_mr", "reply_to_discussion", "resolve_discussion"}:
            raise ValueError("unsupported controlled operation")
        with self.audit.locked():
            e = self.executor
            recovery = e.repository.list_history(project_id, mr_iid)
            state = recovery.latest.value if recovery.latest else {}
            e.expected_state_id = expected_state_id or state.get("snapshot_id")
            policy = (e.envelope or {}).get("policy", {})
            identity = e.gateway.get_current_user()
            event = {"project_id": project_id, "mr_iid": mr_iid, "operation": action,
                     "actor_id": identity.get("id"), "policy_id": policy.get("policy_id"),
                     "policy_identity": hashlib.sha256(canonical_bytes(policy)).hexdigest(),
                     "review_snapshot_id": state.get("snapshot_id"),
                     "head_sha": state.get("git_snapshot", {}).get("head_sha"),
                     "finding_id": finding_id,
                     "discussion_id": next((item.get("discussion_id") for item in state.get("findings", [])
                                             if item["id"] == finding_id), None),
                     "dry_run": e.dry_run}
            event["idempotency_identity"] = hashlib.sha256(canonical_bytes(event)).hexdigest()
            def receipt(phase, **fields):
                self.audit.append({**event, "phase": phase, "executed_at": datetime.now(timezone.utc).isoformat(), **fields})
            receipt("evaluation", policy_evaluation="PENDING")
            e.before_operation_write = lambda: receipt("prewrite", policy_evaluation="ALLOW")
            try:
                if expected_state_id is not None and state.get("snapshot_id") != expected_state_id:
                    raise PolicyDenied("Review State differs from selected snapshot")
                if action == "approve_mr":
                    result = e.approve_mr(project_id, mr_iid)
                else:
                    if not finding_id or body is None:
                        raise ValueError("discussion operation requires finding and reply body")
                    operation = e.resolve_discussion if action == "resolve_discussion" else e.reply_to_discussion
                    result = operation(finding_id, project_id, mr_iid, follow_up_body=body)
                result = dict(result)
                result["status"] = {"RESOLVED": "EXECUTED_VERIFIED", "REPLIED": "EXECUTED_VERIFIED",
                                    "ALREADY_REPLIED": "ALREADY_APPLIED", "ALREADY_RESOLVED": "ALREADY_APPLIED"}.get(result["status"], result["status"])
                decision = "ALLOW"
            except PolicyDenied as exc:
                reason = str(exc)
                status = "DENIED_BY_POLICY"
                if any(word in reason.lower() for word in ("stale", "revision changed", "state changed")):
                    status = "STALE_REVIEW"
                elif any(word in reason.lower() for word in ("coverage", "pipeline", "quality gates")):
                    status = "QUALITY_GATES_INCOMPLETE"
                result = {"status": status, "reason": reason}
                decision = "DENY"
            except UnknownWriteOutcome:
                result = {"status": "VERIFICATION_INCONCLUSIVE", "reason": "Reconcile actual GitLab state before retry"}
                decision = "ALLOW"
            except ApprovalRequired:
                result = {"status": "BLOCKED_BY_GITLAB", "reason": "Actual actor or capability is not authorized"}
                decision = "DENY"
            except (RuntimeError, OSError, ValueError):
                # Do not put arbitrary MCP responses, credentials or untrusted note text in the audit.
                result = {"status": "EXECUTION_FAILED", "reason": "Operation prerequisites or API unavailable"}
                decision = "INCONCLUSIVE"
            finally:
                e.before_operation_write = None
                e.expected_state_id = None
            safe = {key: value for key, value in result.items() if key in {
                "status", "reason", "note_id", "discussion_id", "approved_by_user_id", "head_sha"}}
            receipt("result", policy_evaluation=decision, gitlab_response=safe,
                    read_after_write=("VERIFIED" if result["status"] in {"EXECUTED_VERIFIED", "ALREADY_APPLIED"} else "NOT_VERIFIED"))
            return safe
