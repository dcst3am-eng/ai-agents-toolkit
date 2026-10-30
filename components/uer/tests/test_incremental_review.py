"""Deterministic Phase 4.4 plans against small real Git histories."""

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from test_gitlab_review_context import context as context_fixture
from test_review_state import finding, sample
from uer_state import MemoryNoteBackend, Note, ReviewStateRepository
from uer_incremental import ContextRead, EvidenceBinding, PolicySnapshot, plan_review


class IncrementalReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.path = "resources/agro/app/A.vue"
        self.write(self.path, "first\n")
        self.base = self.commit("base")
        self.write(self.path, "bug\n")
        self.old = self.commit("reviewed")
        self.write(self.path, "fixed\n")
        self.head = self.commit("fix")
        self.backend = MemoryNoteBackend()
        self.states = ReviewStateRepository(self.backend)
        self.policy = PolicySnapshot("missing", self.base, f"git:{self.base}")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def write(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def state(self, *, head=None, findings=1, valid=True):
        value = sample()
        value["project_id"], value["mr_iid"] = 388, 6199
        value["git_snapshot"].update(base_sha=self.base, target_sha=self.base,
                                     head_sha=head or self.old, diff_version_id=1,
                                     target_branch_head_sha=self.base,
                                     policy_revision=self.base, code_revision=head or self.old)
        value["reviewer"]["review_mode"] = "git_snapshot" if valid else "local_experimental"
        value["findings"] = [finding(i) for i in range(1, findings + 1)]
        for item in value["findings"]:
            item["location"]["file"] = self.path
        if findings:
            value["verdict"]["engineering"] = "Changes required"
        return value

    def context(self, *, head=None, target=None, files=None, complete=True):
        value = context_fixture()
        value["mr_iid"] = 6199
        version = value["diff_version"]
        version.update(id=2, base_sha=self.base, target_sha=target or self.base,
                       head_sha=head or self.head)
        value["versions"] = [copy.deepcopy(version), {
            **copy.deepcopy(version), "id": 1, "head_sha": self.old}]
        value["current"].update(mr_head_sha=head or self.head, target_head_sha=target or self.base)
        paths = files if files is not None else [(self.path, self.path)]
        value["diff"].update(complete=complete, overflow=not complete,
                             reasons=[] if complete else ["overflow"],
                             expected_files=len(paths), returned_files=len(paths),
                             files=[{"old_path": old, "new_path": new,
                                     "collapsed": False, "too_large": False} for old, new in paths])
        return value

    def plan(self, *, previous=True, state=None, context=None, policy=None, evidence=(), read=None):
        if previous:
            self.states.save_snapshot(state or self.state())
        recovery = self.states.load_latest(388, 6199)
        return plan_review(recovery, context or self.context(), self.root,
                           policy or self.policy, evidence, read)

    def test_initial_without_state_uses_full_current_diff(self):
        result = self.plan(previous=False)
        self.assertEqual((result.status, result.plan.review_type, result.plan.strategy), ("READY", "initial", "full"))
        self.assertEqual(result.plan.checked_shas["head_sha"], self.head)
        self.assertTrue(result.plan.current_mr_files[0].new_lines)

    def test_one_fix_is_targeted_and_never_auto_verified(self):
        plan = self.plan().plan
        self.assertEqual(plan.strategy, "targeted")
        self.assertEqual(plan.findings[0].action, "revalidate_fix")
        self.assertEqual(plan.changed_files[0].new_path, self.path)
        self.assertTrue(plan.changed_files[0].new_lines)

    def test_multiple_findings_all_get_actions(self):
        plan = self.plan(state=self.state(findings=3)).plan
        self.assertEqual([item.action for item in plan.findings], ["revalidate_fix"] * 3)

    def test_new_path_outside_prior_scope_expands(self):
        self.write("other/New.php", "new\n")
        new_head = self.commit("outside")
        plan = self.plan(context=self.context(head=new_head, files=[(self.path, self.path), ("", "other/New.php")])).plan
        self.assertEqual(plan.strategy, "expanded")
        self.assertIn("other/New.php", plan.new_risk_areas)

    def test_new_file_inside_prior_module_is_a_new_risk_area(self):
        self.write("resources/agro/app/New.vue", "new\n")
        head = self.commit("new-component")
        plan = self.plan(context=self.context(head=head, files=[(self.path, self.path), ("", "resources/agro/app/New.vue")])).plan
        self.assertEqual(plan.strategy, "expanded")
        self.assertIn("resources/agro/app/New.vue", plan.new_risk_areas)

    def test_contract_change_expands(self):
        api = "resources/agro/app/api.ts"
        self.write(api, "export const api = 1\n")
        new_head = self.commit("api")
        policy = PolicySnapshot("missing", self.base, f"git:{self.base}", contract_paths=(api,))
        plan = self.plan(context=self.context(head=new_head, files=[(self.path, self.path), ("", api)]), policy=policy).plan
        self.assertEqual(plan.strategy, "expanded")
        self.assertIn("contract changed", " ".join(plan.reasons_for_escalation))

    def test_rename_and_delete_are_detected(self):
        self.git("checkout", "-qb", "renamed", self.old)
        self.git("mv", self.path, "resources/agro/app/Renamed.vue")
        renamed = self.commit("rename")
        plan = self.plan(context=self.context(head=renamed, files=[(self.path, "resources/agro/app/Renamed.vue")])).plan
        self.assertEqual(plan.changed_files[0].status, "R")
        self.assertEqual(plan.findings[0].action, "revalidate_fix")
        self.git("rm", "resources/agro/app/Renamed.vue")
        deleted = self.commit("delete")
        plan = plan_review(self.states.load_latest(388, 6199), self.context(head=deleted, files=[(self.path, "")]), self.root, self.policy).plan
        self.assertTrue(any(change.status == "D" for change in plan.changed_files))
        self.assertTrue(next(change for change in plan.changed_files if change.status == "D").old_lines)

    def test_rebase_with_same_tree_does_not_force_full(self):
        self.git("checkout", "-qb", "rebased", self.base)
        self.write(self.path, "bug\n")
        self.commit("rebased-reviewed")
        self.write(self.path, "fixed\n")
        rebased = self.commit("rebased-fix")
        plan = self.plan(context=self.context(head=rebased)).plan
        self.assertNotEqual(plan.strategy, "full")

    def test_force_push_with_small_delta_expands_not_full(self):
        self.git("checkout", "-qb", "rewritten", self.base)
        self.write(self.path, "fixed\n")
        rewritten = self.commit("replacement")
        plan = self.plan(context=self.context(head=rewritten)).plan
        self.assertEqual(plan.strategy, "expanded")

    def test_large_single_file_rewrite_requires_full(self):
        self.write(self.path, "\n".join(f"line {i}" for i in range(600)) + "\n")
        head = self.commit("large-rewrite")
        plan = self.plan(context=self.context(head=head)).plan
        self.assertEqual(plan.strategy, "full")

    def test_target_branch_change_expands(self):
        self.write("target.txt", "changed\n")
        target = self.commit("target-moved")
        policy = PolicySnapshot("missing", target, f"git:{target}")
        plan = self.plan(context=self.context(target=target), policy=policy).plan
        self.assertEqual(plan.strategy, "expanded")
        self.assertIn("target.txt", [item.new_path for item in plan.target_branch_changes])

    def test_observed_target_drift_does_not_change_selected_version_delta(self):
        value = self.context()
        value["current"]["target_head_sha"] = self.head
        plan = self.plan(context=value).plan
        self.assertEqual(plan.strategy, "targeted")
        self.assertEqual(plan.target_branch_changes, ())
        self.assertTrue(any("observed target" in item for item in plan.limitations))

    def test_project_rules_change_expands(self):
        self.write(".review/adapter.yaml", "version: 1\n")
        head = self.commit("policy-candidate")
        plan = self.plan(context=self.context(head=head, files=[(self.path, self.path), ("", ".review/adapter.yaml")])).plan
        self.assertEqual(plan.strategy, "expanded")
        self.assertIn(".review/adapter.yaml", plan.new_risk_areas)

    def test_declared_normative_document_change_expands(self):
        path = "docs/policy.md"
        self.write(path, "new rule\n")
        head = self.commit("normative")
        policy = PolicySnapshot("missing", self.base, f"git:{self.base}", normative_paths=(path,))
        plan = self.plan(context=self.context(head=head, files=[(self.path, self.path), ("", path)]), policy=policy).plan
        self.assertIn(path, plan.new_risk_areas)

    def test_unavailable_previous_sha_requires_full(self):
        value = self.state(head="f" * 40)
        plan = self.plan(state=value).plan
        self.assertEqual(plan.strategy, "full")
        self.assertEqual(plan.coverage_gaps, ())
        self.assertIn("previous reviewed Git object unavailable", plan.limitations)

    def test_corrupt_history_becomes_initial_full_with_limit(self):
        self.backend.notes[(388, 6199)] = []
        self.states.save_snapshot(self.state())
        self.backend.notes[(388, 6199)][0] = Note("broken", "UER-STATE/v1 bad")
        result = plan_review(self.states.load_latest(388, 6199), self.context(), self.root, self.policy)
        self.assertEqual((result.status, result.plan.review_type, result.plan.strategy), ("READY", "initial", "full"))
        self.assertTrue(result.plan.limitations)

    def test_unavailable_evidence_requires_new_check(self):
        self.git("checkout", "-qb", "evidence-unavailable", self.old)
        self.write("resources/agro/app/B.vue", "other\n")
        new_head = self.commit("independent")
        binding = EvidenceBinding("source:1", self.path, self.old, (self.path,), True, False)
        plan = self.plan(context=self.context(head=new_head, files=[(self.path, self.path), ("", "resources/agro/app/B.vue")]), evidence=(binding,)).plan
        self.assertIn("source:1", plan.stale_evidence)
        self.assertEqual(plan.findings[0].action, "require_additional_evidence")

    def test_incomplete_context_keeps_coverage_gap(self):
        plan = self.plan(context=self.context(complete=False)).plan
        self.assertEqual(plan.strategy, "full")
        self.assertTrue(plan.coverage_gaps)

    def test_inconclusive_old_verdict_requires_full(self):
        value = self.state()
        value["verdict"]["engineering"] = "Inconclusive"
        plan = self.plan(state=value).plan
        self.assertEqual(plan.strategy, "full")

    def test_critical_dependency_change_invalidates_bound_evidence(self):
        self.git("checkout", "-qb", "critical-change", self.old)
        critical = "resources/agro/app/contract.ts"
        self.write(critical, "export const value = 1\n")
        new_head = self.commit("contract-change")
        policy = PolicySnapshot("missing", self.base, f"git:{self.base}", critical_paths=(critical,))
        binding = EvidenceBinding("source:1", self.path, self.old, (self.path,), True, True)
        plan = self.plan(context=self.context(head=new_head, files=[(self.path, self.path), ("", critical)]), policy=policy, evidence=(binding,)).plan
        self.assertIn("source:1", plan.stale_evidence)

    def test_context_tree_paths_disagree_is_diagnostic(self):
        result = self.plan(context=self.context(files=[("other.php", "other.php")]))
        self.assertEqual(result.status, "DIAGNOSTIC")

    def test_plan_v1_json_contract(self):
        plan = self.plan().plan
        payload = json.loads(json.dumps(plan.to_dict()))
        schema = json.loads((Path(__file__).resolve().parents[1] / "contracts/review-plan-v1.schema.json").read_text())
        Draft202012Validator.check_schema(schema)
        self.assertEqual(list(Draft202012Validator(schema).iter_errors(payload)), [])

    def test_resolved_finding_changed_code_investigates_regression(self):
        value = self.state()
        value["findings"][0]["status"] = "resolved"
        value["verdict"]["engineering"] = "Pass"
        plan = self.plan(state=value).plan
        self.assertEqual(plan.findings[0].action, "investigate_regression")

    def test_foreign_state_identity_is_diagnostic(self):
        value = self.state()
        value["mr_iid"] = 6236
        self.states.save_snapshot(value)
        recovery = self.states.load_latest(388, 6236)
        result = plan_review(recovery, self.context(), self.root, self.policy)
        self.assertEqual(result.status, "DIAGNOSTIC")

    def test_latest_diff_version_head_mismatch_is_diagnostic(self):
        value = self.context()
        value["current"]["mr_head_sha"] = self.old
        self.assertEqual(self.plan(context=value).status, "DIAGNOSTIC")

    def test_missing_page_section_is_coverage_gap(self):
        read = ContextRead("consistent", True, {"versions": True, "diff": True})
        self.assertTrue(self.plan(read=read).plan.coverage_gaps)

    def test_unchanged_bound_evidence_can_be_preserved(self):
        self.git("checkout", "-qb", "evidence-fresh", self.old)
        self.write("resources/agro/app/B.vue", "other\n")
        new_head = self.commit("independent")
        binding = EvidenceBinding("source:1", self.path, self.old, (self.path,), True, True)
        plan = self.plan(context=self.context(head=new_head, files=[(self.path, self.path), ("", "resources/agro/app/B.vue")]), evidence=(binding,)).plan
        self.assertIn("source:1", plan.reusable_evidence)
        self.assertEqual(plan.findings[0].action, "preserve_subject_to_freshness")

    def test_inconclusive_old_conclusion_cannot_reuse_evidence(self):
        self.git("checkout", "-qb", "prior-inconclusive", self.old)
        self.write("resources/agro/app/B.vue", "other\n")
        head = self.commit("independent")
        value = self.state()
        value["verdict"]["engineering"] = "Inconclusive"
        binding = EvidenceBinding("source:1", self.path, self.old, (self.path,), True, True)
        plan = self.plan(state=value, context=self.context(head=head, files=[(self.path, self.path), ("", "resources/agro/app/B.vue")]), evidence=(binding,)).plan
        self.assertNotIn("source:1", plan.reusable_evidence)

    def test_duplicate_evidence_binding_is_diagnostic(self):
        binding = EvidenceBinding("source:1", self.path, self.old, (self.path,), True, True)
        result = self.plan(evidence=(binding, binding))
        self.assertEqual(result.status, "DIAGNOSTIC")

    def test_policy_status_change_expands(self):
        policy = PolicySnapshot("valid", self.base, f"git:{self.base}")
        plan = self.plan(policy=policy).plan
        self.assertEqual(plan.strategy, "expanded")

    def test_inconsistent_or_partial_page_is_diagnostic(self):
        read = ContextRead("inconsistent", True, {"versions": True, "commits": True, "diff": True, "discussions": True})
        self.assertEqual(self.plan(read=read).status, "DIAGNOSTIC")
        read = ContextRead("consistent", True, {"versions": True, "commits": True, "diff": True, "discussions": False})
        self.assertTrue(self.plan(read=read).plan.coverage_gaps)


if __name__ == "__main__":
    unittest.main()
