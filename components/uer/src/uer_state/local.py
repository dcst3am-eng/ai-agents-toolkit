"""User-local durable review history; GitLab is only read for migration and gates."""

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import threading
from urllib.parse import quote, unquote, urlsplit

from .codec import decode_note, encode_note
from .gitlab import ApprovalRequired, GitLabStateWriter, IdentityPolicy
from .model import ReviewState, StateError
from .project_policy import verify_project_policy
from .recovery import reconstruct
from .repository import ReviewStateRepository
from .storage import Note, NoteBackend, StorageReadError
from .validation import canonical_bytes, validate_state


def normalize_origin(origin: str) -> str:
    """Canonical GitLab installation URL, including an optional installation path."""
    if (not isinstance(origin, str) or not origin or
            any(character.isspace() or ord(character) < 32 for character in origin) or
            any(character in origin for character in ("\\", "?", "#"))):
        raise ValueError("invalid GitLab origin")
    try:
        parsed = urlsplit(origin)
        host, port = parsed.hostname, parsed.port
        path = unquote(parsed.path, errors="strict").rstrip("/")
        if (parsed.scheme.lower() not in ("https", "http") or not host or
                parsed.username is not None or parsed.password is not None or
                port is not None and not 1 <= port <= 65535 or
                any(part in (".", "..") for part in path.split("/")) or
                "//" in path or "\\" in path or
                any(character.isspace() or ord(character) < 32 for character in path) or
                "%2f" in parsed.path.lower() or "%5c" in parsed.path.lower()):
            raise ValueError("invalid GitLab origin")
        host = host.encode("idna").decode("ascii").lower()
        if ":" in host:
            host = f"[{host}]"
        scheme = parsed.scheme.lower()
        suffix = f":{port}" if port is not None and port != (443 if scheme == "https" else 80) else ""
        return f"{scheme}://{host}{suffix}{quote(path, safe='/-._~')}"
    except (ValueError, UnicodeError) as exc:
        raise ValueError("invalid GitLab origin") from exc


