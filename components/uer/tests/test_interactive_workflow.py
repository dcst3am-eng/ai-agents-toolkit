"""Interactive consent scopes share the autonomous executor's technical gates."""
import copy
import unittest

import test_hybrid_policy as hybrid
import test_operations as operations_fixture
import test_follow_up_discussion as follow_up_fixture
from test_follow_up_discussion import BODY
from uer_hybrid import HybridExecutor, PolicyDenied
from uer_hybrid.operator_runner import build_executor
from uer_state import MemoryNoteBackend, ReviewStateRepository
from uer_state.gitlab import IdentityPolicy


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        self.h = hybrid.HybridTests(); self.h.setUp()
        self.e = self.interactive(self.h)

    @staticmethod
    def interactive(h, **kwargs):
        return HybridExecutor(None, None, h.gateway, h.fixture.repo, h.fixture.writer,
                              h.identity, mode='interactive', **kwargs)

    def publication(self, selected=None):
        plan = self.h.plan()
        return {'action': 'publish', 'plan': plan,
                'selected': selected or [plan['items'][0]['fingerprint']]}

    def prepare(self, *operations):
        return self.e.prepare_batch(388, 6236, list(operations))

    def test_no_hmac_default_and_no_confirmation_no_public_write(self):
        preview = self.prepare(self.publication())
        self.assertEqual(self.e.mode, 'interactive')
        self.assertEqual(preview['checks'][0]['status'], 'ALLOWED')
        self.assertEqual((self.h.gateway.posts, len(self.h.fixture.repo.list_history(388, 6236).history)), (0, 1))
        with self.assertRaises(PolicyDenied): self.e.execute_batch(preview)
        with self.assertRaises(PolicyDenied): self.e.publish(self.h.plan(), selected=(preview['operations'][0]['selected'][0],))
        result = self.e.execute_batch(preview, user_confirmed=True)
        self.assertEqual(result[0][0]['status'], 'PUBLISHED')
        with self.assertRaises(PolicyDenied): self.e.execute_batch(preview, user_confirmed=True)
        self.assertEqual(self.h.gateway.posts, 1)

    def test_changed_preview_revision_target_actor_or_state_requires_new_confirmation(self):
        for change in ('payload', 'head', 'target', 'target_head', 'actor', 'state'):
            with self.subTest(change=change):
                self.setUp(); preview = self.prepare(self.publication())
                if change == 'payload': preview['operations'][0]['plan']['items'][0]['body'] += ' changed'
                if change == 'head': self.h.gateway.source['current']['mr_head_sha'] = 'f'*40
                if change == 'target': self.h.gateway.source['target_branch'] = 'different-target'
                if change == 'target_head': self.h.gateway.source['current']['target_head_sha'] = 'f'*40
                if change == 'actor': self.h.gateway.get_current_user = lambda: {'id': 99, 'state': 'active', 'locked': False}
                if change == 'state':
                    state = copy.deepcopy(self.h.fixture.value)
                    state.update(snapshot_id='other', review_id='other-review', iteration=2,
                                 parent_snapshot_id=self.h.fixture.state.snapshot_id)
                    self.h.fixture.repo.save_snapshot(state)
                if change == 'target_head':
                    with self.assertRaisesRegex(PolicyDenied, 'target_branch_head_sha'):
                        self.e.execute_batch(preview, user_confirmed=True)
                else:
                    with self.assertRaises(PolicyDenied): self.e.execute_batch(preview, user_confirmed=True)
                self.assertEqual(self.h.gateway.posts, 0)

    def test_generic_policy_missing_is_valid_but_invalid_fails_closed(self):
        for status in ('missing', 'invalid', 'unavailable', 'incompatible'):
            with self.subTest(status=status):
                self.setUp()
                self.h.fixture.value['reviewer']['policy_status'] = status
                self.h.fixture.repo = ReviewStateRepository(MemoryNoteBackend())
                self.h.fixture.state = self.h.fixture.repo.save_snapshot(self.h.fixture.value)
                from test_publication import Writer
                self.h.fixture.writer = Writer(self.h.fixture.repo); self.e = self.interactive(self.h)
                if status == 'missing':
                    self.assertEqual(self.e.execute_batch(self.prepare(self.publication()), user_confirmed=True)[0][0]['status'], 'PUBLISHED')
                else:
                    with self.assertRaises(PolicyDenied): self.prepare(self.publication())

    def test_unknown_prior_policy_or_supplied_envelope_never_becomes_interactive_permission(self):
        for scope in ('applicable', 'unknown'):
            with self.assertRaises(PolicyDenied): self.interactive(self.h, prior_policy_scope=scope)
        with self.assertRaises(PolicyDenied):
            HybridExecutor(self.h.authority, hybrid.signed(self.h.policy), self.h.gateway,
                           self.h.fixture.repo, self.h.fixture.writer, self.h.identity, mode='interactive')
        self.h.policy['actions']['publish_required_finding'] = 'disabled'
        with self.assertRaises(PolicyDenied): self.h.executor().publish(self.h.plan(), selected=(self.h.plan()['items'][0]['fingerprint'],))
        self.assertEqual(self.h.executor().mode, 'autonomous')
        with self.assertRaises(PolicyDenied): self.h.executor().prepare_batch(388, 6236, [self.publication()])

    def test_unknown_post_recovery_and_duplicate_reuse_existing_publisher(self):
        operation = self.publication(); self.h.gateway.unknown = True
        result = self.e.execute_batch(self.prepare(operation), user_confirmed=True)
        self.assertEqual(result[0][0]['status'], 'UNKNOWN_POST_OUTCOME')
        self.h.gateway.unknown = False
        self.assertEqual(self.e.execute_batch(self.prepare(operation), user_confirmed=True)[0][0]['status'], 'RECOVERED')
        self.assertEqual(self.e.execute_batch(self.prepare(operation), user_confirmed=True)[0][0]['status'], 'ALREADY_PUBLISHED')
        self.assertEqual(self.h.gateway.posts, 1)

    def test_partial_batch_publication_recovers_without_reposting(self):
        plan = self.h.fixture.plan([self.h.fixture.proposal(), self.h.fixture.proposal('F-0002', line=3)])
        operation = {'action': 'publish', 'plan': plan, 'selected': [item['fingerprint'] for item in plan['items']]}
        self.h.gateway.fail_second = True
        result = self.e.execute_batch(self.prepare(operation), user_confirmed=True)[0]
        self.assertEqual([item['status'] for item in result], ['PUBLISHED', 'UNKNOWN_POST_OUTCOME'])
        self.assertEqual(self.h.gateway.posts, 2)
        retry = self.e.execute_batch(self.prepare(operation), user_confirmed=True)[0]
        self.assertEqual([item['status'] for item in retry], ['ALREADY_PUBLISHED', 'UNKNOWN_POST_OUTCOME'])
        self.assertEqual(self.h.gateway.posts, 2)

    def test_stale_state_is_blocked_in_preview(self):
        operation = self.publication()
        self.h.gateway.source['current']['mr_head_sha'] = 'f'*40
        with self.assertRaises(PolicyDenied): self.prepare(operation)
        self.assertEqual(self.h.gateway.posts, 0)

    def test_target_tip_drift_requires_fresh_state_and_plan_with_original_start(self):
        operation = self.publication()
        preview = self.prepare(operation)
        fixture = self.h.fixture
        self.h.gateway.source['current']['target_head_sha'] = 'f' * 40
        with self.assertRaisesRegex(PolicyDenied, 'target_branch_head_sha'):
            self.e.execute_batch(preview, review_authorized=True)
        with self.assertRaisesRegex(PolicyDenied, 'target_branch_head_sha'):
            self.prepare(operation)
        self.assertEqual(self.h.gateway.posts, 0)

        state = copy.deepcopy(fixture.value)
        state.update(snapshot_id='revalidated-target', review_id='revalidated-target', iteration=2,
                     parent_snapshot_id=fixture.state.snapshot_id)
        state['git_snapshot']['target_branch_head_sha'] = 'f' * 40
        reviewed = fixture.repo.validate_snapshot(state)
        context = self.h.gateway.get_review_context(*reviewed.mr)
        patches = fixture.planner.read_patches(self.h.gateway, reviewed, context)
        plan = fixture.planner.plan(reviewed, context, patches, [fixture.proposal()])
        self.assertEqual(plan['git_snapshot']['start_sha'], state['git_snapshot']['policy_revision'])
        self.assertEqual(plan['git_snapshot']['head_sha'], preview['revision']['head_sha'])
        self.assertNotEqual(plan['plan_digest'], operation['plan']['plan_digest'])
        fresh = self.prepare({'action': 'save_review_state', 'state': state},
                             {'action': 'publish', 'plan': plan, 'selected': [plan['items'][0]['fingerprint']]})
        result = self.e.execute_batch(fresh, review_authorized=True)
        self.assertEqual(result[1][0]['status'], 'PUBLISHED')
        self.assertEqual(self.h.gateway.posts, 1)

    def test_state_save_then_publication_preview_has_no_write(self):
        state = copy.deepcopy(self.h.fixture.value)
        state.update(snapshot_id='new-review', review_id='new-review-id', iteration=2,
                     parent_snapshot_id=self.h.fixture.state.snapshot_id)
        from uer_publication import PublicationPlanner
        from test_publication import PATCH
        plan = PublicationPlanner().plan(self.h.fixture.repo.validate_snapshot(state), self.h.gateway.source,
            {('resources/agro/app/A.vue', 'resources/agro/app/A.vue'): PATCH}, [self.h.fixture.proposal()])
        preview = self.prepare({'action': 'save_review_state', 'state': state},
                               {'action': 'publish', 'plan': plan, 'selected': [plan['items'][0]['fingerprint']]})
        self.assertEqual(len(self.h.fixture.repo.list_history(388, 6236).history), 1)
        self.assertEqual(preview['checks'][1]['status'], 'CONDITIONAL')
        self.assertEqual(self.e.execute_batch(preview, user_confirmed=True)[1][0]['status'], 'PUBLISHED')


