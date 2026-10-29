import copy
import json
import unittest
from pathlib import Path

import test_hybrid_policy as hybrid
from uer_hybrid import PolicyDenied
from uer_resolution.service import prepare_follow_up_reply
from uer_state.mcp_gateway import GitLabMcpGateway, McpTrustedContext

FIXTURES = Path(__file__).parent / 'fixtures'
BODY = '''**F-0001 — исправление подтверждено**

**Статус:** FIXED_VERIFIED

**Проверенная ревизия:** 126b65825c959200425d8cb3b7bf9b20a23662b5

**Результат:** атрибут aria-expanded соответствует фактическому состоянию раскрытия мобильной панели.

**Проверки:** focused tests — 4/4 PASS.

**Ограничения:** полный CI, браузер и screen reader не проверялись.

**Заключение:** замечание устранено по результатам независимого повторного ревью.'''

class FollowUpTests(unittest.TestCase):
    def fixture(self):
        h = hybrid.HybridTests(); h.setUp()
        value = json.loads((FIXTURES / 'uer-6249-follow-up.json').read_text())
        discussion = json.loads((FIXTURES / 'uer-6249-discussion.json').read_text())
        from uer_state import ReviewStateRepository, MemoryNoteBackend
        h.fixture.repo = ReviewStateRepository(MemoryNoteBackend())
        # Fixture backend starts with a root snapshot; content matches the immutable follow-up otherwise.
        value['parent_snapshot_id'] = None; value['iteration'] = 1
        h.fixture.repo.save_snapshot(value)
        source = h.gateway.source
        source.update(project_id=388, mr_iid=6249, target_branch='iss_master_rev')
        git = value['git_snapshot']
        source['current'].update(mr_head_sha=git['head_sha'], target_head_sha=git['target_branch_head_sha'])
        source['diff_version'].update(id=git['diff_version_id'], base_sha=git['base_sha'], target_sha=git['target_sha'], head_sha=git['head_sha'])
        h.gateway.discussions = [discussion]
        h.policy['target_branches'] = ['iss_master_rev']
        h.policy['actions'].update(reply_to_discussion='automatic', resolve_discussion='automatic')
        return h, value

    def test_existing_follow_up_reply_resolve_repeat_without_rewriting_state(self):
        h, value = self.fixture()
        before = copy.deepcopy(h.fixture.repo.list_history(388, 6249).latest.value)
        e = h.executor()
        r = e.reply_to_discussion('F-0001', 388, 6249, follow_up_body=BODY)
        self.assertEqual(r['status'], 'REPLIED')
        self.assertEqual(e.resolve_discussion('F-0001', 388, 6249, follow_up_body=BODY)['status'], 'RESOLVED')
        self.assertEqual(e.reply_to_discussion('F-0001', 388, 6249, follow_up_body=BODY)['status'], 'ALREADY_REPLIED')
        self.assertEqual(e.resolve_discussion('F-0001', 388, 6249, follow_up_body=BODY)['status'], 'ALREADY_RESOLVED')
        self.assertEqual((h.gateway.replies, h.gateway.resolutions), (1, 1))
        self.assertEqual(h.fixture.repo.list_history(388, 6249).latest.value, before)
        self.assertIn('UER-RES/v1:' + value['snapshot_id'] + ':F-0001', h.gateway.discussions[0]['notes'][-1]['body'])

    def test_denies_policy_stale_head_and_new_developer_reply(self):
        for mutation in ('manual', 'stale', 'new-reply'):
            with self.subTest(mutation=mutation):
                h, _ = self.fixture()
                if mutation == 'manual': h.policy['actions']['reply_to_discussion'] = 'manual'
                if mutation == 'stale': h.gateway.source['current']['mr_head_sha'] = 'f' * 40
                if mutation == 'new-reply': h.gateway.discussions[0]['notes'].append({'id': 999, 'body': 'new claim', 'system': False})
                with self.assertRaises(PolicyDenied): h.executor().reply_to_discussion('F-0001', 388, 6249, follow_up_body=BODY)
                self.assertEqual(h.gateway.replies, 0)

    def test_refuses_resolve_without_recorded_reply_and_marker_forgery(self):
        h, value = self.fixture()
        with self.assertRaises(PolicyDenied): h.executor().resolve_discussion('F-0001', 388, 6249, follow_up_body=BODY)
        body = prepare_follow_up_reply(value, 'F-0001', BODY)
        h.gateway.discussions[0]['notes'].append({'id': 999, 'body': body, 'author': {'id': 99}})
        with self.assertRaises(PolicyDenied): h.executor().reply_to_discussion('F-0001', 388, 6249, follow_up_body=BODY)
        self.assertEqual(h.gateway.resolutions, 0)

    def test_gateway_requires_capability_and_forwards_complete_revision(self):
        h, value = self.fixture()
        revision = h.gateway.get_mr_snapshot(388, 6249)
        def read(name, arguments):
            import datetime
            result = {'source': 'gitlab-api', 'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'project_id': 388, 'mr_iid': 6249, 'user': {'id': 83}, 'membership': {}, 'revision': revision}
            return {'content': [{'type': 'text', 'text': json.dumps(result)}]}
        writes = []
        def write(name, args):
            writes.append((name, args)); return {'content': [{'type': 'text', 'text': '{}'}]}
        trusted = McpTrustedContext(read, 388, 6249, allowed_operations=frozenset({'discussion_writer'}))
        gateway = GitLabMcpGateway(read, write_call=write, trusted_context=trusted)
        gateway.create_discussion_reply(388, 6249, 'd', BODY, revision)
        gateway.resolve_discussion(388, 6249, 'd', revision)
        self.assertEqual([args['expectedRevision'] for _, args in writes], [revision, revision])
        trusted.allowed_operations = frozenset()
        from uer_state.repository import UnknownWriteOutcome
        with self.assertRaises(UnknownWriteOutcome): gateway.create_discussion_reply(388, 6249, 'd', BODY, revision)
        with self.assertRaises(UnknownWriteOutcome): gateway.resolve_discussion(388, 6249, 'd', revision)
        self.assertEqual(len(writes), 2)
