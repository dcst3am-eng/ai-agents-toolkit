"""Internal-note-shaped fixture backends. No GitLab write capability."""

import json
import os
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Note:
    id: str
    body: str
    internal: bool = True


class StorageReadError(RuntimeError):
    """The backend cannot prove that its note list is complete."""


class NoteBackend(Protocol):
    def list_notes(self, project_id: int, mr_iid: int) -> list[Note]: ...
    def create_note(self, project_id: int, mr_iid: int, body: str) -> Note: ...


class MemoryNoteBackend:
    def __init__(self) -> None:
        self.notes: dict[tuple[int, int], list[Note]] = {}

    def list_notes(self, project_id: int, mr_iid: int) -> list[Note]:
        return list(self.notes.get((project_id, mr_iid), []))

    def create_note(self, project_id: int, mr_iid: int, body: str) -> Note:
        note = Note(uuid.uuid4().hex, body)
        self.notes.setdefault((project_id, mr_iid), []).append(note)
        return note


class FileNoteBackend:
    """Process-independent fixture; one atomic file per note, not a database."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    def _folder(self, project_id: int, mr_iid: int) -> Path:
        if type(project_id) is not int or type(mr_iid) is not int or project_id < 1 or mr_iid < 1:
            raise ValueError("invalid MR identity")
        return self.root / str(project_id) / str(mr_iid)

    def list_notes(self, project_id: int, mr_iid: int) -> list[Note]:
        folder = self._folder(project_id, mr_iid)
        notes = []
        for path in sorted(folder.glob("*.json")):
            try:
                notes.append(Note(**json.loads(path.read_text(encoding="utf-8"))))
            except (ValueError, TypeError, UnicodeError):
                notes.append(Note(path.name, "UER-STATE/v1 malformed fixture note"))
        return notes

    def create_note(self, project_id: int, mr_iid: int, body: str) -> Note:
        folder = self._folder(project_id, mr_iid)
        folder.mkdir(parents=True, exist_ok=True)
        note = Note(uuid.uuid4().hex, body)
        temporary = folder / f".{note.id}.tmp"
        final = folder / f"{note.id}.json"
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(asdict(note), stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, final)
        finally:
            temporary.unlink(missing_ok=True)
        return note
