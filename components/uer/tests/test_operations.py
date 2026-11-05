"""Behavioral proof for controlled approval and discussion operations."""
import copy
import unittest

import test_hybrid_policy as hybrid
from uer_hybrid import PolicyDenied
from uer_state.repository import UnknownWriteOutcome


class OperationsTests(unittest.TestCase):
    setUp = hybrid.HybridTests.setUp
    executor = hybrid.HybridTests.executor
    _quality = hybrid.HybridTests._quality
    def approval(self):
        self.policy['actions']['approve_mr'] = 'automatic'
        state = copy.deepcopy(self.fixture.value)
        state.update(snapshot_id='clean', review_id='review-clean', iteration=2,
                     parent_snapshot_id=self.fixture.state.snapshot_id)
        state['findings'] = []
        state['verdict'] = {'engineering': 'Pass', 'reasons': ['verified'], 'unconfirmed_areas': []}
        self.fixture.repo.save_snapshot(state)
        self.gateway.quality = {**self._quality(), 'actor_id': 83, 'state': 'opened',
            'approval_ready': True, 'constraints_verified': True, 'reauthentication_required': False,
            'approved_by': [], 'draft': False, 'pipeline': {'sha': state['git_snapshot']['head_sha'], 'status': 'success'}}
        def approve(project_id, mr_iid, revision):
            self.gateway.approvals += 1
            self.gateway.quality['approved_by'] = [83]
            return {'approved_by_user_id': 83, 'head_sha': revision['head_sha']}
        self.gateway.approve_mr = approve
        return self.executor()

    def test_approval_reads_actual_result_and_repeated_call_does_not_write(self):
        executor = self.approval()
        result = executor.approve_mr(388, 6236)
        self.assertEqual(result['status'], 'EXECUTED_VERIFIED')
        self.assertEqual(executor.approve_mr(388, 6236)['status'], 'ALREADY_APPLIED')
        self.assertEqual(self.gateway.approvals, 1)

    def test_successful_post_without_actual_approval_is_inconclusive(self):
        executor = self.approval()
        self.gateway.approve_mr = lambda *args: {'approved_by_user_id': 83, 'head_sha': args[2]['head_sha']}
        with self.assertRaises(UnknownWriteOutcome): executor.approve_mr(388, 6236)

    def test_unknown_post_is_reconciled_without_duplicate_approval(self):
        executor = self.approval()
        normal = self.gateway.approve_mr
        def lost(*args):
            normal(*args)
            raise UnknownWriteOutcome('response lost')
        self.gateway.approve_mr = lost
        self.assertEqual(executor.approve_mr(388, 6236)['status'], 'EXECUTED_VERIFIED')
        self.assertEqual(executor.approve_mr(388, 6236)['status'], 'ALREADY_APPLIED')
        self.assertEqual(self.gateway.approvals, 1)

    def test_actor_sync_constraints_reauth_and_pipeline_sha_fail_closed(self):
        for field, value in [('actor_id', 99), ('approval_ready', False), ('constraints_verified', False),
                             ('reauthentication_required', True), ('state', 'closed'),
                             ('pipeline', {'sha': 'f'*40, 'status': 'success'})]:
            with self.subTest(field=field):
                self.setUp(); executor=self.approval(); self.gateway.quality[field]=value
                with self.assertRaises(PolicyDenied): executor.approve_mr(388, 6236)
                self.assertEqual(self.gateway.approvals, 0)

    def test_optional_signed_gates_allow_draft_without_pipeline_only_when_explicit(self):
        executor = self.approval()
        self.policy['approval_gates'] = {'allow_draft': True, 'require_pipeline': False}
        executor.envelope = hybrid.signed(self.policy)
        self.gateway.quality.update(draft=True, pipeline=None, required_ci=[])
        self.assertEqual(executor.approve_mr(388, 6236)['status'], 'EXECUTED_VERIFIED')

    def test_policy_revocation_between_evaluation_and_write_denies(self):
        executor = self.approval()
        calls=0
        def source():
            nonlocal calls
            calls += 1
            p=copy.deepcopy(self.policy)
            if calls > 1: p['actions']['approve_mr']='disabled'
            return hybrid.signed(p)
        executor.policy_source=source
        with self.assertRaises(PolicyDenied): executor.approve_mr(388, 6236)
        self.assertEqual(self.gateway.approvals, 0)

    def test_dry_run_exercises_gates_without_any_write(self):
        executor = self.approval(); executor.dry_run=True
        self.assertEqual(executor.approve_mr(388, 6236)['status'], 'ALLOWED')
        self.assertEqual(self.gateway.approvals, 0)

    def test_new_snapshot_between_gates_and_write_denies(self):
        executor=self.approval(); normal=self.gateway.get_approval_context
        def quality(*args):
            state=copy.deepcopy(self.fixture.repo.load_latest(388,6236).latest.value)
            state.update(snapshot_id='newer',review_id='newer-review',iteration=3,parent_snapshot_id='clean')
            self.fixture.repo.save_snapshot(state)
            return normal(*args)
        self.gateway.get_approval_context=quality
        with self.assertRaises(PolicyDenied): executor.approve_mr(388,6236)
        self.assertEqual(self.gateway.approvals,0)