class ReviewRequestTests(unittest.TestCase):
    setUp = InteractiveTests.setUp
    interactive = staticmethod(InteractiveTests.interactive)
    publication = InteractiveTests.publication
    prepare = InteractiveTests.prepare

    def test_review_request_publishes_canonical_comment_once_without_batch_confirmation(self):
        operation = self.publication()
        preview = self.prepare(operation)
        self.assertEqual(self.h.gateway.posts, 0)
        result = self.e.execute_batch(preview, review_authorized=True)
        self.assertEqual(result[0][0]['status'], 'PUBLISHED')
        body = self.h.gateway.discussions[0]['notes'][0]['body']
        self.assertIn('**Фактически:**', body)
        self.assertIn('**Критерии приёмки / Re-Review**', body)
        self.assertIn('<!-- UER-PUB/v1:', body)
        repeated = self.e.execute_batch(self.prepare(operation), review_authorized=True)
        self.assertEqual(repeated[0][0]['status'], 'ALREADY_PUBLISHED')
        self.assertEqual(self.h.gateway.posts, 1)

    def test_review_request_can_save_state_before_publishing(self):
        state = copy.deepcopy(self.h.fixture.value)
        state.update(snapshot_id='requested-review', review_id='requested-review', iteration=2,
                     parent_snapshot_id=self.h.fixture.state.snapshot_id)
        from uer_publication import PublicationPlanner
        from test_publication import PATCH
        plan = PublicationPlanner().plan(self.h.fixture.repo.validate_snapshot(state), self.h.gateway.source,
            {('resources/agro/app/A.vue', 'resources/agro/app/A.vue'): PATCH}, [self.h.fixture.proposal()])
        preview = self.prepare({'action': 'save_review_state', 'state': state},
                               {'action': 'publish', 'plan': plan, 'selected': [plan['items'][0]['fingerprint']]})
        result = self.e.execute_batch(preview, review_authorized=True)
        self.assertEqual(result[1][0]['status'], 'PUBLISHED')
        self.assertIn('requested-review', [s.value['snapshot_id'] for s in self.h.fixture.repo.list_history(388, 6236).history])

    def test_review_request_still_rejects_changed_revision_and_nonboolean_authorization(self):
        for value in (False, 1, 'true', None):
            with self.subTest(value=value):
                preview = self.prepare(self.publication())
                with self.assertRaises(PolicyDenied): self.e.execute_batch(preview, review_authorized=value)
        preview = self.prepare(self.publication())
        self.h.gateway.source['current']['mr_head_sha'] = 'f' * 40
        with self.assertRaises(PolicyDenied): self.e.execute_batch(preview, review_authorized=True)
        self.assertEqual(self.h.gateway.posts, 0)

    def test_review_request_cannot_reply_resolve_or_approve(self):
        h, _ = follow_up_fixture.FollowUpTests().fixture()
        e = self.interactive(h)
        reply = {'action': 'reply_to_discussion', 'finding_id': 'F-0001', 'body': BODY}
        resolve = {'action': 'resolve_discussion', 'finding_id': 'F-0001', 'body': BODY}
        for operations in ([reply], [reply, resolve]):
            preview = e.prepare_batch(388, 6249, operations)
            with self.assertRaises(PolicyDenied): e.execute_batch(preview, review_authorized=True)
        self.assertEqual((h.gateway.replies, h.gateway.resolutions), (0, 0))
        h = operations_fixture.OperationsTests(); h.setUp(); h.approval()
        e = self.interactive(h)
        preview = e.prepare_batch(388, 6236, [{'action': 'approve_mr'}])
        with self.assertRaises(PolicyDenied): e.execute_batch(preview, review_authorized=True)
        self.assertEqual(h.gateway.approvals, 0)