class SQLiteStateBackend:
    """Append-only canonical JSON storage with a note facade for existing recovery."""

    def __init__(self, *, origin: str, root: Path | None = None,
                 legacy_backend: NoteBackend | None = None) -> None:
        self.origin = normalize_origin(origin)
        if root is None:
            configured = os.environ.get("UER_STATE_DIR")
            xdg = os.environ.get("XDG_STATE_HOME")
            root = Path(configured) if configured else ((Path(xdg) if xdg else Path.home() / ".local/state") / "uer-review")
        self.root = Path(root).expanduser().absolute()
        self.database_path = self.root / "state-v1.sqlite3"
        self.legacy_backend = legacy_backend
        self._lock = threading.RLock()
        self._connection: sqlite3.Connection | None = None
        self._verified_markers: set[tuple[str, int, int]] = set()

    @staticmethod
    def _identity(project_id: int, mr_iid: int) -> None:
        if type(project_id) is not int or type(mr_iid) is not int or project_id < 1 or mr_iid < 1:
            raise StorageReadError("invalid MR identity")

    @staticmethod
    def _private(path: Path, mode: int, *, directory: bool = False) -> None:
        metadata = path.lstat()
        valid_type = stat.S_ISDIR(metadata.st_mode) if directory else stat.S_ISREG(metadata.st_mode)
        if (not valid_type or metadata.st_uid != os.getuid() or
                stat.S_IMODE(metadata.st_mode) != mode or
                not directory and metadata.st_nlink != 1):
            raise StorageReadError(f"local state path must be private and owned: {path}")

    def _open(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        self._private(self.root, 0o700, directory=True)
        try:
            descriptor = os.open(self.database_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        self._private(self.database_path, 0o600)
        for suffix in ("-journal", "-wal", "-shm"):
            path = Path(str(self.database_path) + suffix)
            if path.exists() or path.is_symlink():
                self._private(path, 0o600)
        connection = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        try:
            connection.execute("PRAGMA synchronous=FULL")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("""CREATE TABLE IF NOT EXISTS snapshots (
                origin TEXT NOT NULL, project_id INTEGER NOT NULL, mr_iid INTEGER NOT NULL,
                snapshot_id TEXT NOT NULL, review_id TEXT NOT NULL,
                payload TEXT NOT NULL, checksum TEXT NOT NULL,
                PRIMARY KEY (origin, project_id, mr_iid, snapshot_id),
                UNIQUE (origin, project_id, mr_iid, review_id))""")
            connection.execute("""CREATE TABLE IF NOT EXISTS imports (
                origin TEXT NOT NULL, project_id INTEGER NOT NULL, mr_iid INTEGER NOT NULL,
                PRIMARY KEY (origin, project_id, mr_iid))""")
            connection.commit()
            return connection
        except BaseException:
            connection.close()
            raise

    @contextmanager
    def transaction(self):
        """Serialize the complete repository read/check/append/verify operation."""
        with self._lock:
            if self._connection is not None:
                yield
                return
            connection = None
            try:
                connection = self._open()
                connection.execute("BEGIN IMMEDIATE")
                self._connection = connection
                yield
                connection.commit()
            except (sqlite3.Error, OSError) as exc:
                self._verified_markers.clear()
                if connection is not None:
                    connection.rollback()
                raise StorageReadError(f"local state transaction failed: {exc}") from exc
            except BaseException:
                self._verified_markers.clear()
                if connection is not None:
                    connection.rollback()
                raise
            finally:
                self._connection = None
                if connection is not None:
                    connection.close()

    def _insert(self, state: ReviewState) -> None:
        payload = canonical_bytes(state.value)
        self._connection.execute(
            "INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, ?, ?)",
            (self.origin, *state.mr, state.snapshot_id, state.value["review_id"],
             payload.decode("utf-8"), hashlib.sha256(payload).hexdigest()),
        )

    def _import(self, project_id: int, mr_iid: int) -> None:
        identity = (self.origin, project_id, mr_iid)
        if self._connection.execute("SELECT 1 FROM imports WHERE origin=? AND project_id=? AND mr_iid=?", identity).fetchone():
            if identity not in self._verified_markers:
                # A restored backup retains the import receipt. Verify remote
                # markers once per assembly without reimporting the old chain.
                if self.legacy_backend is not None:
                    self.legacy_backend.list_notes(project_id, mr_iid)
                rows = self._connection.execute(
                    "SELECT payload FROM snapshots WHERE origin=? AND project_id=? AND mr_iid=?", identity).fetchall()
                self._check_markers([validate_state(json.loads(row[0])) for row in rows])
                self._verified_markers.add(identity)
            return
        try:
            notes = self.legacy_backend.list_notes(project_id, mr_iid) if self.legacy_backend is not None else []
            recovered = reconstruct(notes, (project_id, mr_iid))
        except (RuntimeError, OSError, ValueError, TypeError, AttributeError) as exc:
            raise StorageReadError(f"legacy state import unavailable: {exc}") from exc
        if recovered.status == "INCONCLUSIVE":
            raise StorageReadError("legacy state import inconclusive: " + "; ".join(recovered.diagnostics))
        self._check_markers(recovered.history)
        if recovered.duplicate_note_ids:
            raise StorageReadError("legacy state import has duplicate snapshots")
        for state in recovered.history:
            self._insert(state)
        self._connection.execute("INSERT INTO imports VALUES (?, ?, ?)", identity)
        self._verified_markers.add(identity)

    def _check_markers(self, history) -> None:
        known_markers = set()
        for state in history:
            known_markers.update(("PUB", record["fingerprint"]) for field in ("publication_attempts", "publication_records")
                                 for record in state.value.get(field, []))
            known_markers.update(("RES", record["id"]) for record in state.value.get("resolution_records", []))
            known_markers.update(("RES", f"{state.snapshot_id}:{finding['id']}") for finding in state.value["findings"])
        if getattr(self.legacy_backend, "observed_markers", set()) - known_markers:
            raise StorageReadError("existing UER comments lack recoverable state; restore a backup and reconcile before publication")

    def list_notes(self, project_id: int, mr_iid: int) -> list[Note]:
        self._identity(project_id, mr_iid)
        with self.transaction():
            self._import(project_id, mr_iid)
            rows = self._connection.execute(
                "SELECT snapshot_id, review_id, payload, checksum FROM snapshots WHERE origin=? AND project_id=? AND mr_iid=? ORDER BY rowid",
                (self.origin, project_id, mr_iid),
            ).fetchall()
            notes = []
            for snapshot_id, review_id, payload, checksum in rows:
                try:
                    raw = payload.encode("utf-8")
                    if hashlib.sha256(raw).hexdigest() != checksum:
                        raise StateError("local state checksum mismatch")
                    state = validate_state(json.loads(payload))
                    if (canonical_bytes(state.value) != raw or state.mr != (project_id, mr_iid) or
                            state.snapshot_id != snapshot_id or state.value["review_id"] != review_id):
                        raise StateError("local state identity or canonical payload mismatch")
                except (ValueError, TypeError, AttributeError, UnicodeError) as exc:
                    raise StorageReadError(f"corrupt local snapshot {snapshot_id}: {exc}") from exc
                notes.append(Note(snapshot_id, encode_note(state)))
            return notes

    def create_note(self, project_id: int, mr_iid: int, body: str) -> Note:
        self._identity(project_id, mr_iid)
        state = decode_note(body)
        if state is None or state.mr != (project_id, mr_iid):
            raise StateError("invalid local state identity")
        with self.transaction():
            self._import(project_id, mr_iid)
            self._insert(state)
            return Note(state.snapshot_id, encode_note(state))


@dataclass(frozen=True)
class LocalPersistResult:
    state: ReviewState
    storage_path: str
    current: bool | None


class LocalStateWriter:
    """Retain verified GitLab identity/revision gates without a remote writer."""

    _snapshot = GitLabStateWriter._snapshot
    _matches_review = staticmethod(GitLabStateWriter._matches_review)

    def __init__(self, backend: SQLiteStateBackend, gateway, policy: IdentityPolicy) -> None:
        self.backend = backend
        self.gateway = gateway
        self.policy = policy
        self.repository = ReviewStateRepository(backend)

    def persist(self, value: dict, *, action: str = "persist_review_state") -> LocalPersistResult:
        if action != "persist_review_state":
            raise ApprovalRequired("explicit persist_review_state action required")
        state = validate_state(value)
        if "project_policy" in state.value:
            verify_project_policy(state.value["project_policy"])
        self.policy.authorize("state_writer", state.mr[0], self.gateway)
        current = self._snapshot(state)
        with self.backend.transaction():
            history = self.repository.list_history(*state.mr)
            if history.status == "INCONCLUSIVE":
                raise StateError("cannot write to inconclusive history: " + "; ".join(history.diagnostics))
            existing = next((item for item in history.history if item.snapshot_id == state.snapshot_id), None)
            if existing is not None:
                if canonical_bytes(existing.value) != canonical_bytes(state.value):
                    raise StateError("snapshot ID already has different content")
                if "project_policy" in state.value:
                    verify_project_policy(state.value["project_policy"])
                return LocalPersistResult(existing, str(self.backend.database_path), self._matches_review(current, state))
            if not self._matches_review(current, state):
                raise StateError("reviewed MR revision differs from current GitLab revision")
            if not self._matches_review(self._snapshot(state), state):
                raise StateError("MR changed before local state save")
            if "project_policy" in state.value:
                verify_project_policy(state.value["project_policy"])
            saved = self.repository.save_snapshot(state.value)
        try:
            after = self._snapshot(state)
        except StateError:
            return LocalPersistResult(saved, str(self.backend.database_path), None)
        return LocalPersistResult(saved, str(self.backend.database_path), self._matches_review(after, state))