class DiscussionOperationsTests(unittest.TestCase):
    def test_discussion_change_after_first_read_denies_resolution(self):
        from test_follow_up_discussion import FollowUpTests, BODY
        h, _ = FollowUpTests().fixture(); executor=h.executor()
        executor.reply_to_discussion('F-0001',388,6249,follow_up_body=BODY)
        normal=h.gateway.get_discussion; calls=0
        def read(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                h.gateway.discussions[0]['notes'].append({'id':99999,'body':'new evidence','system':False})
            return normal(*args)
        h.gateway.get_discussion=read
        with self.assertRaises(PolicyDenied): executor.resolve_discussion('F-0001',388,6249,follow_up_body=BODY)
        self.assertEqual(h.gateway.resolutions,0)

    def test_dry_resolve_does_not_write(self):
        from test_follow_up_discussion import FollowUpTests, BODY
        h,_=FollowUpTests().fixture(); executor=h.executor()
        executor.reply_to_discussion('F-0001',388,6249,follow_up_body=BODY)
        executor.dry_run=True
        self.assertEqual(executor.resolve_discussion('F-0001',388,6249,follow_up_body=BODY)['status'],'ALLOWED')
        self.assertEqual(h.gateway.resolutions,0)

class ApprovalDiscussionTests(unittest.TestCase):
    setUp = OperationsTests.setUp
    approval = OperationsTests.approval
    executor = OperationsTests.executor
    _quality = OperationsTests._quality
    def test_required_discussion_reopens_after_gate_and_blocks_write(self):
        executor=self.approval()
        state=copy.deepcopy(self.fixture.repo.load_latest(388,6236).latest.value)
        finding=copy.deepcopy(self.fixture.value['findings'][0]);finding.update(status='resolved',discussion_id='required')
        state.update(snapshot_id='clean-linked',review_id='clean-linked-review',iteration=3,parent_snapshot_id='clean',findings=[finding])
        self.fixture.repo.save_snapshot(state)
        self.gateway.source['discussions']=[{'id':'required','notes':[{'id':1,'resolvable':True,'resolved':True}]}]
        self.gateway.get_review_context=lambda *args: copy.deepcopy(self.gateway.source)
        normal=self.gateway.get_approval_context
        def read(*args):
            result=normal(*args)
            self.gateway.source['discussions'][0]['notes'][0]['resolved']=False
            return result
        self.gateway.get_approval_context=read
        with self.assertRaises(PolicyDenied):executor.approve_mr(388,6236)
        self.assertEqual(self.gateway.approvals,0)

class PolicyFailureTests(unittest.TestCase):
    def test_missing_expired_invalid_operation_and_mr_scope_never_allow_approval(self):
        for change in ('missing','expired','signature','operation','mr'):
            with self.subTest(change=change):
                f=OperationsTests();f.setUp();executor=f.approval()
                if change=='missing':executor.envelope=None
                elif change=='signature':executor.envelope['signature']='0'*64
                else:
                    policy=copy.deepcopy(f.policy)
                    if change=='expired':policy['expires_at']=1
                    if change=='operation':policy['actions']['approve_mr']='disabled'
                    if change=='mr':policy['mr_iids']=[6249]
                    executor.envelope=hybrid.signed(policy)
                with self.assertRaises(PolicyDenied):executor.approve_mr(388,6236)
                self.assertEqual(f.gateway.approvals,0)

class DiscussionVerificationTests(unittest.TestCase):
    def test_successful_put_without_readback_is_inconclusive_and_retry_reconciles(self):
        from test_follow_up_discussion import FollowUpTests, BODY
        h,_=FollowUpTests().fixture();executor=h.executor()
        executor.reply_to_discussion('F-0001',388,6249,follow_up_body=BODY)
        normal=h.gateway.get_discussion
        def read(*args):
            if h.gateway.resolutions:raise RuntimeError('API read unavailable after PUT')
            return normal(*args)
        h.gateway.get_discussion=read
        with self.assertRaises(UnknownWriteOutcome):executor.resolve_discussion('F-0001',388,6249,follow_up_body=BODY)
        h.gateway.get_discussion=normal
        self.assertEqual(executor.resolve_discussion('F-0001',388,6249,follow_up_body=BODY)['status'],'ALREADY_RESOLVED')
        self.assertEqual(h.gateway.resolutions,1)

class ApprovalEvidenceTests(unittest.TestCase):
    def test_changed_assessed_reply_blocks_approval_even_when_thread_is_resolved(self):
        h=hybrid.HybridTests();h.setUp();record=h._resolution_record()
        h.policy['actions']['approve_mr']='automatic'
        state=copy.deepcopy(h.fixture.repo.load_latest(388,6236).latest.value)
        state.update(snapshot_id='clean-after-resolution',review_id='clean-after-resolution-review',iteration=3,parent_snapshot_id='snapshot-resolution')
        for finding in state['findings']:finding['status']='resolved'
        state['verdict']={'engineering':'Pass','reasons':['verified'],'unconfirmed_areas':[]}
        h.fixture.repo.save_snapshot(state)
        for note in h.gateway.discussions[0]['notes']:note.update(resolvable=True,resolved=True)
        h.gateway.discussions[0]['notes'][1].update(body='Previous fix claim withdrawn; defect still exists',updated_at='2026-11-02T09:00:00Z')
        h.gateway.quality=h._quality()
        normal=h.gateway.get_review_context
        def context(*args):
            value=normal(*args);value['discussions']=copy.deepcopy(h.gateway.discussions);return value
        h.gateway.get_review_context=context
        with self.assertRaises(PolicyDenied):h.executor().approve_mr(388,6236)
        self.assertEqual(h.gateway.approvals,0)

class AllowedLifecycleTests(unittest.TestCase):
    def test_reply_resolve_approval_and_repeat_on_signed_allowed_synthetic_mr(self):
        from test_follow_up_discussion import FollowUpTests, BODY
        from uer_state import ReviewStateRepository, MemoryNoteBackend
        from uer_hybrid.operator_runner import build_hybrid_executor
        h,state=FollowUpTests().fixture();state=copy.deepcopy(state);state['mr_iid']=6236
        state['coverage']['limitations']=[];state['coverage']['checks_not_performed']=[]
        h.fixture.repo=ReviewStateRepository(MemoryNoteBackend());h.fixture.repo.save_snapshot(state)
        h.gateway.source['mr_iid']=6236
        h.policy['actions']['approve_mr']='automatic'
        executor=h.executor()
        self.assertEqual(executor.reply_to_discussion('F-0001',388,6236,follow_up_body=BODY)['status'],'REPLIED')
        h.gateway.discussions[0]['notes'][-1]['updated_at']='2026-11-02T09:00:00Z'
        self.assertEqual(executor.resolve_discussion('F-0001',388,6236,follow_up_body=BODY)['status'],'RESOLVED')
        normal=h.gateway.get_review_context
        def context(*args):
            result=normal(*args);result['discussions']=copy.deepcopy(h.gateway.discussions);return result
        h.gateway.get_review_context=context
        h.gateway.quality=h._quality()
        # Actual approval assembly has no discussion writer connection. Its configured
        # actor still identifies previously verified technical replies, without write rights.
        assembled=build_hybrid_executor(envelope=hybrid.signed(h.policy),verification_key=hybrid.KEY,
            project_id=388,mr_iid=6236,actor_id=83,
            read_call=lambda *args: {'content': [{'type': 'text', 'text': '{"project_id":388,"iid":6236,"references":{"full":"team/app!6236"},"web_url":"https://gitlab.example.test/team/app/-/merge_requests/6236"}'}]},
            state_write_call=lambda *args: {},publisher_write_call=lambda *args: {},approver_write_call=lambda *args: {})
        executor.identity_policy=assembled.identity_policy
        self.assertEqual(executor.approve_mr(388,6236)['status'],'EXECUTED_VERIFIED')
        self.assertEqual(executor.approve_mr(388,6236)['status'],'ALREADY_APPLIED')
        self.assertEqual((h.gateway.replies,h.gateway.resolutions,h.gateway.approvals),(1,1,1))

class ApprovalUnverifiedFindingTests(unittest.TestCase):
    def test_unverified_closed_required_finding_still_blocks_approval(self):
        f=OperationsTests();f.setUp();executor=f.approval()
        state=copy.deepcopy(f.fixture.repo.load_latest(388,6236).latest.value)
        finding=copy.deepcopy(f.fixture.value['findings'][0]);finding.update(status='resolved',evidence_level='derived')
        state.update(snapshot_id='derived-closure',review_id='derived-closure-review',iteration=3,parent_snapshot_id='clean',findings=[finding])
        f.fixture.repo.save_snapshot(state)
        with self.assertRaises(PolicyDenied):executor.approve_mr(388,6236)
        self.assertEqual(f.gateway.approvals,0)