class ExplicitP3PublicationTests(unittest.TestCase):
    setUp = InteractiveTests.setUp
    interactive = staticmethod(InteractiveTests.interactive)
    publication = InteractiveTests.publication
    prepare = InteractiveTests.prepare

    def p3_publication(self, *, severity='P3', disposition='Recommended'):
        fixture = self.h.fixture
        fixture.value['findings'][0].update(severity=severity, disposition=disposition)
        fixture.repo = ReviewStateRepository(MemoryNoteBackend())
        fixture.state = fixture.repo.save_snapshot(fixture.value)
        from test_publication import Writer
        fixture.writer = Writer(fixture.repo)
        self.e = self.interactive(self.h)
        return {**self.publication(), 'action': 'publish_p3'}

    def test_p3_requires_exact_authorization_and_publication_is_idempotent(self):
        operation = self.p3_publication()
        preview = self.prepare(operation)
        self.assertEqual(preview['checks'][0]['result'][0]['status'], 'ALLOWED')
        self.assertEqual([item['finding_id'] for item in preview['payloads'][0]['comments']], ['F-0001'])
        with self.assertRaises(PolicyDenied):
            self.e.execute_batch(preview, review_authorized=True)
        with self.assertRaises(PolicyDenied):
            self.e.execute_batch(preview, user_confirmed=1)
        changed = copy.deepcopy(preview)
        changed['operations'][0]['selected'] = []
        with self.assertRaises(PolicyDenied):
            self.e.execute_batch(changed, user_confirmed=True)
        self.assertEqual(self.h.gateway.posts, 0)
        result = self.e.execute_batch(preview['batch_id'], user_confirmed=True)
        self.assertEqual(result[0][0]['status'], 'PUBLISHED')
        repeated = self.e.execute_batch(self.prepare(operation), user_confirmed=True)
        self.assertEqual(repeated[0][0]['status'], 'ALREADY_PUBLISHED')
        self.assertEqual(self.h.gateway.posts, 1)

    def test_ordinary_review_cannot_authorize_p3_in_a_state_batch(self):
        operation = self.p3_publication()
        state = copy.deepcopy(self.h.fixture.value)
        state.update(snapshot_id='follow-up-with-p3', review_id='follow-up-with-p3', iteration=2,
                     parent_snapshot_id=self.h.fixture.state.snapshot_id)
        preview = self.prepare({'action': 'save_review_state', 'state': state}, operation)
        with self.assertRaises(PolicyDenied):
            self.e.execute_batch(preview, review_authorized=True)
        self.assertEqual(len(self.h.fixture.repo.list_history(388, 6236).history), 1)
        self.assertEqual(self.h.gateway.posts, 0)

    def test_ordinary_and_autonomous_publication_keep_p3_restriction(self):
        operation = self.p3_publication()
        with self.assertRaisesRegex(PolicyDenied, 'anti-noise'):
            self.prepare({**operation, 'action': 'publish'})
        self.h.policy['actions']['publish_recommendation'] = 'automatic'
        autonomous = self.h.executor()
        with self.assertRaisesRegex(PolicyDenied, 'anti-noise'):
            autonomous.publish(operation['plan'], selected=tuple(operation['selected']))
        with self.assertRaises(PolicyDenied):
            autonomous.prepare_batch(388, 6236, [operation])
        self.assertEqual(self.h.gateway.posts, 0)

    def test_explicit_p3_operation_rejects_other_severities_and_opportunities(self):
        for severity, disposition in (('P2', 'Recommended'), ('P3', 'Opportunity'), ('P3', 'Required Fix')):
            with self.subTest(severity=severity, disposition=disposition):
                operation = self.p3_publication(severity=severity, disposition=disposition)
                with self.assertRaisesRegex(PolicyDenied, 'P3 recommendations'):
                    self.prepare(operation)
        self.assertEqual(self.h.gateway.posts, 0)

    def test_explicit_p3_publishes_only_the_selected_fingerprint(self):
        fixture = self.h.fixture
        fixture.value['findings'][1].update(severity='P3', disposition='Recommended')
        self.p3_publication()
        plan = fixture.plan([fixture.proposal(), fixture.proposal('F-0002', line=3)])
        selected = next(item['fingerprint'] for item in plan['items'] if item['finding_id'] == 'F-0002')
        operation = {'action': 'publish_p3', 'plan': plan, 'selected': [selected]}
        preview = self.prepare(operation)
        self.assertEqual([item['finding_id'] for item in preview['payloads'][0]['comments']], ['F-0002'])
        results = self.e.execute_batch(preview, user_confirmed=True)[0]
        self.assertEqual([(item['finding_id'], item['status']) for item in results],
                         [('F-0001', 'SKIPPED'), ('F-0002', 'PUBLISHED')])
        self.assertEqual(self.h.gateway.posts, 1)


