"""Project-directory policy identity and drift gates, using temporary Git roots."""
import copy
import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_incremental_review as incremental_fixture
import test_local_state as local_fixture
import test_hybrid_policy as hybrid
from test_publication import Writer
from uer_hybrid import HybridExecutor, PolicyDenied
from uer_incremental import EvidenceBinding, PolicySnapshot, plan_review
from uer_state import MemoryNoteBackend, ReviewStateRepository, StateError
from uer_state.project_policy import project_policy_digest, validate_project_policy, verify_project_policy
from uer_state.validation import validate_state


def manifest(root, paths=('AGENTS.md', 'AGENTS.override.md')):
    files = [{'path': path, 'sha256': hashlib.sha256((root / path).read_bytes()).hexdigest()
              if (root / path).exists() else None} for path in sorted(paths)]
    return {'source': 'project_directory', 'root': str(root), 'digest': project_policy_digest(files), 'files': files}


class ProjectPolicyStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        subprocess.run(['git', 'init', '-q', str(self.root)], check=True)
        (self.root / 'AGENTS.md').write_text('project policy\n')
        self.policy = manifest(self.root)

    def test_manifest_shape_canonical_paths_order_unique_and_digest(self):
        self.assertEqual(validate_project_policy(self.policy), self.policy)
        for change in ('digest', 'unsorted', 'duplicate', 'traversal', 'noncanonical', 'absolute', 'root', 'extra'):
            value = copy.deepcopy(self.policy)
            if change == 'digest': value['digest'] = 'f' * 64
            if change == 'unsorted': value['files'].reverse()
            if change == 'duplicate': value['files'].append(value['files'][0])
            if change == 'traversal': value['files'][0]['path'] = '../policy'
            if change == 'noncanonical': value['files'][0]['path'] = 'docs//policy'
            if change == 'absolute': value['files'][0]['path'] = '/policy'
            if change == 'root': value['root'] = 'relative'
            if change == 'extra': value['unknown'] = True
            if change != 'digest': value['digest'] = project_policy_digest(value['files'])
            with self.subTest(change=change), self.assertRaises(StateError): validate_project_policy(value)

    def test_presence_absence_content_and_symlink_drift(self):
        verify_project_policy(self.policy)
        for change in ('content', 'missing', 'appeared', 'symlink', 'parent_symlink', 'not_git_root'):
            with self.subTest(change=change):
                target = self.root / 'AGENTS.md'
                if target.is_symlink() or target.exists(): target.unlink()
                target.write_text('project policy\n')
                missing = self.root / 'AGENTS.override.md'
                if missing.exists(): missing.unlink()
                value = copy.deepcopy(self.policy)
                if change == 'content': target.write_text('new policy\n')
                if change == 'missing': target.unlink()
                if change == 'appeared': missing.write_text('override\n')
                if change == 'symlink': target.unlink(); target.symlink_to('actual'); (self.root / 'actual').write_text('project policy\n')
                if change == 'parent_symlink':
                    (self.root / 'link').symlink_to(self.root, target_is_directory=True)
                    value['files'][0]['path'] = 'link/AGENTS.md'; value['files'].sort(key=lambda item: item['path'])
                    value['digest'] = project_policy_digest(value['files'])
                if change == 'not_git_root':
                    (self.root / 'sub').mkdir(); value['root'] = str(self.root / 'sub')
                with self.assertRaises(StateError): verify_project_policy(value)

    def test_review_state_retains_manifest_and_legacy_payload_valid(self):
        from test_review_state import sample
        value = sample(); validate_state(value)
        value['project_policy'] = self.policy
        self.assertEqual(validate_state(value).value['project_policy'], self.policy)
        value['project_policy']['digest'] = 'f' * 64
        with self.assertRaises(StateError): validate_state(value)


