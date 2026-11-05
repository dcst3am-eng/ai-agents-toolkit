import copy
import hashlib
import hmac
import unittest

import test_publication
from test_review_state import finding
from uer_hybrid import HybridExecutor, PolicyAuthority, PolicyDenied
from uer_state.gitlab import IdentityPolicy
from uer_state.mcp_gateway import GitLabMcpGateway, McpTrustedContext
from uer_state.repository import UnknownWriteOutcome
from uer_state.validation import canonical_bytes


KEY = b"h" * 32
ACTIONS = {name: "disabled" for name in (
    "save_review_state", "publish_required_finding", "publish_recommendation",
    "reply_to_discussion", "resolve_discussion", "approve_mr", "merge_mr")}


def signed(policy):
    return {"policy": policy, "signature": hmac.new(KEY, canonical_bytes(policy), hashlib.sha256).hexdigest()}


class Gateway(test_publication.Gateway):
    def __init__(self, source):
        super().__init__(source)
        self.approvals = 0
        self.replies = 0
        self.resolutions = 0
        self.quality = None

    def get_mr_snapshot(self, project_id, mr_iid):
        version = self.source["diff_version"]
        return {"project_id": project_id, "mr_iid": mr_iid,
                "base_sha": version["base_sha"], "start_sha": version["target_sha"],
                "head_sha": self.source["current"]["mr_head_sha"],
                "target_branch_head_sha": self.source["current"]["target_head_sha"],
                "diff_version_id": version["id"]}

    def get_approval_context(self, project_id, mr_iid):
        return copy.deepcopy(self.quality)

    def approve_mr(self, project_id, mr_iid, expected_revision):
        self.approvals += 1
        self.quality["approved_by"] = [83]
        return {"approved_by_user_id": 83, "head_sha": expected_revision["head_sha"]}

    def create_discussion_reply(self, project_id, mr_iid, discussion_id, body, expected_revision, **kwargs):
        self.replies += 1
        discussion = next(d for d in self.discussions if d["id"] == discussion_id)
        note = {"id": 900 + self.replies, "body": body, "author": {"id": 83},
                "updated_at": "2026-10-29T10:00:00Z", "resolved": False}
        discussion["notes"].append(note)
        return copy.deepcopy(note)

    def resolve_discussion(self, project_id, mr_iid, discussion_id, expected_revision, **kwargs):
        self.resolutions += 1
        discussion = next(d for d in self.discussions if d["id"] == discussion_id)
        discussion["notes"][0]["resolved"] = True
        return {"resolved": True}


