"""Validated review state repository over a note-shaped backend."""

from contextlib import nullcontext

from .codec import encode_note
from .model import ReviewState, StateError
from .recovery import Recovery, reconstruct
from .storage import NoteBackend, StorageReadError
from .validation import canonical_bytes, validate_state


class UnknownWriteOutcome(RuntimeError):
    """A write may have committed. Caller must reconcile before retrying."""


class ReviewStateRepository:
    def __init__(self, backend: NoteBackend) -> None:
        self.backend = backend

    def validate_snapshot(self, value: dict) -> ReviewState:
        return validate_state(value)

    def list_history(self, project_id: int, mr_iid: int, current_head: str | None = None, current_target_head: str | None = None) -> Recovery:
        try:
            notes = self.backend.list_notes(project_id, mr_iid)
        except (StorageReadError, OSError, ValueError) as exc:
            return Recovery("INCONCLUSIVE", (), (f"note history read failed: {exc}",))
        return reconstruct(notes, (project_id, mr_iid), current_head, current_target_head)

    def load_latest(self, project_id: int, mr_iid: int, current_head: str | None = None, current_target_head: str | None = None) -> Recovery:
        return self.list_history(project_id, mr_iid, current_head, current_target_head)

    def load_by_id(self, project_id: int, mr_iid: int, snapshot_id: str) -> ReviewState | None:
        result = self.list_history(project_id, mr_iid)
        if result.status == "INCONCLUSIVE":
            raise StateError("cannot load by ID from inconclusive history: " + "; ".join(result.diagnostics))
        return next((state for state in result.history if state.snapshot_id == snapshot_id), None)

    def save_snapshot(self, value: dict) -> ReviewState:
        transaction = getattr(self.backend, "transaction", nullcontext)
        with transaction():
            return self._save_snapshot(value)

    def _save_snapshot(self, value: dict) -> ReviewState:
        state = self.validate_snapshot(value)
        history = self.list_history(*state.mr)
        if history.status == "INCONCLUSIVE":
            raise StateError("cannot append to inconclusive history: " + "; ".join(history.diagnostics))
        previous = next((item for item in history.history if item.snapshot_id == state.snapshot_id), None)
        if previous:
            if canonical_bytes(previous.value) == canonical_bytes(state.value):
                return previous
            raise StateError("snapshot ID already has different content")
        latest = history.latest
        if latest is None:
            if state.iteration != 1 or state.parent_id is not None:
                raise StateError("first snapshot must be iteration 1 without parent")
        elif state.parent_id != latest.snapshot_id or state.iteration != latest.iteration + 1:
            raise StateError("snapshot must extend latest review")
        if latest is not None:
            for field in ("resolution_records", "resolution_decisions", "publication_attempts", "publication_records"):
                old_records = latest.value.get(field, [])
                if state.value.get(field, [])[:len(old_records)] != old_records:
                    raise StateError(field + " history must be append-only")
        if any(item.value["review_id"] == state.value["review_id"] for item in history.history):
            raise StateError("review ID already used")
        try:
            self.backend.create_note(*state.mr, encode_note(state))
        except UnknownWriteOutcome:
            reconciled = self.list_history(*state.mr)
            if reconciled.status == "READY":
                found = next((item for item in reconciled.history if item.snapshot_id == state.snapshot_id), None)
                if found and canonical_bytes(found.value) == canonical_bytes(state.value):
                    return found
            raise
        verified = self.list_history(*state.mr)
        if (verified.status != "READY" or verified.latest is None or
                verified.latest.snapshot_id != state.snapshot_id or
                canonical_bytes(verified.latest.value) != canonical_bytes(state.value)):
            raise UnknownWriteOutcome("write was not verified by read-after-write")
        return verified.latest