class ProjectPolicyPlannerTests(unittest.TestCase):
    def setUp(self):
        self.fixture = incremental_fixture.IncrementalReviewTests(); self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root.resolve()
        (self.root / 'AGENTS.md').write_text('rules\n')
        self.policy = manifest(self.root)

    def plan(self, previous_policy):
        h = self.fixture; value = h.state(head=h.head)
        if previous_policy is not None: value['project_policy'] = previous_policy
        h.states.save_snapshot(value)
        return plan_review(h.states.load_latest(388, 6199), h.context(), h.root,
            PolicySnapshot('missing', h.base, 'project_directory:' + self.policy['digest'], project_policy=self.policy),
            tuple(EvidenceBinding(ref, h.path, h.head, (h.path,), True, True)
                  for ref in value['findings'][0]['evidence_refs']))

    def test_same_local_context_is_targeted_but_changed_context_invalidates_reuse(self):
        result = self.plan(self.policy)
        self.assertEqual(result.status, 'READY'); self.assertEqual(result.plan.strategy, 'targeted')
        self.assertEqual(result.plan.checked_shas['policy_context_digest'], self.policy['digest'])
        self.assertEqual(result.plan.reusable_evidence, ('source:1',))
        import json
        from jsonschema import Draft202012Validator
        schema = json.loads((Path(__file__).resolve().parents[1] / 'contracts/review-plan-v1.schema.json').read_text())
        self.assertEqual(list(Draft202012Validator(schema).iter_errors(json.loads(json.dumps(result.plan.to_dict())))), [])
        h = self.fixture; old = copy.deepcopy(self.policy)
        (self.root / 'AGENTS.md').write_text('changed rules\n'); self.policy = manifest(self.root)
        h.backend.notes.clear()
        result = self.plan(old)
        self.assertEqual(result.plan.strategy, 'expanded')
        self.assertEqual(result.plan.findings[0].action, 'reassess_applicability')
        self.assertFalse(result.plan.reusable_evidence)

    def test_target_to_local_and_local_to_target_cannot_reuse_policy_identity(self):
        result = self.plan(None)
        self.assertEqual(result.plan.strategy, 'expanded')
        self.assertEqual(result.plan.findings[0].action, 'reassess_applicability')
        h = self.fixture
        result = plan_review(h.states.load_latest(388, 6199), h.context(), h.root, h.policy)
        self.assertEqual(result.plan.strategy, 'targeted')
        h.backend.notes.clear(); self.plan(self.policy)
        result = plan_review(h.states.load_latest(388, 6199), h.context(), h.root, h.policy)
        self.assertEqual(result.plan.strategy, 'expanded')

    def test_drift_since_resolution_is_diagnostic(self):
        (self.root / 'AGENTS.md').write_text('drift\n')
        result = self.plan(self.policy)
        self.assertEqual(result.status, 'DIAGNOSTIC')