class InteractiveLifecycleTests(unittest.TestCase):
    def test_fixed_verified_reply_and_resolve_one_confirmed_batch(self):
        h, _ = follow_up_fixture.FollowUpTests().fixture(); e = InteractiveTests.interactive(h)
        operations = [{'action': action, 'finding_id': 'F-0001', 'body': BODY}
                      for action in ('reply_to_discussion', 'resolve_discussion')]
        preview = e.prepare_batch(388, 6249, operations)
        self.assertEqual([check['status'] for check in preview['checks']], ['ALLOWED', 'CONDITIONAL'])
        self.assertEqual((h.gateway.replies, h.gateway.resolutions), (0, 0))
        self.assertEqual([item['status'] for item in e.execute_batch(preview, user_confirmed=True)], ['REPLIED', 'RESOLVED'])
        self.assertEqual((h.gateway.replies, h.gateway.resolutions), (1, 1))

    def approval(self):
        h = operations_fixture.OperationsTests(); h.setUp(); h.approval()
        return h, InteractiveTests.interactive(h)

    def test_approval_is_a_separate_singleton_and_reads_back_actual_sha(self):
        h, e = self.approval()
        with self.assertRaises(PolicyDenied): e.prepare_batch(388, 6236, [{'action': 'approve_mr'}, {'action': 'approve_mr'}])
        preview = e.prepare_batch(388, 6236, [{'action': 'approve_mr'}])
        self.assertEqual(h.gateway.approvals, 0)
        with self.assertRaises(PolicyDenied): e.execute_batch(preview)
        result = e.execute_batch(preview, user_confirmed=True)[0]
        self.assertEqual(result['status'], 'EXECUTED_VERIFIED')
        self.assertEqual(result['head_sha'], h.gateway.source['current']['mr_head_sha'])
        self.assertEqual(h.gateway.approvals, 1)

    def test_current_sha_incomplete_gates_draft_and_pipeline_remain_required(self):
        for field, value in [('draft', True), ('pipeline', None), ('constraints_verified', False)]:
            with self.subTest(field=field):
                h, e = self.approval(); h.gateway.quality[field] = value
                with self.assertRaises(PolicyDenied): e.prepare_batch(388, 6236, [{'action': 'approve_mr'}])
                self.assertEqual(h.gateway.approvals, 0)
        h, e = self.approval(); preview = e.prepare_batch(388, 6236, [{'action': 'approve_mr'}])
        h.gateway.source['current']['mr_head_sha'] = 'f'*40
        with self.assertRaises(PolicyDenied): e.execute_batch(preview, user_confirmed=True)
        self.assertEqual(h.gateway.approvals, 0)


    def branch_bound_approval(self):
        h, e = self.approval()
        state = copy.deepcopy(h.fixture.repo.load_latest(388, 6236).latest.value)
        state.update(snapshot_id='branch-bound', review_id='review-branch-bound', iteration=3,
                     parent_snapshot_id='clean')
        state['git_snapshot']['target_branch'] = h.gateway.source['target_branch']
        h.fixture.repo.save_snapshot(state)
        return h, e, state

    def test_approval_allows_target_tip_advance_before_and_after_preview(self):
        h, e, state = self.branch_bound_approval()
        expected_branch = state['git_snapshot']['target_branch']

        def advance_tip(tip):
            h.gateway.source['current']['target_head_sha'] = tip
            h.gateway.quality['target_branch_head_sha'] = tip

        approve = h.gateway.approve_mr

        def post(project_id, mr_iid, revision, *, expected_target_branch):
            self.assertEqual(expected_target_branch, expected_branch)
            self.assertEqual(revision['head_sha'], state['git_snapshot']['head_sha'])
            result = approve(project_id, mr_iid, revision)
            advance_tip('8' * 40)
            return result

        h.gateway.approve_mr = post
        h.gateway.get_approval_context = lambda *_args, **_kwargs: copy.deepcopy(h.gateway.quality)
        advance_tip('6' * 40)
        preview = e.prepare_batch(388, 6236, [{'action': 'approve_mr'}])
        self.assertEqual(preview['revision']['target_branch_head_sha'], '6' * 40)
        advance_tip('7' * 40)

        result = e.execute_batch(preview, user_confirmed=True)[0]

        self.assertEqual(result['status'], 'EXECUTED_VERIFIED')
        self.assertEqual(h.gateway.approvals, 1)
        self.assertEqual(h.fixture.repo.load_latest(388, 6236).latest.value, state)

    def test_approval_rejects_retarget_even_with_the_same_diff(self):
        for before_preview in (True, False):
            with self.subTest(before_preview=before_preview):
                h, e, _ = self.branch_bound_approval()
                operation = [{'action': 'approve_mr'}]
                h.gateway.get_approval_context = lambda *_args, **_kwargs: copy.deepcopy(h.gateway.quality)
                if not before_preview:
                    preview = e.prepare_batch(388, 6236, operation)
                h.gateway.source['target_branch'] = 'another-target'
                h.gateway.quality['target_branch'] = 'another-target'
                with self.assertRaises(PolicyDenied):
                    if before_preview:
                        e.prepare_batch(388, 6236, operation)
                    else:
                        e.execute_batch(preview, user_confirmed=True)
                self.assertEqual(h.gateway.approvals, 0)


    def test_branch_bound_approval_still_rejects_new_diff_coordinates(self):
        for location, key, value in (
            ('current', 'mr_head_sha', '9' * 40),
            ('diff_version', 'base_sha', '9' * 40),
            ('diff_version', 'target_sha', '9' * 40),
            ('diff_version', 'id', 99),
        ):
            with self.subTest(key=key):
                h, e, _ = self.branch_bound_approval()
                h.gateway.get_approval_context = lambda *_args, **_kwargs: copy.deepcopy(h.gateway.quality)
                preview = e.prepare_batch(388, 6236, [{'action': 'approve_mr'}])
                h.gateway.source['current']['target_head_sha'] = '8' * 40
                h.gateway.quality['target_branch_head_sha'] = '8' * 40
                h.gateway.source[location][key] = value
                with self.assertRaises(PolicyDenied):
                    e.execute_batch(preview, user_confirmed=True)
                self.assertEqual(h.gateway.approvals, 0)

    def test_legacy_state_still_rejects_target_tip_drift(self):
        h, e = self.approval()
        h.gateway.source['current']['target_head_sha'] = '6' * 40
        h.gateway.quality['target_branch_head_sha'] = '6' * 40
        with self.assertRaises(PolicyDenied):
            e.prepare_batch(388, 6236, [{'action': 'approve_mr'}])
        self.assertEqual(h.gateway.approvals, 0)

    def test_cannot_save_a_target_branch_different_from_the_mr(self):
        h, e = self.approval()
        state = copy.deepcopy(h.fixture.repo.load_latest(388, 6236).latest.value)
        state.update(snapshot_id='foreign-target', review_id='foreign-target', iteration=3,
                     parent_snapshot_id='clean')
        state['git_snapshot']['target_branch'] = 'another-target'
        with self.assertRaises(PolicyDenied):
            e.prepare_batch(388, 6236, [{'action': 'save_review_state', 'state': state}])
        self.assertEqual(h.fixture.repo.load_latest(388, 6236).latest.snapshot_id, 'clean')


