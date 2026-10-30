"""Reconstruct one unambiguous append-only review chain from notes."""

from dataclasses import dataclass

from .codec import decode_note
from .model import ReviewState, StateError
from .storage import Note
from .validation import canonical_bytes


@dataclass(frozen=True)
class Recovery:
    status: str
    history: tuple[ReviewState, ...]
    diagnostics: tuple[str, ...]
    duplicate_note_ids: tuple[str, ...] = ()

    @property
    def latest(self) -> ReviewState | None:
        return self.history[-1] if self.status == "READY" and self.history else None


def reconstruct(notes: list[Note], mr: tuple[int, int], current_head: str | None = None, current_target_head: str | None = None) -> Recovery:
    by_id: dict[str, ReviewState] = {}
    diagnostics: list[str] = []
    duplicates: list[str] = []
    for note in notes:
        if "UER-STATE/v" not in note.body:
            continue
        if not note.internal:
            diagnostics.append(f"note {note.id}: state note is public")
            continue
        try:
            state = decode_note(note.body)
            if state is None:
                continue
            if state.mr != mr:
                diagnostics.append(f"note {note.id}: foreign MR identity")
                continue
            previous = by_id.get(state.snapshot_id)
            if previous and canonical_bytes(previous.value) != canonical_bytes(state.value):
                diagnostics.append(f"note {note.id}: conflicting snapshot ID")
            elif previous:
                duplicates.append(note.id)
            else:
                by_id[state.snapshot_id] = state
        except StateError as exc:
            diagnostics.append(f"note {note.id}: {exc}")
    if diagnostics:
        return Recovery("INCONCLUSIVE", (), tuple(diagnostics), tuple(duplicates))
    if not by_id:
        return Recovery("EMPTY", (), ())
    roots = [state for state in by_id.values() if state.iteration == 1 and state.parent_id is None]
    if len(roots) != 1:
        return Recovery("INCONCLUSIVE", (), ("history has zero or multiple roots",))
    chain = [roots[0]]
    seen = {roots[0].snapshot_id}
    review_ids = {roots[0].value["review_id"]}
    while True:
        children = [state for state in by_id.values() if state.parent_id == chain[-1].snapshot_id]
        if not children:
            break
        if len(children) != 1:
            return Recovery("INCONCLUSIVE", (), ("branching history",))
        child = children[0]
        if child.snapshot_id in seen or child.iteration != chain[-1].iteration + 1:
            return Recovery("INCONCLUSIVE", (), ("broken iteration or cycle",))
        if child.value["review_id"] in review_ids:
            return Recovery("INCONCLUSIVE", (), ("review ID reused across iterations",))
        for field in ("resolution_records", "resolution_decisions", "publication_attempts", "publication_records"):
            old_records = chain[-1].value.get(field, [])
            if child.value.get(field, [])[:len(old_records)] != old_records:
                return Recovery("INCONCLUSIVE", (), (field + " history is not append-only",))
        chain.append(child)
        seen.add(child.snapshot_id)
        review_ids.add(child.value["review_id"])
    if len(seen) != len(by_id):
        return Recovery("INCONCLUSIVE", (), ("missing parent or disconnected history",))
    if current_head is not None and chain[-1].value["git_snapshot"]["head_sha"] != current_head:
        return Recovery("INCONCLUSIVE", tuple(chain), ("reviewed HEAD differs from current HEAD",), tuple(duplicates))
    if current_target_head is not None and chain[-1].value["git_snapshot"]["target_branch_head_sha"] != current_target_head:
        return Recovery("INCONCLUSIVE", tuple(chain), ("target branch HEAD changed since review",), tuple(duplicates))
    return Recovery("READY", tuple(chain), (), tuple(duplicates))
