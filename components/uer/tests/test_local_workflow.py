"""Production assemblies keep all recovery writes outside the MR."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest

import test_operator_execution as operator_fixture
from test_review_state import sample
from uer_hybrid.operator_runner import build_executor, INTERACTIVE_WRITE_TOOLS
from uer_state.storage import StorageReadError


class LocalWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'state'
        self.api = operator_fixture.PilotMcp()
        self.calls = []

    def call(self, name, arguments):
        self.calls.append(name)
        return self.api.call(name, arguments)

    def executor(self, **options):
        return build_executor(project_id=388, mr_iid=6249, mcp_call=self.call,
                              state_root=self.root, **options)

    def test_state_only_review_needs_no_remote_write_tool_and_survives_reassembly(self):
        value = sample(); value['mr_iid'] = 6249
        executor = self.executor(write_tools=frozenset())
        preview = executor.prepare_batch(388, 6249, [{'action': 'save_review_state', 'state': value}])
        result = executor.execute_batch(preview, review_authorized=True)[0]
        self.assertTrue(Path(result.storage_path).is_file())
        self.assertTrue(result.current)
        self.assertNotIn('create_mr_internal_note', INTERACTIVE_WRITE_TOOLS)
        history = self.executor().repository.list_history(388, 6249)
        self.assertEqual(history.status, 'READY')
        self.assertEqual(history.latest.value, value)
        self.assertFalse(any(name.startswith(('create_', 'resolve_', 'approve_')) for name in self.calls))
        self.assertEqual((len(self.api.notes), self.api.posts), (0, 0))

    def test_publication_timeout_recovers_after_reassembly_without_state_notes_or_duplicate(self):
        fixture = operator_fixture.OperatorExecutionTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.api = fixture.api
        executor = self.executor()
        save = executor.prepare_batch(388, 6249, [{'action': 'save_review_state', 'state': fixture.state}])
        executor.execute_batch(save, review_authorized=True)
        operation = {'action': 'publish', 'plan': fixture.plan,
                     'selected': [fixture.plan['items'][0]['fingerprint']]}
        self.api.unknown = True
        first = executor.execute_batch(executor.prepare_batch(388, 6249, [operation]), review_authorized=True)
        self.assertEqual(first[0][0]['status'], 'UNKNOWN_POST_OUTCOME')
        self.api.unknown = False
        resumed = self.executor()
        recovered = resumed.execute_batch(resumed.prepare_batch(388, 6249, [operation]), review_authorized=True)
        self.assertEqual(recovered[0][0]['status'], 'RECOVERED')
        repeated = resumed.execute_batch(resumed.prepare_batch(388, 6249, [operation]), review_authorized=True)
        self.assertEqual(repeated[0][0]['status'], 'ALREADY_PUBLISHED')
        self.assertEqual((len(self.api.notes), self.api.posts), (0, 1))
        writes = [name for name in self.calls if name.startswith(('create_', 'resolve_', 'approve_'))]
        self.assertEqual(writes, ['create_mr_inline_discussion'])

    def test_unverified_mr_identity_does_not_create_or_select_a_local_database(self):
        for details in ({'project_id': 389, 'iid': 6249, 'web_url': 'https://gitlab.example.test/a/-/merge_requests/6249'},
                        {'project_id': 388, 'iid': 99, 'web_url': 'https://gitlab.example.test/a/-/merge_requests/6249'},
                        {'project_id': 388, 'iid': 6249, 'web_url': 'https://user:secret@gitlab.example.test/a/-/merge_requests/6249'},
                        {'project_id': 388, 'iid': 6249, 'web_url': 'https://gitlab.example.test/a/-/merge_requests/99'},
                        {'project_id': 388, 'iid': 6249, 'references': None,
                         'web_url': 'https://gitlab.example.test/a/-/merge_requests/6249'}):
            def call(name, arguments):
                if name == 'get_mr_details':
                    return {'content': [{'type': 'text', 'text': json.dumps(details)}]}
                return self.call(name, arguments)
            with self.subTest(details=details), self.assertRaises(StorageReadError):
                build_executor(project_id=388, mr_iid=6249, mcp_call=call, state_root=self.root)
            self.assertFalse(self.root.exists())

    def test_lost_database_with_existing_uer_comments_cannot_become_an_initial_review(self):
        for marker in ('PUB/v1:' + 'f' * 64, 'RES/v1:previous-snapshot:F-0001'):
            self.api.notes = [{'id': 900, 'body': f'Existing code discussion\n\n<!-- UER-{marker} -->'}]
            history = self.executor().repository.list_history(388, 6249)
            self.assertEqual(history.status, 'INCONCLUSIVE')
            self.assertIn('restore a backup', history.diagnostics[0])
            self.assertEqual((len(self.api.notes), self.api.posts), (1, 0))

    def test_gitlab_installation_prefixes_have_independent_namespaces(self):
        def connection(prefix):
            def call(name, arguments):
                value = self.call(name, arguments)
                if name == 'get_mr_details':
                    details = json.loads(value['content'][0]['text'])
                    details['web_url'] = f'https://gitlab.example.test/{prefix}/team/app/-/merge_requests/6249'
                    return {'content': [{'type': 'text', 'text': json.dumps(details)}]}
                return value
            return call
        value = sample(); value['mr_iid'] = 6249
        first = build_executor(project_id=388, mr_iid=6249, mcp_call=connection('one'), state_root=self.root)
        first.execute_batch(first.prepare_batch(388, 6249, [{'action': 'save_review_state', 'state': value}]),
                            review_authorized=True)
        second = build_executor(project_id=388, mr_iid=6249, mcp_call=connection('two'), state_root=self.root)
        self.assertEqual(second.repository.list_history(388, 6249).status, 'EMPTY')
        self.assertEqual(first.repository.list_history(388, 6249).status, 'READY')

    def test_stale_backup_is_not_trusted_over_newer_uer_publications(self):
        fixture = operator_fixture.OperatorExecutionTests(); fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.api = fixture.api
        executor = self.executor()
        executor.execute_batch(executor.prepare_batch(388, 6249, [
            {'action': 'save_review_state', 'state': fixture.state}]), review_authorized=True)
        database = executor.repository.backend.database_path
        backup = Path(self.temp.name) / 'backup.sqlite3'
        shutil.copyfile(database, backup)
        operation = {'action': 'publish', 'plan': fixture.plan,
                     'selected': [fixture.plan['items'][0]['fingerprint']]}
        executor.execute_batch(executor.prepare_batch(388, 6249, [operation]), review_authorized=True)
        self.api.notes.append({'id': 901, 'body': self.api.discussions[-1]['notes'][0]['body']})
        shutil.copyfile(backup, database)
        history = self.executor().repository.list_history(388, 6249)
        self.assertEqual(history.status, 'INCONCLUSIVE')
        self.assertIn('restore a backup', history.diagnostics[0])
        self.assertEqual(self.api.posts, 1)


if __name__ == '__main__':
    unittest.main()
