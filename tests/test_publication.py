import copy
import hashlib
import hmac
import unittest

from test_gitlab_review_context import context
from test_review_state import finding, sample
from uer_publication import ControlledPublisher, PublicationError, PublicationPlanner, HmacApprovalVerifier
from uer_publication.service import MARKER, validate_plan, _digest
from uer_state import MemoryNoteBackend, ReviewStateRepository
from uer_state.gitlab import ApprovalRequired, IdentityPolicy
from uer_state.validation import canonical_bytes


PATCH = "@@ -1,4 +1,4 @@\n one\n-old\n+new\n last\n more\n"


class Gateway:
    def __init__(self, source):
        self.source = source
        self.discussions = []
        self.posts = 0
        self.unknown = False
        self.fail = False
        self.mismatch = False
        self.move_after_post = False
        self.fail_second = False
        self.bad_author = False

    def get_current_user(self):
        return {"id": 83, "state": "active", "locked": False}

    def get_project_membership(self, project_id, user_id):
        return {"project_id": project_id, "user_id": user_id, "state": "active", "access_level": 40}

    def get_review_context(self, project_id, mr_iid):
        if self.fail:
            raise RuntimeError("GitLab unavailable")
        result = copy.deepcopy(self.source)
        result["discussions"] = []
        for discussion in self.discussions:
            notes = []
            for note in discussion["notes"]:
                notes.append({"id": note["id"], "body": note["body"],
                              "author": {"id": note.get("author", {}).get("id", 83),
                                         "name": "Publisher", "username": "publisher"},
                              "created_at": "2026-10-28T09:00:00Z", "updated_at": "2026-10-28T09:00:00Z",
                              "resolvable": True, "resolved": False})
            result["discussions"].append({"id": discussion["id"],
                                          "individual_note": False, "notes": notes})
        return result

    def get_diff_version_file(self, project_id, mr_iid, version_id, old_path, new_path):
        version = self.source["diff_version"]
        return {"project_id": project_id, "mr_iid": mr_iid, "diff_version_id": version_id,
                "base_sha": version["base_sha"], "start_sha": version["target_sha"],
                "head_sha": version["head_sha"], "old_path": old_path, "new_path": new_path,
                "diff": PATCH}

    def create_inline_discussion(self, project_id, mr_iid, body, position, expected_revision):
        self.posts += 1
        if self.fail_second and self.posts == 2:
            raise RuntimeError("second POST failed")
        note = {"id": 100 + self.posts, "body": body, "position": copy.deepcopy(position),
                "author": {"id": 999 if self.bad_author else 83}}
        if self.mismatch:
            note["position"]["head_sha"] = "f" * 40
        discussion = {"id": f"discussion-{self.posts}", "notes": [note]}
        self.discussions.append(discussion)
        if self.move_after_post:
            self.source["current"]["mr_head_sha"] = "f" * 40
        if self.unknown:
            raise RuntimeError("timeout after POST")
        return copy.deepcopy(discussion)

    def get_discussion(self, project_id, mr_iid, discussion_id):
        return copy.deepcopy(next(item for item in self.discussions if item["id"] == discussion_id))


class Writer:
    def __init__(self, repo):
        self.repo = repo
        self.fail = False
        self.after_persist = None

    def persist(self, value, *, action):
        if self.fail:
            raise RuntimeError("state write unavailable")
        assert action == "persist_review_state"
        result = self.repo.save_snapshot(value)
        if self.after_persist:
            self.after_persist()
        return result


class Approval:
    def __init__(self):
        self.allowed = False

    def verify(self, digest, selected, reference):
        return self.allowed and reference == "approval-1" and bool(digest) and bool(selected)


def publication_finding(index):
    value = finding(index)
    value["comment"] = {
        "language": "ru", "category": "API Contract", "title": "Утрачен guard ответа",
        "problem": "Ветка обработки не защищает пустой ответ.", "condition": "При пустом ответе API.",
        "actual": "Обращение к отсутствующему значению вызывает ошибку.",
        "expected": "Пустой ответ обрабатывается без ошибки.",
        "impact": "Пользователь не может завершить операцию.",
        "change": "Восстановить проверку пустого ответа.", "constraints": [],
        "acceptance_criteria": ["Пустой ответ обрабатывается без ошибки; заполненный сохраняет поведение."],
        "limitations": []}
    return value