class ProjectPolicyWriteTests(ProjectPolicyStateTests):
    def test_local_writer_rechecks_before_save_and_idempotent_return(self):
        h = local_fixture.LocalWriterTests(); h.setUp(); self.addCleanup(h.doCleanups)
        from test_review_state import sample
        value = sample(); value['project_policy'] = self.policy
        h.writer.persist(value)
        (self.root / 'AGENTS.md').write_text('changed\n')
        with self.assertRaises(StateError): h.writer.persist(value)

    def hybrid(self):
        h = hybrid.HybridTests(); h.setUp()
        h.fixture.value['project_policy'] = self.policy
        h.fixture.repo = ReviewStateRepository(MemoryNoteBackend())
        h.fixture.state = h.fixture.repo.save_snapshot(h.fixture.value)
        h.fixture.writer = Writer(h.fixture.repo)
        e = HybridExecutor(None, None, h.gateway, h.fixture.repo, h.fixture.writer, h.identity, mode='interactive')
        return h, e

    def test_preview_and_execution_bind_policy_digest_with_same_git_revision(self):
        h, e = self.hybrid(); plan = h.plan()
        preview = e.prepare_batch(388, 6236, [{'action': 'publish', 'plan': plan,
                              'selected': [plan['items'][0]['fingerprint']]}])
        (self.root / 'AGENTS.md').write_text('changed\n')
        with self.assertRaises(PolicyDenied): e.execute_batch(preview, review_authorized=True)
        self.assertEqual(h.gateway.posts, 0)

    def test_final_callback_cannot_bypass_local_policy_for_publication(self):
        h, e = self.hybrid(); plan = h.plan()
        preview = e.prepare_batch(388, 6236, [{'action': 'publish', 'plan': plan,
                              'selected': [plan['items'][0]['fingerprint']]}])
        h.fixture.writer.after_persist = lambda: (self.root / 'AGENTS.md').write_text('changed\n')
        result = e.execute_batch(preview, review_authorized=True)
        self.assertEqual(result[0][0]['status'], 'FAILED')
        self.assertEqual(h.gateway.posts, 0)

    def test_standalone_publisher_rechecks_after_recording_attempt(self):
        from uer_publication import ControlledPublisher
        h, _ = self.hybrid(); plan = h.plan()
        publisher = ControlledPublisher(h.gateway, h.fixture.repo, h.fixture.writer, h.identity, h.fixture.approval)
        h.fixture.approval.allowed = True
        h.fixture.writer.after_persist = lambda: (self.root / 'AGENTS.md').write_text('changed\n')
        result = publisher.publish(plan, selected_fingerprints=(plan['items'][0]['fingerprint'],),
            approval_reference='approval-1', action='publish_inline_discussions')
        self.assertEqual(result[0]['status'], 'FAILED')
        self.assertEqual(h.gateway.posts, 0)
        self.assertIn('project policy', result[0]['reason'])

    def test_standalone_publisher_rejects_drift_before_any_save(self):
        from uer_publication import ControlledPublisher, PublicationError
        h, _ = self.hybrid(); plan = h.plan()
        publisher = ControlledPublisher(h.gateway, h.fixture.repo, h.fixture.writer, h.identity, h.fixture.approval)
        h.fixture.approval.allowed = True
        (self.root / 'AGENTS.override.md').write_text('new override\n')
        with self.assertRaises(PublicationError):
            publisher.publish(plan, selected_fingerprints=(plan['items'][0]['fingerprint'],),
                approval_reference='approval-1', action='publish_inline_discussions')
        self.assertEqual(len(h.fixture.repo.list_history(388, 6236).history), 1)
        self.assertEqual(h.gateway.posts, 0)

    def test_reply_final_callback_drift_prevents_post(self):
        import test_follow_up_discussion as follow_up
        h, value = follow_up.FollowUpTests().fixture()
        value['project_policy'] = self.policy
        h.fixture.repo = ReviewStateRepository(MemoryNoteBackend()); h.fixture.repo.save_snapshot(value)
        e = h.executor()
        e.before_operation_write = lambda: (self.root / 'AGENTS.md').write_text('changed\n')
        with self.assertRaises(PolicyDenied):
            e.reply_to_discussion('F-0001', 388, 6249, follow_up_body=follow_up.BODY)
        self.assertEqual(h.gateway.replies, 0)

    def test_approval_final_callback_drift_prevents_post(self):
        h, _ = self.hybrid()
        h.policy['actions']['approve_mr'] = 'automatic'
        clean = copy.deepcopy(h.fixture.value)
        clean.update(snapshot_id='clean', review_id='clean', iteration=2,
                     parent_snapshot_id=h.fixture.state.snapshot_id)
        clean['findings'] = []
        clean['verdict'] = {'engineering': 'Pass', 'reasons': ['verified'], 'unconfirmed_areas': []}
        h.fixture.repo.save_snapshot(clean); h.gateway.quality = h._quality()
        e = h.executor()
        e.before_operation_write = lambda: (self.root / 'AGENTS.md').write_text('changed\n')
        with self.assertRaises(PolicyDenied): e.approve_mr(388, 6236)
        self.assertEqual(h.gateway.approvals, 0)


class ProjectPolicyResolutionTests(unittest.TestCase):
    def setUp(self):
        import test_finding_resolution as resolution_fixture
        self.fixture = resolution_fixture.FindingResolutionTests(); self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        h = self.fixture
        self.policy = manifest(h.f.root.resolve())
        from uer_incremental import plan_review
        h.plan = plan_review(h.recovery, h.context, h.f.root,
            PolicySnapshot('missing', h.f.base, 'project_directory:' + self.policy['digest'],
                           project_policy=self.policy), read=h.read)

    def test_assessment_digest_required_and_retained_in_record(self):
        h = self.fixture
        with self.assertRaises(StateError): h.proposal()
        record = h.proposal(technical=h.technical(policy_context_digest=self.policy['digest']))
        self.assertEqual(record['git_snapshot']['policy_context_digest'], self.policy['digest'])
        with self.assertRaises(StateError):
            h.proposal(technical=h.technical(policy_context_digest='f' * 64))