class InteractiveFactoryTests(unittest.TestCase):
    def test_default_factory_uses_single_mcp_and_actual_actor_without_hmac(self):
        from datetime import datetime, timezone
        h = hybrid.HybridTests(); h.setUp()
        calls = []
        def mcp(name, args):
            calls.append(name)
            if name == 'get_mr_details':
                import json
                return {'content': [{'type': 'text', 'text': json.dumps({'project_id': 388, 'iid': 6236,
                    'references': {'full': 'team/app!6236'},
                    'web_url': 'https://gitlab.example.test/team/app/-/merge_requests/6236'})}]}
            if name == 'get_gitlab_write_context':
                import json
                return {'content': [{'type': 'text', 'text': json.dumps({'source': 'gitlab-api', 'checked_at': datetime.now(timezone.utc).isoformat(),
                        'project_id': 388, 'mr_iid': 6236, 'user': h.gateway.get_current_user(),
                        'membership': h.gateway.get_project_membership(388, 83),
                        'revision': h.gateway.get_mr_snapshot(388, 6236)})}]}
            raise AssertionError(name)
        executor = build_executor(project_id=388, mr_iid=6236, mcp_call=mcp)
        self.assertEqual(executor.mode, 'interactive')
        self.assertIsNone(executor.authority)
        self.assertEqual(executor.identity_policy.state_writer_ids, {83})
        self.assertTrue(calls)
        with self.assertRaises(PolicyDenied): build_executor(project_id=388, mr_iid=6236, mcp_call=mcp, mode='unknown')


    def test_gateway_binds_the_branch_when_accepting_a_new_target_tip(self):
        import json
        from datetime import datetime, timezone
        from uer_state.mcp_gateway import GitLabMcpGateway, McpTrustedContext
        from uer_state.repository import UnknownWriteOutcome

        h = hybrid.HybridTests(); h.setUp()
        expected = h.gateway.get_mr_snapshot(388, 6236)
        expected = {key: value for key, value in expected.items() if key not in ('project_id', 'mr_iid')}
        context = {'source': 'gitlab-api', 'project_id': 388, 'mr_iid': 6236,
                   'target_branch': 'master', 'user': {'id': 83}, 'membership': {},
                   'revision': {**expected, 'target_branch_head_sha': '9' * 40}}
        writes = []
        reads = []

        def response(value):
            return {'content': [{'type': 'text', 'text': json.dumps(value)}]}

        def read(name, args):
            if name == 'get_gitlab_write_context':
                return response({**context, 'checked_at': datetime.now(timezone.utc).isoformat()})
            if name == 'get_mr_approval_context':
                reads.append(args)
                return response({'target_branch': 'master'})
            self.fail(f'unexpected read: {name}')

        def write(name, args):
            writes.append((name, args))
            return response({'approved_by_user_id': 83, 'head_sha': expected['head_sha']})

        trust = McpTrustedContext(read, 388, 6236, allowed_operations=frozenset({'mr_approver'}))
        gateway = GitLabMcpGateway(read, write_call=write, trusted_context=trust)
        gateway.get_approval_context(388, 6236, expected_target_branch='master')
        with self.assertRaises(UnknownWriteOutcome):
            gateway.approve_mr(388, 6236, expected)
        gateway.approve_mr(388, 6236, expected, expected_target_branch='master')
        context['target_branch'] = 'another-target'
        with self.assertRaises(UnknownWriteOutcome):
            gateway.approve_mr(388, 6236, expected, expected_target_branch='master')

        identity = {'projectId': '388', 'mrIid': 6236, 'expectedTargetBranch': 'master'}
        self.assertEqual(reads, [identity])
        self.assertEqual(writes, [('approve_mr_revision_checked', {
            **identity, 'expectedRevision': expected, 'confirm': True,
        })])