class HybridTests(unittest.TestCase):
    def setUp(self):
        fixture = test_publication.PublicationTests()
        fixture.setUp()
        fixture.value["reviewer"]["policy_status"] = "valid"
        fixture.repo = test_publication.ReviewStateRepository(test_publication.MemoryNoteBackend())
        fixture.state = fixture.repo.save_snapshot(fixture.value)
        fixture.writer = test_publication.Writer(fixture.repo)
        self.fixture = fixture
        self.original_source = copy.deepcopy(fixture.source)
        self.gateway = Gateway(fixture.source)
        self.policy = {"schema_version": 1, "policy_id": "agro-pilot", "project_id": 388,
                       "mr_iids": [6236, 6249], "target_branches": [fixture.source["target_branch"]],
                       "actions": dict(ACTIONS), "mr_restrictions": {},
                       "excluded_approval_mrs": [6249], "expires_at": 9999999999}
        self.policy["actions"]["save_review_state"] = "automatic"
        self.identity = IdentityPolicy(state_writer_ids={83}, review_publisher_ids={83},
                                       discussion_writer_ids={83}, mr_approver_ids={83}, project_ids={388})
        self.authority = PolicyAuthority(KEY)

    def executor(self, envelope=None):
        return HybridExecutor(self.authority, signed(self.policy) if envelope is None else envelope,
                              self.gateway, self.fixture.repo, self.fixture.writer, self.identity)

    def plan(self):
        return self.fixture.plan()

    def test_valid_automatic_required_fix_and_partial_recovery(self):
        self.policy["actions"]["publish_required_finding"] = "automatic"
        plan = self.plan()
        selected = (plan["items"][0]["fingerprint"],)
        self.gateway.unknown = True
        self.assertEqual(self.executor().publish(plan, selected=selected)[0]["status"], "UNKNOWN_POST_OUTCOME")
        self.gateway.unknown = False
        self.assertEqual(self.executor().publish(plan, selected=selected)[0]["status"], "RECOVERED")
        self.assertEqual(self.gateway.posts, 1)

    def test_manual_disabled_missing_invalid_scope_and_self_authorization(self):
        plan = self.plan(); selected = (plan["items"][0]["fingerprint"],)
        for mode in ("manual", "disabled"):
            self.policy["actions"]["publish_required_finding"] = mode
            with self.assertRaises(PolicyDenied): self.executor().publish(plan, selected=selected)
        with self.assertRaises(PolicyDenied): self.executor(envelope={}).publish(plan, selected=selected)
        self.policy["actions"]["publish_required_finding"] = "automatic"
        forged = signed(self.policy); forged["policy"]["project_id"] = 999
        with self.assertRaises(PolicyDenied): self.executor(envelope=forged).publish(plan, selected=selected)
        self.policy["mr_iids"] = [6249]
        with self.assertRaises(PolicyDenied): self.executor().publish(plan, selected=selected)
        self.assertEqual(self.gateway.posts, 0)

    def test_stale_duplicate_inconclusive_and_missing_capability(self):
        self.policy["actions"]["publish_required_finding"] = "automatic"
        plan = self.plan(); selected = (plan["items"][0]["fingerprint"],)
        self.gateway.source["current"]["mr_head_sha"] = "f" * 40
        with self.assertRaises(PolicyDenied): self.executor().publish(plan, selected=selected)
        self.gateway.source = copy.deepcopy(self.original_source)
        with self.assertRaises(PolicyDenied): self.executor().publish(plan, selected=selected * 2)
        bad = copy.deepcopy(self.fixture.value)
        bad["findings"][0]["evidence_level"] = "derived"
        bad["snapshot_id"] = "snapshot-derived"; bad["review_id"] = "review-derived"
        bad["iteration"] = 2; bad["parent_snapshot_id"] = self.fixture.state.snapshot_id
        self.fixture.repo.save_snapshot(bad)
        with self.assertRaises(PolicyDenied): self.executor().publish(plan, selected=selected)
        self.fixture.repo = test_publication.ReviewStateRepository(test_publication.MemoryNoteBackend())
        self.fixture.repo.save_snapshot(self.fixture.value)
        self.fixture.writer = test_publication.Writer(self.fixture.repo)
        self.identity = IdentityPolicy(state_writer_ids={83}, project_ids={388})
        with self.assertRaises(PolicyDenied): self.executor().publish(plan, selected=selected)
        self.assertEqual(self.gateway.posts, 0)

    def test_recommendations_require_stronger_evidence(self):
        self.policy["actions"]["publish_recommendation"] = "automatic"
        recommended = self.fixture.value["findings"][0]
        recommended["disposition"] = "Recommended"
        recommended["rule_id"] = "AGRO-1"
        self.fixture.repo = test_publication.ReviewStateRepository(test_publication.MemoryNoteBackend())
        self.fixture.state = self.fixture.repo.save_snapshot(self.fixture.value)
        self.fixture.writer = test_publication.Writer(self.fixture.repo)
        plan = self.plan(); selected = (plan["items"][0]["fingerprint"],)
        with self.assertRaises(PolicyDenied): self.executor().publish(plan, selected=selected)
        recommended["evidence_refs"].append("test:reproduced")
        self.fixture.repo = test_publication.ReviewStateRepository(test_publication.MemoryNoteBackend())
        self.fixture.state = self.fixture.repo.save_snapshot(self.fixture.value)
        self.fixture.writer = test_publication.Writer(self.fixture.repo)
        plan = self.plan(); selected = (plan["items"][0]["fingerprint"],)
        self.assertEqual(self.executor().publish(plan, selected=selected)[0]["status"], "PUBLISHED")

    def test_unmarked_matching_discussion_blocks_automatic_post(self):
        self.policy["actions"]["publish_required_finding"] = "automatic"
        plan = self.plan(); item = plan["items"][0]
        self.gateway.discussions = [{"id": "older", "notes": [{"id": 77, "body": item["body"],
                                                                  "author": {"id": 99}}]}]
        with self.assertRaises(PolicyDenied):
            self.executor().publish(plan, selected=(item["fingerprint"],))
        self.assertEqual(self.gateway.posts, 0)

    def test_mr_restrictions_reduce_permissions_and_merge_stays_manual(self):
        self.policy["actions"]["merge_mr"] = "automatic"
        with self.assertRaises(PolicyDenied):
            self.authority.require_automatic(signed(self.policy), "merge_mr", 388, 6236,
                                             self.fixture.source["target_branch"])
        self.policy["actions"]["merge_mr"] = "manual"
        self.policy["actions"]["publish_required_finding"] = "automatic"
        restriction = dict(self.policy["actions"]); restriction["publish_required_finding"] = "manual"
        self.policy["mr_restrictions"] = {"6236": restriction}
        with self.assertRaises(PolicyDenied):
            self.executor().publish(self.plan(), selected=(self.plan()["items"][0]["fingerprint"],))
        restriction["publish_recommendation"] = "automatic"
        with self.assertRaises(PolicyDenied): self.authority.verify(signed(self.policy))

    def _quality(self):
        git = self.gateway.get_mr_snapshot(388, 6236)
        return {"source": "gitlab-api", "project_id": 388, "mr_iid": 6236,
                "head_sha": git["head_sha"], "target_branch_head_sha": git["target_branch_head_sha"],
                "diff_version_id": git["diff_version_id"], "target_branch": self.fixture.source["target_branch"],
                "actor_id": 83, "state": "opened", "approval_ready": True,
                "constraints_verified": True, "reauthentication_required": False, "approved_by": [],
                "pipeline": {"sha": git["head_sha"], "status": "success"},
                "draft": False, "mandatory_rules_evaluated": True, "review_coverage_complete": True,
                "human_decisions_complete": True, "can_approve": True, "approval_rules_allow": True,
                "project_restrictions_allow": True, "unresolved_blocking_discussions": [],
                "required_ci_complete": True,
                "required_ci": [{"name": "tests", "status": "success"}]}

    def test_approval_quality_gates_and_test_mr_exclusion(self):
        self.policy["actions"]["approve_mr"] = "automatic"
        self.gateway.quality = self._quality()
        with self.assertRaises(PolicyDenied): self.executor().approve_mr(388, 6236)
        clean = copy.deepcopy(self.fixture.value)
        clean["findings"] = []
        clean["verdict"] = {"engineering": "Pass", "reasons": ["verified"], "unconfirmed_areas": []}
        clean["iteration"] = 2; clean["parent_snapshot_id"] = self.fixture.state.snapshot_id
        clean["snapshot_id"] = "snapshot-clean"; clean["review_id"] = "review-clean"
        self.fixture.repo.save_snapshot(clean)
        for key, value in (("pipeline", None), ("pipeline", {"sha": "c" * 40, "status": "failed"}),
                           ("draft", True), ("constraints_verified", False),
                           ("can_approve", False)):
            self.gateway.quality = self._quality(); self.gateway.quality[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(PolicyDenied):
                self.executor().approve_mr(388, 6236)
        self.gateway.quality = self._quality()
        self.gateway.source["current"]["mr_head_sha"] = "f" * 40
        with self.assertRaises(PolicyDenied): self.executor().approve_mr(388, 6236)
        self.gateway.source = copy.deepcopy(self.original_source)
        self.assertEqual(self.executor().approve_mr(388, 6236)["approved_by_user_id"], 83)
        self.assertEqual(self.gateway.approvals, 1)
        with self.assertRaises(PolicyDenied):
            self.authority.require_automatic(signed(self.policy), "approve_mr", 388, 6249,
                                             self.fixture.source["target_branch"])

    def _resolution_record(self, result="fixed_verified", risk=False):
        git = self.fixture.value["git_snapshot"]
        reply = {"id": 11, "body": "Fixed in current source", "author": {"id": 7},
                 "updated_at": "2026-10-29T10:00:00Z", "resolved": False}
        self.gateway.discussions = [{"id": "discussion-1", "notes": [
            {"id": 10, "body": "Original finding", "author": {"id": 83},
             "updated_at": "2026-10-28T10:00:00Z", "resolved": False}, reply]}]
        status = {"fixed_verified": "resolved", "incorrect_finding": "dismissed",
                  "defect_present": "open"}[result]
        record = {"schema_version": 1, "id": "pending", "finding_id": "F-0001",
                  "discussion_id": "discussion-1", "reply_ids": [11],
                  "reply_versions": [{"id": 11, "updated_at": reply["updated_at"],
                                      "body_sha256": hashlib.sha256(reply["body"].encode()).hexdigest()}],
                  "actors": [{"reply_id": 11, "user_id": 7, "username": "developer",
                              "role": "developer", "role_verified": True}],
                  "git_snapshot": {"diff_version_id": git["diff_version_id"],
                                   "base_sha": git["base_sha"], "target_sha": git["target_sha"],
                                   "head_sha": git["head_sha"], "policy_revision": git["policy_revision"]},
                  "arguments": ["Developer reports fix"], "intent": "risk_request" if risk else "fix_claim",
                  "evidence_refs": ["source:verified"],
                  "technical": {"result": result, "plan_action": "recheck",
                                "checks": ["read current source"], "counterarguments": [],
                                "previous_evidence_checked": True, "policy_checked": True},
                  "needs_information": False, "needs_human_approval": risk or status != "open",
                  "proposed_status": status, "reasons": ["verified"], "limitations": [],
                  "exception_proposal": ({"kind": "risk_acceptance", "rationale": "defer",
                                          "review_triggers": [], "task_ref": None, "target_date": None}
                                         if risk else None),
                  "decision_reference": None, "approval": None}
        record["id"] = "resolution-" + hashlib.sha256(canonical_bytes(record)).hexdigest()[:24]
        state = copy.deepcopy(self.fixture.value)
        state["iteration"] = 2; state["parent_snapshot_id"] = self.fixture.state.snapshot_id
        state["snapshot_id"] = "snapshot-resolution"; state["review_id"] = "review-resolution"
        state["findings"][0]["discussion_id"] = "discussion-1"
        state["resolution_records"] = [record]
        self.fixture.repo.save_snapshot(state)
        return record

    def test_automatic_technical_reply_and_resolution(self):
        self.policy["actions"]["reply_to_discussion"] = "automatic"
        self.policy["actions"]["resolve_discussion"] = "automatic"
        record = self._resolution_record()
        executor = self.executor()
        self.assertEqual(executor.reply_to_discussion(record["id"], 388, 6236)["status"], "REPLIED")
        self.assertEqual(executor.reply_to_discussion(record["id"], 388, 6236)["status"], "ALREADY_REPLIED")
        self.assertEqual(executor.resolve_discussion(record["id"], 388, 6236)["status"], "RESOLVED")
        self.assertEqual((self.gateway.replies, self.gateway.resolutions), (1, 1))

    def test_risk_acceptance_never_follows_automatic_reply(self):
        self.policy["actions"]["reply_to_discussion"] = "automatic"
        self.policy["actions"]["resolve_discussion"] = "automatic"
        record = self._resolution_record("defect_present", risk=True)
        with self.assertRaises(PolicyDenied): self.executor().reply_to_discussion(record["id"], 388, 6236)
        with self.assertRaises(PolicyDenied): self.executor().resolve_discussion(record["id"], 388, 6236)
        self.assertEqual((self.gateway.replies, self.gateway.resolutions), (0, 0))

    def test_automatic_state_save_requires_policy_and_current_revision(self):
        self.policy["actions"]["save_review_state"] = "automatic"
        state = copy.deepcopy(self.fixture.value)
        state["iteration"] = 2; state["parent_snapshot_id"] = self.fixture.state.snapshot_id
        state["snapshot_id"] = "snapshot-auto-state"; state["review_id"] = "review-auto-state"
        self.assertEqual(self.executor().save_review_state(state).snapshot_id, "snapshot-auto-state")
        state["iteration"] = 3; state["parent_snapshot_id"] = "snapshot-auto-state"
        state["snapshot_id"] = "snapshot-stale-state"; state["review_id"] = "review-stale-state"
        self.gateway.source["current"]["mr_head_sha"] = "f" * 40
        with self.assertRaises(PolicyDenied): self.executor().save_review_state(state)

    def test_alternative_mcp_writes_cannot_bypass_profile(self):
        writes = []
        trusted = McpTrustedContext(lambda name, args: {}, 388, 6236,
                                    allowed_operations=frozenset())
        gateway = GitLabMcpGateway(lambda name, args: {},
                                   write_call=lambda name, args: writes.append(name),
                                   trusted_context=trusted)
        with self.assertRaises(PermissionError):
            gateway.create_mr_note(388, 6236, "note", internal=True)
        for action in (
            lambda: gateway.create_inline_discussion(388, 6236, "body", {}, {}),
            lambda: gateway.approve_mr(388, 6236, {}),
            lambda: gateway.create_discussion_reply(388, 6236, "d", "body", {}),
            lambda: gateway.resolve_discussion(388, 6236, "d", {}),
        ):
            with self.assertRaises(UnknownWriteOutcome): action()
        self.assertEqual(writes, [])


if __name__ == "__main__":
    unittest.main()
