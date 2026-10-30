import json
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "contracts/gitlab-review-context-v1.schema.json"
SHA_A = "a" * 40
SHA_B = "b" * 40
SHA_C = "c" * 40
SHA_D = "d" * 40


def context():
    return {
        "schema_version": 1,
        "project_id": 388,
        "mr_iid": 6236,
        "source_branch": "adapter",
        "target_branch": "iss_master_rev",
        "diff_version": {"id": 255405, "base_sha": SHA_A, "target_sha": SHA_B, "head_sha": SHA_C,
                         "state": "collected", "created_at": "2026-10-28T09:00:00Z"},
        "current": {"mr_head_sha": SHA_C, "target_head_sha": SHA_D,
                    "observed_at": "2026-10-28T09:01:00Z"},
        "versions": [{"id": 255405, "base_sha": SHA_A, "target_sha": SHA_B, "head_sha": SHA_C,
                      "state": "collected", "created_at": "2026-10-28T09:00:00Z"}],
        "commits": [{"id": SHA_C, "parent_ids": [SHA_A]}],
        "diff": {"complete": True, "overflow": False, "reasons": [], "expected_files": 1,
                 "returned_files": 1, "files": [{"old_path": "a.vue", "new_path": "a.vue",
                                                 "collapsed": False, "too_large": False}]},
        "discussions": [{"id": "discussion-1", "individual_note": False, "notes": [
            {"id": 10, "body": "Please check", "author": {"id": 3, "name": "Dev", "username": "dev"},
             "created_at": "2026-10-28T09:00:00Z", "updated_at": "2026-10-28T09:00:00Z",
             "resolvable": True, "resolved": False}]}],
        "retrieval": {"source": "gitlab-reviewer-mcp", "started_at": "2026-10-28T09:00:00Z",
                      "finished_at": "2026-10-28T09:01:00Z"},
    }


class GitLabReviewContextContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.validator = Draft202012Validator(json.loads(SCHEMA_PATH.read_text()))

    def assert_valid(self, value):
        self.assertEqual(list(self.validator.iter_errors(value)), [])

    def assert_invalid(self, value):
        self.assertTrue(list(self.validator.iter_errors(value)))

    def test_selected_version_and_current_target_are_separate(self):
        self.assert_valid(context())

    def test_missing_sha_cannot_claim_a_reviewable_context(self):
        value = context()
        value["diff_version"]["head_sha"] = ""
        self.assert_invalid(value)

    def test_discussion_and_reply_need_stable_ids_and_authors(self):
        value = context()
        del value["discussions"][0]["notes"][0]["id"]
        self.assert_invalid(value)

    def test_truncated_diff_cannot_claim_complete(self):
        value = context()
        value["diff"]["files"][0]["too_large"] = True
        self.assert_invalid(value)

    def test_partial_diff_is_representable(self):
        value = context()
        value["diff"].update(complete=False, reasons=["too_large"])
        value["diff"]["files"][0]["too_large"] = True
        self.assert_valid(value)


if __name__ == "__main__":
    unittest.main()