class ConnectedInteractiveTests(unittest.TestCase):
    def test_one_real_stdio_session_prepares_and_publishes_with_state_readback(self):
        import sys
        from pathlib import Path
        from uer_hybrid.operator_runner import connected_interactive_executor
        command = [sys.executable, '-u', str(Path(__file__).parent / 'fixtures/interactive_mcp_server.py')]
        h = hybrid.HybridTests(); h.setUp(); plan = h.plan()
        operation = {'action': 'publish', 'plan': plan, 'selected': [plan['items'][0]['fingerprint']]}
        import tempfile
        with tempfile.TemporaryDirectory() as directory, connected_interactive_executor(
                command=command, project_id=388, mr_iid=6236, state_root=Path(directory)) as executor:
            preview = executor.prepare_batch(388, 6236, [operation])
            self.assertEqual(len(executor.repository.list_history(388, 6236).history), 1)
            with self.assertRaises(PolicyDenied): executor.execute_batch(preview)
            self.assertEqual(executor.execute_batch(preview, user_confirmed=True)[0][0]['status'], 'PUBLISHED')
            self.assertEqual(len(executor.repository.list_history(388, 6236).history), 3)
            self.assertEqual(executor.execute_batch(executor.prepare_batch(388, 6236, [operation]), user_confirmed=True)[0][0]['status'], 'ALREADY_PUBLISHED')


