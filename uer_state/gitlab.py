"""GitLab Notes adapter and controlled state persistence over an injected MCP gateway.

The gateway is the existing GitLab MCP capability, not another HTTP client.
Only explicit writer calls can reach create_mr_note.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from .codec import decode_note
from .model import ReviewState, StateError
from .repository import ReviewStateRepository, UnknownWriteOutcome
from .storage import Note, StorageReadError
from .validation import canonical_bytes, validate_state


class ApprovalRequired(PermissionError):
    """No trusted authority grants the requested operation."""


class GitLabReadGateway(Protocol):
    def list_mr_notes_page(self, project_id: int, mr_iid: int, page: int, per_page: int) -> dict: ...
    def get_mr_note(self, project_id: int, mr_iid: int, note_id: int) -> dict: ...


class GitLabWriteGateway(GitLabReadGateway, Protocol):
    def create_mr_note(self, project_id: int, mr_iid: int, body: str, *, internal: bool) -> dict: ...
    def get_mr_snapshot(self, project_id: int, mr_iid: int) -> dict: ...
    def get_current_user(self) -> dict: ...
    def get_project_membership(self, project_id: int, user_id: int) -> dict: ...


def _positive_int(value: Any) -> bool:
    return type(value) is int and value > 0


class GitLabStateBackend:
    """Read every notes page and verify each candidate by its GitLab note ID."""

    def __init__(self, gateway: GitLabReadGateway, trusted_author_ids: set[int], *,
                 per_page: int = 20, max_pages: int = 10000) -> None:
        if not trusted_author_ids or any(not _positive_int(user_id) for user_id in trusted_author_ids):
            raise ValueError("trusted GitLab author IDs are required")
        if not 1 <= per_page <= 100 or max_pages < 1:
            raise ValueError("invalid paging bounds")
        self.gateway = gateway
        self.trusted_author_ids = frozenset(trusted_author_ids)
        self.per_page = per_page
        self.max_pages = max_pages
        self.note_ids: dict[str, int] = {}
        self.expected_snapshot: dict | None = None

    def _state_note(self, raw: dict, project_id: int, mr_iid: int) -> Note:
        if not isinstance(raw, dict) or not _positive_int(raw.get("id")):
            raise StorageReadError("state note has no stable GitLab ID")
        if raw.get("project_id") != project_id or raw.get("noteable_iid") != mr_iid or raw.get("noteable_type") != "MergeRequest":
            raise StorageReadError(f"note {raw['id']}: foreign MR identity")
        author = raw.get("author")
        if not isinstance(author, dict) or author.get("id") not in self.trusted_author_ids:
            raise StorageReadError(f"note {raw['id']}: untrusted GitLab author")
        if author.get("state") != "active" or author.get("locked") is not False:
            raise StorageReadError(f"note {raw['id']}: author status unconfirmed")
        if raw.get("created_at") != raw.get("updated_at") or not raw.get("created_at"):
            raise StorageReadError(f"note {raw['id']}: edited or missing timestamps")
        if (raw.get("internal") is not True or raw.get("system") is not False or
                raw.get("imported") is not False):
            raise StorageReadError(f"note {raw['id']}: state note is not internal user note")
        body = raw.get("body")
        if not isinstance(body, str):
            raise StorageReadError(f"note {raw['id']}: missing body")
        try:
            state = decode_note(body)
        except StateError as exc:
            raise StorageReadError(f"note {raw['id']}: {exc}") from exc
        if state is None or state.mr != (project_id, mr_iid):
            raise StorageReadError(f"note {raw['id']}: invalid state identity")
        self.note_ids.setdefault(state.snapshot_id, raw["id"])
        return Note(str(raw["id"]), body, True)

    def list_notes(self, project_id: int, mr_iid: int) -> list[Note]:
        if not _positive_int(project_id) or not _positive_int(mr_iid):
            raise StorageReadError("invalid MR identity")
        self.note_ids = {}
        notes: list[Note] = []
        seen: set[int] = set()
        manifest: list[dict] = []
        page = 1
        try:
            while page <= self.max_pages:
                response = self.gateway.list_mr_notes_page(project_id, mr_iid, page, self.per_page)
                if (not isinstance(response, dict) or response.get("project_id") != project_id or
                        response.get("mr_iid") != mr_iid or response.get("page") != page or
                        not isinstance(response.get("notes"), list)):
                    raise StorageReadError("invalid notes page envelope")
                for raw in response["notes"]:
                    if not isinstance(raw, dict) or not _positive_int(raw.get("id")) or not isinstance(raw.get("body"), str):
                        raise StorageReadError("invalid note in page")
                    if raw["id"] in seen:
                        raise StorageReadError("duplicate GitLab note ID across pages")
                    seen.add(raw["id"])
                    manifest.append(raw)
                    if "UER-STATE/v" not in raw["body"]:
                        continue
                    exact = self.gateway.get_mr_note(project_id, mr_iid, raw["id"])
                    if exact != raw:
                        raise StorageReadError(f"note {raw['id']}: changed between list and get")
                    notes.append(self._state_note(exact, project_id, mr_iid))
                next_page = response.get("next_page")
                complete = response.get("complete")
                if next_page is None and complete is True:
                    self._verify_manifest(project_id, mr_iid, manifest)
                    return notes
                if not _positive_int(next_page) or next_page != page + 1 or complete is not False:
                    raise StorageReadError("notes pagination is incomplete or inconsistent")
                page = next_page
            raise StorageReadError("notes page limit reached")
        except StorageReadError:
            raise
        except (KeyError, ValueError, TypeError, RuntimeError, OSError) as exc:
            raise StorageReadError(f"GitLab note read failed: {exc}") from exc

    def _verify_manifest(self, project_id: int, mr_iid: int, original: list[dict]) -> None:
        """Detect offset shifts, deletion, and edits during a paginated read."""
        second: list[dict] = []
        page = 1
        while page <= self.max_pages:
            try:
                response = self.gateway.list_mr_notes_page(project_id, mr_iid, page, self.per_page)
            except (KeyError, ValueError, TypeError, RuntimeError, OSError) as exc:
                raise StorageReadError(f"notes verification page failed: {exc}") from exc
            if (not isinstance(response, dict) or response.get("project_id") != project_id or
                    response.get("mr_iid") != mr_iid or response.get("page") != page or
                    not isinstance(response.get("notes"), list)):
                raise StorageReadError("invalid notes verification page")
            second.extend(response["notes"])
            next_page = response.get("next_page")
            if next_page is None and response.get("complete") is True:
                if second != original:
                    raise StorageReadError("notes changed during pagination")
                return
            if not _positive_int(next_page) or next_page != page + 1 or response.get("complete") is not False:
                raise StorageReadError("notes verification pagination is incomplete")
            page = next_page
        raise StorageReadError("notes verification page limit reached")

    def create_note(self, project_id: int, mr_iid: int, body: str) -> Note:
        if self.expected_snapshot is None:
            raise ApprovalRequired("state write requires controlled writer")
        gateway: GitLabWriteGateway = self.gateway  # type: ignore[assignment]
        try:
            current = gateway.get_mr_snapshot(project_id, mr_iid)
            if any(current.get(key) != self.expected_snapshot.get(key) for key in
                   ("project_id", "mr_iid", "head_sha", "target_branch_head_sha",
                    "base_sha", "start_sha", "diff_version_id")):
                raise StateError("MR changed before state POST")
        except StateError:
            raise
        except (AttributeError, KeyError, ValueError, TypeError, RuntimeError, OSError) as exc:
            raise StateError(f"MR SHA unavailable before POST: {exc}") from exc
        try:
            response = gateway.create_mr_note(project_id, mr_iid, body, internal=True)
            if not isinstance(response, dict) or not _positive_int(response.get("id")):
                raise UnknownWriteOutcome("GitLab POST did not return a note ID")
            exact = gateway.get_mr_note(project_id, mr_iid, response["id"])
            if any(exact.get(key) != response.get(key) for key in
                   ("id", "body", "internal", "project_id", "noteable_iid", "updated_at")):
                raise UnknownWriteOutcome("created note differs from read-after-write result")
            intended = decode_note(body)
            actual = decode_note(exact.get("body", ""))
            if intended is None or actual is None or canonical_bytes(intended.value) != canonical_bytes(actual.value):
                raise UnknownWriteOutcome("created note payload differs from intended snapshot")
            note = self._state_note(exact, project_id, mr_iid)
            return note
        except UnknownWriteOutcome:
            raise
        except (StorageReadError, StateError) as exc:
            raise UnknownWriteOutcome(f"created note could not be verified: {exc}") from exc
        except (AttributeError, KeyError, ValueError, TypeError, RuntimeError, OSError) as exc:
            raise UnknownWriteOutcome(f"GitLab POST outcome cannot be verified: {exc}") from exc


@dataclass(frozen=True)
class IdentityPolicy:
    state_writer_ids: frozenset[int] | set[int]
    project_ids: frozenset[int] | set[int]
    review_publisher_ids: frozenset[int] | set[int] = frozenset()
    risk_approver_ids: frozenset[int] | set[int] = frozenset()
    risk_policy_defined: bool = False
    mr_approver_ids: frozenset[int] | set[int] = frozenset()
    discussion_writer_ids: frozenset[int] | set[int] = frozenset()

    def authorize(self, operation: str, project_id: int, gateway: GitLabWriteGateway) -> int:
        allowed = {"state_writer": self.state_writer_ids,
                   "review_publisher": self.review_publisher_ids,
                   "risk_approver": self.risk_approver_ids,
                   "mr_approver": self.mr_approver_ids,
                   "discussion_writer": self.discussion_writer_ids}
        if operation not in allowed or project_id not in self.project_ids:
            raise ApprovalRequired("operation or project is not authorized")
        if operation == "risk_approver" and not self.risk_policy_defined:
            raise ApprovalRequired("risk acceptance policy is undefined")
        trusted = getattr(gateway, "trusted_context", None)
        if trusted is not None and operation not in trusted.allowed_operations:
            raise ApprovalRequired("operation is not granted by trusted context")
        try:
            user = gateway.get_current_user()
            user_id = user.get("id")
            if (not _positive_int(user_id) or user_id not in allowed[operation] or
                    user.get("state") != "active" or user.get("locked") is not False):
                raise ApprovalRequired("GitLab identity is not authorized")
            membership = gateway.get_project_membership(project_id, user_id)
            if (membership.get("user_id") != user_id or membership.get("project_id") != project_id or
                    membership.get("state") != "active" or
                    not _positive_int(membership.get("access_level")) or membership["access_level"] < 20):
                raise ApprovalRequired("effective project membership is insufficient")
            return user_id
        except ApprovalRequired:
            raise
        except (AttributeError, KeyError, TypeError, RuntimeError, OSError) as exc:
            raise ApprovalRequired(f"GitLab identity could not be verified: {exc}") from exc


@dataclass(frozen=True)
class PersistResult:
    state: ReviewState
    note_id: int
    current: bool | None


class GitLabStateWriter:
    def __init__(self, backend: GitLabStateBackend, gateway: GitLabWriteGateway, policy: IdentityPolicy) -> None:
        self.backend = backend
        self.gateway = gateway
        self.policy = policy
        self.repository = ReviewStateRepository(backend)

    def _snapshot(self, state: ReviewState) -> dict:
        try:
            current = self.gateway.get_mr_snapshot(*state.mr)
        except (RuntimeError, OSError, ValueError) as exc:
            raise StateError(f"current MR SHA unavailable: {exc}") from exc
        if (not isinstance(current, dict) or current.get("project_id") != state.mr[0] or
                current.get("mr_iid") != state.mr[1] or
                not all(isinstance(current.get(key), str) and len(current[key]) == 40 and
                        all(character in "0123456789abcdef" for character in current[key])
                        for key in ("head_sha", "target_branch_head_sha", "base_sha", "start_sha")) or
                not _positive_int(current.get("diff_version_id"))):
            raise StateError("current MR identity or SHA invalid")
        return current

    @staticmethod
    def _matches_review(current: dict, state: ReviewState) -> bool:
        reviewed = state.value["git_snapshot"]
        return (current["head_sha"] == reviewed["head_sha"] and
                current["target_branch_head_sha"] == reviewed["target_branch_head_sha"] and
                current["base_sha"] == reviewed["base_sha"] and
                current["start_sha"] == reviewed["target_sha"] and
                current["diff_version_id"] == reviewed["diff_version_id"])

    def persist(self, value: dict, *, action: str) -> PersistResult:
        if action != "persist_review_state":
            raise ApprovalRequired("explicit persist_review_state action required")
        state = validate_state(value)
        user_id = self.policy.authorize("state_writer", state.mr[0], self.gateway)
        if user_id not in self.backend.trusted_author_ids:
            raise ApprovalRequired("writer identity is not a trusted state author")
        current = self._snapshot(state)
        history = self.repository.list_history(*state.mr)
        if history.status == "INCONCLUSIVE":
            raise StateError("cannot write to inconclusive history: " + "; ".join(history.diagnostics))
        existing = next((s for s in history.history if s.snapshot_id == state.snapshot_id), None)
        if existing:
            if canonical_bytes(existing.value) != canonical_bytes(state.value):
                raise StateError("snapshot ID already has different content")
            return PersistResult(existing, self.backend.note_ids[state.snapshot_id],
                                 self._matches_review(current, state))
        if not self._matches_review(current, state):
            raise StateError("reviewed MR revision differs from current GitLab revision")
        self.backend.expected_snapshot = current
        try:
            saved = self.repository.save_snapshot(state.value)
        finally:
            self.backend.expected_snapshot = None
        note_id = self.backend.note_ids.get(state.snapshot_id)
        if note_id is None:
            raise UnknownWriteOutcome("saved snapshot has no verified GitLab note ID")
        try:
            after = self._snapshot(state)
        except StateError:
            return PersistResult(saved, note_id, None)
        return PersistResult(saved, note_id, self._matches_review(after, state))
