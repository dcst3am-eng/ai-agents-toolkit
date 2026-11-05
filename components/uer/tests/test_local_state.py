import hashlib
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_gitlab_state import FakeGateway
from test_review_state import sample
from uer_state import MemoryNoteBackend, ReviewStateRepository, StateError
from uer_state.codec import encode_note
from uer_state.gitlab import ApprovalRequired, IdentityPolicy
from uer_state.local import LocalStateWriter, SQLiteStateBackend
from uer_state.storage import Note, StorageReadError
from uer_state.validation import canonical_bytes


class LocalStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "state"
        self.backend = SQLiteStateBackend(origin="https://gitlab.example.test", root=self.root)
        self.repo = ReviewStateRepository(self.backend)

    def test_lazy_storage_private_canonical_payload_and_process_restart(self):
        self.assertFalse(self.root.exists())
        self.repo.save_snapshot(sample())
        self.assertEqual(self.root.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.backend.database_path.stat().st_mode & 0o777, 0o600)
        with sqlite3.connect(self.backend.database_path) as connection:
            payload, digest = connection.execute("SELECT payload, checksum FROM snapshots").fetchone()
        self.assertEqual(payload.encode(), canonical_bytes(sample()))
        self.assertEqual(digest, hashlib.sha256(payload.encode()).hexdigest())
        code = ("from pathlib import Path; from uer_state import ReviewStateRepository; "
                "from uer_state.local import SQLiteStateBackend; "
                "import sys; r=ReviewStateRepository(SQLiteStateBackend("
                "origin='https://gitlab.example.test', root=Path(sys.argv[1]))).load_latest(388,6236); "
                "assert r.status == 'READY'; print(r.latest.snapshot_id)")
        result = subprocess.run([sys.executable, "-c", code, str(self.root)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "snapshot-1")

    def test_origin_normalization_namespace_and_rejection(self):
        self.repo.save_snapshot(sample())
        equivalent = SQLiteStateBackend(origin="HTTPS://GITLAB.EXAMPLE.TEST:443/", root=self.root)
        self.assertEqual(ReviewStateRepository(equivalent).load_latest(388, 6236).status, "READY")
        for origin in ("https://other.example.test", "https://gitlab.example.test:8443", "https://gitlab.example.test/gitlab"):
            repo = ReviewStateRepository(SQLiteStateBackend(origin=origin, root=self.root))
            self.assertEqual(repo.load_latest(388, 6236).status, "EMPTY")
            repo.save_snapshot(sample())
        for origin in ("gitlab.example.test", "file:///etc", "https://u:p@host", "https://host/#x", "https://host/?x=1", "https://host/../x", "https://host/%2e%2e/x", "https://host:0"):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                SQLiteStateBackend(origin=origin, root=self.root)

    def test_default_directory_precedence(self):
        with patch.dict(os.environ, {"UER_STATE_DIR": str(self.root), "XDG_STATE_HOME": str(self.root / "xdg")}, clear=False):
            self.assertEqual(SQLiteStateBackend(origin="https://host").database_path, self.root / "state-v1.sqlite3")
        with patch.dict(os.environ, {"XDG_STATE_HOME": str(self.root)}, clear=True):
            self.assertEqual(SQLiteStateBackend(origin="https://host").database_path, self.root / "uer-review/state-v1.sqlite3")
        with patch.dict(os.environ, {"HOME": str(self.root)}, clear=True):
            self.assertEqual(SQLiteStateBackend(origin="https://host").database_path, self.root / ".local/state/uer-review/state-v1.sqlite3")

    def test_legacy_full_history_imported_once_and_empty_marked(self):
        legacy = MemoryNoteBackend()
        legacy.create_note(388, 6236, encode_note(self.repo.validate_snapshot(sample())))
        legacy.create_note(388, 6236, encode_note(self.repo.validate_snapshot(sample(2, "snapshot-1"))))
        backend = SQLiteStateBackend(origin="https://gitlab.example.test", root=self.root, legacy_backend=legacy)
        self.assertEqual(len(ReviewStateRepository(backend).list_history(388, 6236).history), 2)
        legacy.notes[(388, 6236)] = [Note("bad", "UER-STATE/v1 broken")]
        restarted = SQLiteStateBackend(origin="https://gitlab.example.test", root=self.root, legacy_backend=legacy)
        self.assertEqual(len(ReviewStateRepository(restarted).list_history(388, 6236).history), 2)
        empty = SQLiteStateBackend(origin="https://empty.test", root=self.root, legacy_backend=legacy)
        self.assertEqual(ReviewStateRepository(empty).list_history(388, 1).status, "EMPTY")
        legacy.notes[(388, 1)] = [Note("bad", "UER-STATE/v1 broken")]
        self.assertEqual(ReviewStateRepository(empty).list_history(388, 1).status, "EMPTY")

    def test_broken_or_unavailable_import_is_atomic_and_retryable(self):
        legacy = MemoryNoteBackend()
        legacy.create_note(388, 6236, encode_note(self.repo.validate_snapshot(sample())))
        legacy.create_note(388, 6236, "UER-STATE/v1 broken")
        backend = SQLiteStateBackend(origin="https://host", root=self.root, legacy_backend=legacy)
        repo = ReviewStateRepository(backend)
        self.assertEqual(repo.list_history(388, 6236).status, "INCONCLUSIVE")
        with sqlite3.connect(backend.database_path) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM snapshots").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM imports").fetchone()[0], 0)
        legacy.notes[(388, 6236)].pop()
        self.assertEqual(repo.list_history(388, 6236).status, "READY")
        with patch.object(legacy, "list_notes", side_effect=RuntimeError("offline")):
            self.assertEqual(repo.list_history(388, 999).status, "INCONCLUSIVE")

    def test_duplicate_legacy_snapshots_fail_closed_without_import_marker(self):
        legacy = MemoryNoteBackend()
        body = encode_note(self.repo.validate_snapshot(sample()))
        legacy.create_note(388, 6236, body)
        legacy.create_note(388, 6236, body)
        backend = SQLiteStateBackend(origin="https://duplicate.test", root=self.root, legacy_backend=legacy)
        self.assertEqual(ReviewStateRepository(backend).list_history(388, 6236).status, "INCONCLUSIVE")
        with sqlite3.connect(backend.database_path) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM snapshots").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM imports").fetchone()[0], 0)

    def test_unreadable_busy_and_corrupt_database_never_appear_empty(self):
        with patch.object(self.backend, "_open", side_effect=PermissionError("unreadable")):
            self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
        self.assertEqual(self.repo.list_history(388, 6236).status, "EMPTY")
        connect = sqlite3.connect
        def impatient_connect(*args, **kwargs):
            kwargs["timeout"] = 0.001
            return connect(*args, **kwargs)
        with connect(self.backend.database_path, isolation_level=None) as connection:
            connection.execute("BEGIN IMMEDIATE")
            with patch("uer_state.local.sqlite3.connect", side_effect=impatient_connect):
                self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
            connection.rollback()
        self.backend.database_path.write_bytes(b"invalid SQLite database")
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")

    def test_idempotency_conflicting_id_parent_and_checksum_corruption(self):
        self.repo.save_snapshot(sample())
        self.assertEqual(self.repo.save_snapshot(sample()).snapshot_id, "snapshot-1")
        changed = sample(); changed["verdict"]["reasons"] = ["changed"]
        with self.assertRaises(StateError):
            self.repo.save_snapshot(changed)
        with self.assertRaises(StateError):
            self.repo.save_snapshot(sample(2, "missing"))
        with sqlite3.connect(self.backend.database_path) as connection:
            connection.execute("UPDATE snapshots SET checksum = ?", ("0" * 64,))
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
        with self.assertRaises(StateError):
            self.repo.save_snapshot(sample(2, "snapshot-1"))

    def test_same_parent_concurrent_append_serialized(self):
        self.repo.save_snapshot(sample())
        barrier = threading.Barrier(2)
        def append(index):
            backend = SQLiteStateBackend(origin="https://gitlab.example.test", root=self.root)
            value = sample(2, "snapshot-1", f"child-{index}")
            value["review_id"] = f"child-review-{index}"
            barrier.wait(timeout=10)
            try:
                ReviewStateRepository(backend).save_snapshot(value)
                return "saved"
            except StateError:
                return "conflict"
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(append, (1, 2)), ("saved", "conflict"))
        self.assertEqual(len(self.repo.list_history(388, 6236).history), 2)

    def test_database_write_failure_rolls_back_snapshot(self):
        self.repo.save_snapshot(sample())
        with sqlite3.connect(self.backend.database_path) as connection:
            connection.execute("CREATE TRIGGER deny_insert BEFORE INSERT ON snapshots BEGIN SELECT RAISE(ABORT, 'disk unavailable'); END")
        with self.assertRaises((StateError, OSError, StorageReadError)):
            self.repo.save_snapshot(sample(2, "snapshot-1"))
        self.assertEqual(len(self.repo.list_history(388, 6236).history), 1)

    def test_import_insert_failure_never_leaves_partial_history_or_marker(self):
        self.assertEqual(self.repo.list_history(388, 1).status, "EMPTY")
        with sqlite3.connect(self.backend.database_path) as connection:
            connection.execute("CREATE TRIGGER deny_second BEFORE INSERT ON snapshots WHEN NEW.snapshot_id = 'snapshot-2' BEGIN SELECT RAISE(ABORT, 'disk unavailable'); END")
        legacy = MemoryNoteBackend()
        for value in (sample(), sample(2, "snapshot-1")):
            legacy.create_note(388, 6236, encode_note(self.repo.validate_snapshot(value)))
        backend = SQLiteStateBackend(origin="https://import.test", root=self.root, legacy_backend=legacy)
        self.assertEqual(ReviewStateRepository(backend).list_history(388, 6236).status, "INCONCLUSIVE")
        with sqlite3.connect(self.backend.database_path) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM snapshots").fetchone()[0], 0)
            self.assertEqual(connection.execute("SELECT count(*) FROM imports WHERE origin='https://import.test'").fetchone()[0], 0)

    def test_symlink_root_and_journal_are_rejected(self):
        private = Path(self.temp.name) / "private"
        private.mkdir(mode=0o700)
        self.root.symlink_to(private, target_is_directory=True)
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
        self.root.unlink()
        self.repo.save_snapshot(sample())
        journal_target = Path(self.temp.name) / "external"
        journal_target.write_text("untouched")
        Path(str(self.backend.database_path) + "-journal").symlink_to(journal_target)
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
        self.assertEqual(journal_target.read_text(), "untouched")

    def test_payload_tampering_and_metadata_identity_mismatch_are_inconclusive(self):
        self.repo.save_snapshot(sample())
        with sqlite3.connect(self.backend.database_path) as connection:
            connection.execute("UPDATE snapshots SET payload='{}', checksum=?", (hashlib.sha256(b"{}").hexdigest(),))
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
        payload = canonical_bytes(sample())
        with sqlite3.connect(self.backend.database_path) as connection:
            connection.execute("UPDATE snapshots SET payload=?, checksum=?, snapshot_id='foreign'", (payload.decode(), hashlib.sha256(payload).hexdigest()))
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")

    def test_insecure_root_file_and_symlinks_fail_closed(self):
        self.root.mkdir(mode=0o755)
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
        self.root.chmod(0o700)
        target = Path(self.temp.name) / "target"
        target.write_text("untouched")
        self.backend.database_path.symlink_to(target)
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")
        self.assertEqual(target.read_text(), "untouched")
        self.backend.database_path.unlink()
        self.repo.save_snapshot(sample())
        self.backend.database_path.chmod(0o644)
        self.assertEqual(self.repo.list_history(388, 6236).status, "INCONCLUSIVE")


class LocalWriterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.backend = SQLiteStateBackend(origin="https://host", root=Path(self.temp.name) / "state")
        self.gateway = FakeGateway()
        self.gateway.create_mr_note = lambda *a, **k: self.fail("remote state write attempted")
        self.policy = IdentityPolicy(state_writer_ids={83}, project_ids={388})
        self.writer = LocalStateWriter(self.backend, self.gateway, self.policy)

    def test_persist_idempotent_without_remote_write_capability(self):
        del self.gateway.create_mr_note
        class ReadOnly:
            get_mr_snapshot = self.gateway.get_mr_snapshot
            get_current_user = self.gateway.get_current_user
            get_project_membership = self.gateway.get_project_membership
        writer = LocalStateWriter(self.backend, ReadOnly(), self.policy)
        result = writer.persist(sample())
        self.assertTrue(result.current)
        self.assertEqual(result.storage_path, str(self.backend.database_path))
        self.assertFalse(hasattr(result, "note_id"))
        self.assertEqual(writer.persist(sample()).state, result.state)
        self.assertEqual(self.gateway.posts, 0)

    def test_identity_membership_action_and_full_revision_gates(self):
        with self.assertRaises(ApprovalRequired):
            self.writer.persist(sample(), action="publish")
        self.gateway.membership["access_level"] = 10
        with self.assertRaises(ApprovalRequired):
            self.writer.persist(sample())
        self.gateway.membership["access_level"] = 30
        self.gateway.user["locked"] = True
        with self.assertRaises(ApprovalRequired):
            self.writer.persist(sample())
        self.gateway.user["locked"] = False
        for field, value in (("head", "f" * 40), ("target_head", "f" * 40), ("base", "f" * 40), ("start", "f" * 40), ("diff_version_id", 999)):
            previous = getattr(self.gateway, field)
            setattr(self.gateway, field, value)
            with self.subTest(field=field), self.assertRaises(StateError):
                self.writer.persist(sample())
            setattr(self.gateway, field, previous)
        self.assertEqual(self.writer.repository.list_history(388, 6236).status, "EMPTY")

    def test_precommit_drift_blocks_and_postcommit_drift_is_historical(self):
        original = self.gateway.get_mr_snapshot
        reads = 0
        def drift(*args):
            nonlocal reads
            reads += 1
            if reads == 2:
                self.gateway.diff_version_id += 1
            return original(*args)
        self.gateway.get_mr_snapshot = drift
        with self.assertRaises(StateError):
            self.writer.persist(sample())
        self.assertEqual(self.writer.repository.list_history(388, 6236).status, "EMPTY")
        self.gateway.diff_version_id -= 1
        reads = -1
        result = self.writer.persist(sample())
        self.assertFalse(result.current)
        self.assertEqual(self.writer.repository.list_history(388, 6236).status, "READY")

    def test_missing_postcommit_snapshot_returns_unknown_currency(self):
        original = self.gateway.get_mr_snapshot
        reads = 0
        def unavailable(*args):
            nonlocal reads
            reads += 1
            if reads == 3:
                raise RuntimeError("offline")
            return original(*args)
        self.gateway.get_mr_snapshot = unavailable
        self.assertIsNone(self.writer.persist(sample()).current)