class InteractiveBoundaryTests(unittest.TestCase):
    setUp = InteractiveTests.setUp
    interactive = staticmethod(InteractiveTests.interactive)
    publication = InteractiveTests.publication
    prepare = InteractiveTests.prepare
    def test_signed_policy_injected_after_preview_blocks_without_fallback(self):
        preview = self.prepare(self.publication())
        self.e.envelope = hybrid.signed(self.h.policy)
        with self.assertRaises(PolicyDenied): self.e.execute_batch(preview, user_confirmed=True)
        self.assertEqual(self.h.gateway.posts, 0)
        self.assertEqual(self.e.mode, 'interactive')

    def test_all_revision_coordinates_are_bound_to_confirmation(self):
        for field, location, replacement in (
                ('target_head_sha', 'current', 'f'*40), ('base_sha', 'diff_version', 'f'*40),
                ('target_sha', 'diff_version', 'f'*40), ('id', 'diff_version', 999)):
            with self.subTest(field=field):
                self.setUp(); preview = self.prepare(self.publication())
                self.h.gateway.source[location][field] = replacement
                with self.assertRaises(PolicyDenied): self.e.execute_batch(preview, user_confirmed=True)
                self.assertEqual(self.h.gateway.posts, 0)

    def test_foreign_state_after_own_persist_is_not_accepted_as_batch_progress(self):
        def concurrent_state():
            self.h.fixture.writer.after_persist = None
            latest = self.h.fixture.repo.list_history(388, 6236).latest
            foreign = copy.deepcopy(latest.value)
            foreign.update(snapshot_id='concurrent', review_id='concurrent-review',
                           iteration=latest.iteration+1, parent_snapshot_id=latest.snapshot_id)
            self.h.fixture.repo.save_snapshot(foreign)
        self.h.fixture.writer.after_persist = concurrent_state
        result = self.e.execute_batch(self.prepare(self.publication()), user_confirmed=True)
        self.assertEqual(result[0][0]['status'], 'FAILED')
        self.assertEqual(self.h.gateway.posts, 0)
        self.assertEqual(self.h.fixture.repo.list_history(388, 6236).latest.snapshot_id, 'concurrent')

    def test_missing_reply_is_never_allowed_as_a_standalone_resolution(self):
        h, _ = follow_up_fixture.FollowUpTests().fixture(); e = self.interactive(h)
        with self.assertRaises(PolicyDenied):
            e.prepare_batch(388, 6249, [{'action': 'resolve_discussion', 'finding_id': 'F-0001', 'body': BODY}])
        self.assertEqual((h.gateway.replies, h.gateway.resolutions), (0, 0))

    def test_new_developer_reply_after_preview_blocks_the_confirmed_batch(self):
        h, _ = follow_up_fixture.FollowUpTests().fixture(); e = self.interactive(h)
        preview = e.prepare_batch(388, 6249, [{'action': 'reply_to_discussion', 'finding_id': 'F-0001', 'body': BODY}])
        h.gateway.discussions[0]['notes'].append({'id': 1234, 'body': 'new evidence', 'author': {'id': 7}})
        with self.assertRaises(PolicyDenied): e.execute_batch(preview, user_confirmed=True)
        self.assertEqual(h.gateway.replies, 0)

    def test_explicit_autonomous_factory_preserves_signed_scope_and_denials(self):
        executor = build_executor(mode='autonomous', project_id=388, mr_iid=6236,
            envelope=hybrid.signed(self.h.policy), verification_key=hybrid.KEY, actor_id=83,
            read_call=lambda *args: {'content': [{'type': 'text', 'text': '{"project_id":388,"iid":6236,"references":{"full":"team/app!6236"},"web_url":"https://gitlab.example.test/team/app/-/merge_requests/6236"}'}]},
            state_write_call=lambda *args: {}, publisher_write_call=lambda *args: {})
        self.assertEqual(executor.mode, 'autonomous')
        with self.assertRaises(PolicyDenied):
            executor._require('publish_required_finding', 388, 6236, self.h.gateway.source['target_branch'])
        self.assertEqual(executor.mode, 'autonomous')
        with self.assertRaises(PolicyDenied):
            executor.prepare_batch(388, 6236, [self.publication()])


class GenericCoverageTests(unittest.TestCase):
    def test_generic_publication_requires_complete_coverage(self):
        h = hybrid.HybridTests(); h.setUp()
        h.fixture.value['reviewer']['policy_status'] = 'missing'
        h.fixture.value['coverage']['checks_not_performed'] = ['required contract test']
        h.fixture.repo = ReviewStateRepository(MemoryNoteBackend())
        h.fixture.state = h.fixture.repo.save_snapshot(h.fixture.value)
        from test_publication import Writer
        h.fixture.writer = Writer(h.fixture.repo)
        e = InteractiveTests.interactive(h); plan = h.plan()
        with self.assertRaises(PolicyDenied):
            e.prepare_batch(388, 6236, [{'action': 'publish', 'plan': plan, 'selected': [plan['items'][0]['fingerprint']]}])
        self.assertEqual(h.gateway.posts, 0)
