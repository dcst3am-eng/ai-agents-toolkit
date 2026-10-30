import copy
import unittest

from test_review_state import sample
from uer_state import ReviewStateRepository, StateError, UnknownWriteOutcome
from uer_state.codec import encode_note
from uer_state.gitlab import GitLabStateBackend, GitLabStateWriter, IdentityPolicy, ApprovalRequired
from uer_state.mcp_gateway import GitLabMcpGateway, McpTrustedContext
from uer_state.storage import StorageReadError


class FakeGateway:
    def __init__(self):
        self.notes = []
        self.page_size = 2
        self.fail_page = None
        self.fail_post = False
        self.lose_post_reply = False
        self.fail_get = False
        self.head = sample()["git_snapshot"]["head_sha"]
        self.target_head = sample()["git_snapshot"]["target_branch_head_sha"]
        self.base = sample()["git_snapshot"]["base_sha"]
        self.start = sample()["git_snapshot"]["target_sha"]
        self.diff_version_id = sample()["git_snapshot"]["diff_version_id"]
        self.user = {"id": 83, "state": "active", "locked": False}
        self.membership = {"user_id": 83, "project_id": 388, "access_level": 30, "state": "active"}
        self.posts = 0

    def add(self, body, *, author=83, internal=True, note_id=None):
        note = {"id": note_id or len(self.notes) + 1, "body": body,
                "internal": internal, "author": {"id": author, "state": "active", "locked": False},
                "project_id": 388, "noteable_iid": 6236, "noteable_type": "MergeRequest",
                "created_at": "2026-10-28T09:00:00Z", "updated_at": "2026-10-28T09:00:00Z",
                "system": False, "imported": False}
        self.notes.append(note)
        return note

    def list_mr_notes_page(self, project_id, mr_iid, page, per_page):
        if self.fail_page == page:
            raise RuntimeError("page unavailable")
        start = (page - 1) * self.page_size
        items = self.notes[start:start + self.page_size]
        next_page = page + 1 if start + self.page_size < len(self.notes) else None
        return {"project_id": project_id, "mr_iid": mr_iid, "page": page,
                "notes": copy.deepcopy(items), "next_page": next_page, "complete": next_page is None}

    def get_mr_note(self, project_id, mr_iid, note_id):
        if self.fail_get:
            raise RuntimeError("note unavailable")
        return copy.deepcopy(next(note for note in self.notes if note["id"] == note_id))

    def create_mr_note(self, project_id, mr_iid, body, *, internal):
        assert internal is True
        self.posts += 1
        if self.fail_post:
            raise UnknownWriteOutcome("lost request")
        note = self.add(body)
        if self.lose_post_reply:
            raise UnknownWriteOutcome("lost reply")
        return copy.deepcopy(note)

    def get_mr_snapshot(self, project_id, mr_iid):
        return {"project_id": 388, "mr_iid": 6236,
                "head_sha": self.head, "target_branch_head_sha": self.target_head,
                "base_sha": self.base,
                "start_sha": self.start,
                "diff_version_id": self.diff_version_id}

    def get_current_user(self):
        return copy.deepcopy(self.user)

    def get_project_membership(self, project_id, user_id):
        return copy.deepcopy(self.membership)


class GitLabStateTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeGateway()
        self.backend = GitLabStateBackend(self.api, trusted_author_ids={83})
        self.repo = ReviewStateRepository(self.backend)
        self.policy = IdentityPolicy(state_writer_ids={83}, project_ids={388})
        self.writer = GitLabStateWriter(self.backend, self.api, self.policy)

    def test_empty_single_sequential_and_paged_recovery(self):
        self.assertEqual(self.repo.load_latest(388, 6236).status, "EMPTY")
        first = self.repo.validate_snapshot(sample())
        self.api.add("ordinary note")
        self.api.add(encode_note(first))
        self.api.add(encode_note(self.repo.validate_snapshot(sample(2, "snapshot-1"))))
        history = self.repo.load_latest(388, 6236)
        self.assertEqual([s.snapshot_id for s in history.history], ["snapshot-1", "snapshot-2"])
        self.assertEqual(history.status, "READY")
        self.assertEqual(ReviewStateRepository(GitLabStateBackend(self.api, {83})).load_latest(388, 6236).status, "READY")

    def test_unavailable_page_note_and_incomplete_manifest_fail_closed(self):
        self.api.add(encode_note(self.repo.validate_snapshot(sample())))
        self.api.add("ordinary")
        self.api.add("ordinary")
        self.api.fail_page = 2
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")
        self.api.fail_page = None
        self.api.fail_get = True
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")

    def test_untrusted_marker_edited_note_and_foreign_identity_fail_closed(self):
        body = encode_note(self.repo.validate_snapshot(sample()))
        note = self.api.add(body, author=999)
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")
        note["author"]["id"] = 83
        note["updated_at"] = "2026-10-28T09:01:00Z"
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")
        note["updated_at"] = note["created_at"]
        note["noteable_iid"] = 999
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")

    def test_modified_or_deleted_note_during_pagination_is_inconclusive(self):
        self.api.add(encode_note(self.repo.validate_snapshot(sample())))
        calls = 0
        original = self.api.list_mr_notes_page
        def changed(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.api.notes[0]["body"] += " altered"
            return original(*args)
        self.api.list_mr_notes_page = changed
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")

    def test_duplicate_corrupt_public_and_imported_state_notes_are_inconclusive(self):
        body = encode_note(self.repo.validate_snapshot(sample()))
        self.api.add(body)
        self.api.add(body)
        self.assertEqual(self.repo.load_latest(388, 6236).duplicate_note_ids, ("2",))
        self.api.notes[1]["body"] = body.replace("UER-STATE/v1", "UER-STATE/v2")
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")
        self.api.notes[1]["body"] = body
        self.api.notes[1]["internal"] = False
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")
        self.api.notes[1]["internal"] = True
        self.api.notes[1]["imported"] = True
        self.assertEqual(self.repo.load_latest(388, 6236).status, "INCONCLUSIVE")

    def test_writer_explicit_action_internal_verified_and_idempotent(self):
        result = self.writer.persist(sample(), action="persist_review_state")
        self.assertEqual(result.note_id, 1)
        self.assertTrue(result.current)
        self.assertTrue(self.api.notes[0]["internal"])
        self.assertEqual(self.writer.persist(sample(), action="persist_review_state").note_id, 1)
        self.assertEqual(self.api.posts, 1)

    def test_writer_reconciles_unknown_post_and_fails_read_after_write(self):
        self.api.lose_post_reply = True
        self.assertEqual(self.writer.persist(sample(), action="persist_review_state").note_id, 1)
        self.assertEqual(self.api.posts, 1)
        self.api = FakeGateway()
        self.api.fail_get = True
        writer = GitLabStateWriter(GitLabStateBackend(self.api, {83}), self.api, self.policy)
        with self.assertRaises(UnknownWriteOutcome):
            writer.persist(sample(), action="persist_review_state")

    def test_public_post_result_never_counts_as_saved_state(self):
        original = self.api.create_mr_note
        def public(*args, **kwargs):
            note = original(*args, **kwargs)
            note["internal"] = False
            self.api.notes[0]["internal"] = False
            return note
        self.api.create_mr_note = public
        with self.assertRaises(UnknownWriteOutcome):
            self.writer.persist(sample(), action="persist_review_state")
        self.assertEqual(self.api.posts, 1)

    def test_writer_requires_authorization_and_current_sha(self):
        with self.assertRaises(ApprovalRequired):
            self.writer.persist(sample(), action="anything_else")
        self.api.membership["access_level"] = 10
        with self.assertRaises(ApprovalRequired):
            self.writer.persist(sample(), action="persist_review_state")
        self.api.membership["access_level"] = 30
        self.api.head = "f" * 40
        with self.assertRaises(StateError):
            self.writer.persist(sample(), action="persist_review_state")
        self.assertEqual(self.api.posts, 0)

    def test_changed_head_after_post_is_historical(self):
        original = self.api.create_mr_note
        def move_head(*args, **kwargs):
            note = original(*args, **kwargs)
            self.api.head = "f" * 40
            return note
        self.api.create_mr_note = move_head
        result = self.writer.persist(sample(), action="persist_review_state")
        self.assertFalse(result.current)

    def test_changed_diff_version_after_post_is_historical(self):
        original = self.api.create_mr_note
        def move_version(*args, **kwargs):
            note = original(*args, **kwargs)
            self.api.diff_version_id += 1
            return note
        self.api.create_mr_note = move_version
        result = self.writer.persist(sample(), action="persist_review_state")
        self.assertFalse(result.current)

    def test_unavailable_sha_after_post_does_not_claim_current(self):
        original = self.api.create_mr_note
        def lose_snapshot(*args, **kwargs):
            note = original(*args, **kwargs)
            self.api.get_mr_snapshot = lambda *_: (_ for _ in ()).throw(RuntimeError("unavailable"))
            return note
        self.api.create_mr_note = lose_snapshot
        result = self.writer.persist(sample(), action="persist_review_state")
        self.assertIsNone(result.current)
        self.assertEqual(result.note_id, 1)

    def test_risk_approval_requires_separate_policy(self):
        with self.assertRaises(ApprovalRequired):
            self.policy.authorize("risk_approver", 388, self.api)

    def test_write_gateway_rejects_arbitrary_trusted_json_or_fixture(self):
        with self.assertRaises(ValueError):
            GitLabMcpGateway(lambda *_: {}, write_call=lambda *_: {}, trusted_context=self.api)
        with self.assertRaises(ValueError):
            GitLabMcpGateway(lambda *_: {}, write_call=lambda *_: {}, trusted_context=None)

    def test_trusted_context_requires_fresh_api_provenance_and_operation(self):
        import json
        from datetime import datetime, timezone
        observed = {"source": "gitlab-api", "checked_at": datetime.now(timezone.utc).isoformat(),
                    "project_id": 388, "mr_iid": 6236, "user": self.api.get_current_user(),
                    "membership": self.api.get_project_membership(388, 83),
                    "revision": self.api.get_mr_snapshot(388, 6236)}
        def read(name, args):
            self.assertEqual(name, "get_gitlab_write_context")
            return {"content": [{"type": "text", "text": json.dumps(observed)}]}
        trusted = McpTrustedContext(read, 388, 6236, allowed_operations=frozenset())
        gateway = GitLabMcpGateway(read, write_call=lambda *_: {}, trusted_context=trusted)
        with self.assertRaises(ApprovalRequired):
            self.policy.authorize("state_writer", 388, gateway)
        observed["source"] = "mr-comment"
        with self.assertRaises(StorageReadError):
            trusted.get_current_user()
        observed["source"] = "gitlab-api"
        observed["checked_at"] = "2020-01-01T00:00:00Z"
        with self.assertRaises(StorageReadError):
            trusted.get_mr_snapshot(388, 6236)

    def test_mcp_bridge_uses_separate_read_and_write_capabilities(self):
        import json
        calls = []
        def wrap(value):
            return {"content": [{"type": "text", "text": json.dumps(value)}]}
        def read(name, args):
            calls.append(name)
            if name == "get_gitlab_write_context":
                from datetime import datetime, timezone
                return wrap({"source": "gitlab-api", "checked_at": datetime.now(timezone.utc).isoformat(),
                             "project_id": 388, "mr_iid": 6236, "user": self.api.get_current_user(),
                             "membership": self.api.get_project_membership(388, 83),
                             "revision": self.api.get_mr_snapshot(388, 6236)})
            if name == "get_mr_notes_page":
                return wrap(self.api.list_mr_notes_page(int(args["projectId"]), args["mrIid"], args["page"], args["perPage"]))
            return wrap(self.api.get_mr_note(int(args["projectId"]), args["mrIid"], args["noteId"]))
        def write(name, args):
            calls.append(name)
            return wrap(self.api.create_mr_note(int(args["projectId"]), args["mrIid"], args["body"], internal=args["internal"]))
        trusted = McpTrustedContext(read, 388, 6236, allowed_operations=frozenset({"state_writer"}))
        gateway = GitLabMcpGateway(read, write_call=write, trusted_context=trusted)
        result = GitLabStateWriter(GitLabStateBackend(gateway, {83}), gateway, self.policy).persist(
            sample(), action="persist_review_state")
        self.assertEqual(result.note_id, 1)
        self.assertIn("get_mr_notes_page", calls)
        self.assertIn("get_mr_note", calls)
        self.assertEqual(calls.count("create_mr_internal_note"), 1)


if __name__ == "__main__":
    unittest.main()