class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.source = context()
        self.source["diff"]["files"] = [{"old_path": "resources/agro/app/A.vue",
                                           "new_path": "resources/agro/app/A.vue",
                                           "collapsed": False, "too_large": False}]
        self.value = sample()
        self.value["verdict"]["engineering"] = "Changes required"
        self.value["findings"] = [publication_finding(1), publication_finding(2)]
        self.value["findings"][0]["location"]["line"] = 2
        self.value["findings"][1]["location"]["line"] = 3
        self.repo = ReviewStateRepository(MemoryNoteBackend())
        self.state = self.repo.save_snapshot(self.value)
        self.gateway = Gateway(self.source)
        self.writer = Writer(self.repo)
        self.approval = Approval()
        self.policy = IdentityPolicy(state_writer_ids={83}, review_publisher_ids={83}, project_ids={388})
        self.publisher = ControlledPublisher(self.gateway, self.repo, self.writer, self.policy, self.approval)
        self.planner = PublicationPlanner()

    def proposal(self, finding_id="F-0001", side="new", line=2):
        return {"finding_id": finding_id, "side": side, "line": line,
                "old_path": "resources/agro/app/A.vue", "new_path": "resources/agro/app/A.vue"}

    def plan(self, proposals=None):
        return self.planner.plan(self.state, self.source,
                                 {("resources/agro/app/A.vue", "resources/agro/app/A.vue"): PATCH},
                                 proposals or [self.proposal()])

    def publish(self, plan):
        self.approval.allowed = True
        return self.publisher.publish(plan, selected_fingerprints=tuple(item["fingerprint"] for item in plan["items"] if item["action"] == "create"),
                                      approval_reference="approval-1", action="publish_inline_discussions")

    def test_added_line_and_contract(self):
        plan = self.plan()
        validate_plan(plan)
        self.assertEqual((plan["items"][0]["old_line"], plan["items"][0]["new_line"]), (None, 2))
        self.assertEqual(plan["items"][0]["action"], "create")

    def test_deleted_and_context_lines(self):
        deleted = self.plan([self.proposal(side="old", line=2)])
        self.assertEqual((deleted["items"][0]["old_line"], deleted["items"][0]["new_line"]), (2, None))
        value = copy.deepcopy(self.value); value["findings"][0]["location"]["line"] = 1
        state = self.repo.validate_snapshot(value)
        unchanged = self.planner.plan(state, self.source,
                                      {("resources/agro/app/A.vue", "resources/agro/app/A.vue"): PATCH},
                                      [self.proposal(side="new", line=1)])
        self.assertEqual((unchanged["items"][0]["old_line"], unchanged["items"][0]["new_line"]), (1, 1))

    def test_renamed_file(self):
        self.source["diff"]["files"][0]["new_path"] = "resources/agro/app/B.vue"
        proposal = self.proposal(); proposal["new_path"] = "resources/agro/app/B.vue"
        plan = self.planner.plan(self.state, self.source,
                                 {("resources/agro/app/A.vue", "resources/agro/app/B.vue"): PATCH}, [proposal])
        self.assertEqual(plan["items"][0]["new_path"], "resources/agro/app/B.vue")

    def test_invalid_line_and_missing_patch_block(self):
        value = copy.deepcopy(self.value); value["findings"][0]["location"]["line"] = 99
        state = self.repo.validate_snapshot(value)
        invalid = self.planner.plan(state, self.source,
                                    {("resources/agro/app/A.vue", "resources/agro/app/A.vue"): PATCH},
                                    [self.proposal(line=99)])
        self.assertEqual(invalid["items"][0]["reason"], "LINE_NOT_IN_DIFF")
        plan = self.planner.plan(self.state, self.source, {}, [self.proposal()])
        self.assertEqual(plan["items"][0]["reason"], "DIFF_PATCH_UNAVAILABLE")

    def test_source_target_and_version_change_block_plan(self):
        for mutation in (lambda c: c["current"].update(mr_head_sha="f" * 40),
                         lambda c: c["current"].update(target_head_sha="f" * 40),
                         lambda c: c["diff_version"].update(id=999)):
            changed = copy.deepcopy(self.source); mutation(changed)
            with self.assertRaisesRegex(PublicationError, "STALE_REVIEW"):
                self.planner.plan(self.state, changed, {}, [self.proposal()])

    def test_missing_or_wrong_approval_and_changed_text(self):
        plan = self.plan()
        with self.assertRaises(ApprovalRequired):
            self.publisher.publish(plan, selected_fingerprints=(plan["items"][0]["fingerprint"],),
                                   approval_reference="approval-1", action="publish_inline_discussions")
        self.approval.allowed = True
        altered = copy.deepcopy(plan); altered["items"][0]["body"] += " changed"
        with self.assertRaises(PublicationError):
            self.publish(altered)
        self.assertEqual(self.gateway.posts, 0)

    def test_correct_inline_multiple_and_state_recovery(self):
        second = self.proposal("F-0002", line=3)
        result = self.publish(self.plan([self.proposal(), second]))
        self.assertEqual([item["status"] for item in result], ["PUBLISHED", "PUBLISHED"])
        self.assertEqual(self.gateway.posts, 2)
        latest = self.repo.load_latest(388, 6236).latest
        self.assertEqual(len(latest.value["publication_records"]), 2)
        self.assertEqual(len(self.repo.list_history(388, 6236).history), 5)

    def test_repeat_run_and_updated_finding_do_not_repost(self):
        plan = self.plan()
        self.publish(plan)
        self.assertEqual(self.publish(plan)[0]["status"], "ALREADY_PUBLISHED")
        self.assertEqual(self.gateway.posts, 1)
        next_plan = self.planner.plan(self.repo.load_latest(388, 6236).latest,
                                      self.gateway.get_review_context(388, 6236),
                                      {("resources/agro/app/A.vue", "resources/agro/app/A.vue"): PATCH},
                                      [self.proposal()])
        self.assertEqual(next_plan["items"][0]["status"], "ALREADY_PUBLISHED")

    def test_unknown_post_is_recovered_without_second_post(self):
        plan = self.plan(); self.gateway.unknown = True
        self.assertEqual(self.publish(plan)[0]["status"], "UNKNOWN_POST_OUTCOME")
        self.gateway.unknown = False
        self.assertEqual(self.publish(plan)[0]["status"], "RECOVERED")
        self.assertEqual(self.gateway.posts, 1)

    def test_partial_failure_and_read_after_write_mismatch(self):
        plan = self.plan([self.proposal(), self.proposal("F-0002", line=3)])
        self.gateway.mismatch = True
        result = self.publish(plan)
        self.assertEqual(result[0]["status"], "UNKNOWN_POST_OUTCOME")
        self.assertEqual(self.gateway.posts, 1)
        self.assertEqual(len(self.repo.list_history(388, 6236).history), 2)

    def test_state_write_failure_can_recover_from_discussion(self):
        plan = self.plan(); self.writer.fail = True
        self.assertEqual(self.publish(plan)[0]["status"], "FAILED")
        self.writer.fail = False
        self.assertEqual(self.publish(plan)[0]["status"], "PUBLISHED")
        self.assertEqual(self.gateway.posts, 1)

    def test_stale_before_post_and_gitlab_unavailable(self):
        plan = self.plan(); self.gateway.source["current"]["mr_head_sha"] = "f" * 40
        self.assertEqual(self.publish(plan)[0]["status"], "STALE_REVIEW")
        self.assertEqual(self.gateway.posts, 0)
        self.gateway.source = self.source; self.gateway.fail = True
        self.assertEqual(self.publish(plan)[0]["status"], "FAILED")

    def test_duplicate_discussion_and_untrusted_context(self):
        plan = self.plan(); marker = MARKER.format(plan["items"][0]["fingerprint"])
        self.gateway.discussions = [{"id": "a", "notes": [{"id": 1, "body": "x" + marker}]},
                                    {"id": "b", "notes": [{"id": 2, "body": "x" + marker}]}]
        self.assertEqual(self.publish(plan)[0]["status"], "FAILED")
        self.assertEqual(self.gateway.posts, 0)

    def test_hmac_grant_binds_exact_plan_selection_and_revision(self):
        plan = self.plan([self.proposal(), self.proposal("F-0002", line=3)])
        selected = tuple(item["fingerprint"] for item in plan["items"])
        secret = b"x" * 32
        message = canonical_bytes({"grant_id": "human-1", "plan_digest": plan["plan_digest"],
                                   "selected_fingerprints": list(selected)})
        reference = "human-1:" + hmac.new(secret, message, hashlib.sha256).hexdigest()
        verifier = HmacApprovalVerifier(secret)
        self.assertTrue(verifier.verify(plan["plan_digest"], selected, reference))
        self.assertFalse(verifier.verify(plan["plan_digest"], selected[:1], reference))
        self.assertFalse(verifier.verify("f" * 64, selected, reference))

    def test_attempt_before_post_prevents_unknown_retry(self):
        plan = self.plan()
        original_head = self.source["current"]["mr_head_sha"]
        self.writer.after_persist = lambda: self.gateway.source["current"].update(mr_head_sha="f" * 40)
        self.assertEqual(self.publish(plan)[0]["status"], "STALE_REVIEW")
        self.assertEqual(self.gateway.posts, 0)
        self.gateway.source["current"]["mr_head_sha"] = original_head
        self.writer.after_persist = None
        self.assertEqual(self.publish(plan)[0]["status"], "UNKNOWN_POST_OUTCOME")
        self.assertEqual(self.gateway.posts, 0)

    def test_change_between_post_and_verification_is_reported(self):
        self.gateway.move_after_post = True
        result = self.publish(self.plan())
        self.assertEqual(result[0]["status"], "PUBLISHED_STALE_REVIEW")
        self.assertEqual(self.gateway.posts, 1)
        latest = self.repo.load_latest(388, 6236).latest
        self.assertEqual(len(latest.value["publication_attempts"]), 1)
        self.assertEqual(latest.value.get("publication_records", []), [])

    def test_partial_second_post_keeps_first_verified(self):
        self.gateway.fail_second = True
        result = self.publish(self.plan([self.proposal(), self.proposal("F-0002", line=3)]))
        self.assertEqual([item["status"] for item in result], ["PUBLISHED", "UNKNOWN_POST_OUTCOME"])
        latest = self.repo.load_latest(388, 6236).latest
        self.assertEqual(len(latest.value["publication_records"]), 1)
        self.assertEqual(len(latest.value["publication_attempts"]), 2)

    def test_untrusted_author_and_forged_position_fail_closed(self):
        self.gateway.bad_author = True
        self.assertEqual(self.publish(self.plan())[0]["status"], "UNKNOWN_POST_OUTCOME")
        self.assertEqual(self.gateway.posts, 1)
        other = self.plan([self.proposal("F-0002", line=3)])
        other["items"][0]["new_line"] = 99
        item = other["items"][0]
        payload = {key: value for key, value in item.items() if key not in {"fingerprint", "status", "reason", "action", "existing_discussion_id", "approval_reference"}}
        payload.update({"project_id": other["project_id"], "mr_iid": other["mr_iid"],
                        "review_id": other["review_id"], "git_snapshot": other["git_snapshot"]})
        item["fingerprint"] = _digest(payload)
        other["plan_digest"] = _digest({key: value for key, value in other.items() if key != "plan_digest"})
        self.assertEqual(self.publish(other)[0]["status"], "FAILED")
        self.assertEqual(self.gateway.posts, 1)


if __name__ == "__main__":
    unittest.main()
