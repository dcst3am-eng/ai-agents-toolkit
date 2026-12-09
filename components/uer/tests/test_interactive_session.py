"""The installed parent helper uses one existing stdio MCP, without keys or grants."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.uer_review_session import MAX_MESSAGE_BYTES, load_operations, load_stdio_server
from scripts.uer_operator_publication import McpCapabilityMismatch, McpProcess
from uer_hybrid.operator_runner import INTERACTIVE_WRITE_TOOLS
import test_hybrid_policy as hybrid

COMPONENT = Path(__file__).resolve().parents[1]
SERVER = COMPONENT / 'tests/fixtures/interactive_mcp_server.py'
SESSION = COMPONENT / 'scripts/uer_review_session.py'


class InteractiveSessionTests(unittest.TestCase):
    def config(self, root):
        path = root / 'codex.toml'
        path.write_text('[mcp_servers.gitlab]\ncommand = '+json.dumps(sys.executable)+'\nargs = '+json.dumps(['-u', str(SERVER)])+'\n[mcp_servers.gitlab.env]\nUER_TEST_SETTING = "synthetic"\n')
        return path

    def test_config_is_existing_stdio_metadata_not_operator_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.config(Path(directory))
            command, env = load_stdio_server(path, 'gitlab')
            self.assertEqual(command, [sys.executable, '-u', str(SERVER)])
            self.assertEqual(env['UER_TEST_SETTING'], 'synthetic')
            for config in ('[mcp_servers.gitlab]\nurl="https://example.invalid/mcp"\n',
                           '[mcp_servers.gitlab]\ncommand="python"\nenabled=false\n',
                           '[mcp_servers.gitlab]\ncommand="python"\nargs=[1]\n'):
                path.write_text(config)
                with self.assertRaises(ValueError): load_stdio_server(path, 'gitlab')

    def test_paritet_handoff_requires_success_on_exact_merge_revision(self):
        cases = {
            'ready': ('READY', 72, 81),
            'not-created': ('PENDING', None, None),
            'running': ('PENDING', 72, None),
            'failed': ('BLOCKED', 72, None),
            'foreign-pipeline': ('BLOCKED', None, None),
            'missing-job': ('BLOCKED', 72, None),
            'foreign-job': ('BLOCKED', 72, None),
            'failed-retry': ('BLOCKED', 72, 82),
            'skipped-job': ('BLOCKED', 72, 81),
            'different-merge': ('BLOCKED', None, None),
            'different-target': ('BLOCKED', None, None),
            'unmerged': ('BLOCKED', None, None),
        }
        for scenario, expected in cases.items():
            with self.subTest(scenario=scenario):
                result = self.post_merge_handoff(scenario)['result']
                self.assertEqual((result['status'], result.get('pipeline_id'), result.get('job_id')), expected)
                self.assertEqual(result['merge_sha'], 'c' * 40)
                self.assertEqual(result['target_branch'], 'master')

    def test_paritet_handoff_reports_missing_pipeline_search_capability(self):
        error = self.post_merge_handoff('missing-capability')['error']
        self.assertEqual(error, {
            'code': 'MCP_CAPABILITY_MISSING',
            'operation': 'check_paritet_deployment',
            'tool': 'list_project_pipelines',
        })

    def test_paritet_handoff_rechecks_pipeline_after_successful_deploy(self):
        cases = {
            'pipeline-retried-after-deploy': ('PENDING', 72, 'PIPELINE_IN_PROGRESS'),
            'pipeline-failed-after-deploy': ('BLOCKED', 72, 'PIPELINE_NOT_SUCCESSFUL'),
            'pipeline-superseded-after-deploy': ('PENDING', 73, 'PIPELINE_CHANGED'),
            'new-pipeline-failed-after-deploy': ('BLOCKED', 73, 'PIPELINE_NOT_SUCCESSFUL'),
        }
        for scenario, expected in cases.items():
            with self.subTest(scenario=scenario):
                result = self.post_merge_handoff(scenario)['result']
                self.assertEqual((result['status'], result['pipeline_id'], result['reason']), expected)
                self.assertNotIn('job_id', result)

    def test_merge_pipeline_uses_the_mr_target_and_latest_exact_push(self):
        cases = {
            'ready': ('READY', 'PIPELINE_SUCCEEDED', 72),
            'missing-job-capability': ('READY', 'PIPELINE_SUCCEEDED', 72),
            'not-created': ('PENDING', 'PIPELINE_NOT_CREATED', None),
            'running': ('PENDING', 'PIPELINE_IN_PROGRESS', 72),
            'failed': ('BLOCKED', 'PIPELINE_NOT_SUCCESSFUL', 72),
            'foreign-pipeline': ('BLOCKED', 'PIPELINE_SNAPSHOT_MISMATCH', None),
            'foreign-branch': ('BLOCKED', 'PIPELINE_SNAPSHOT_MISMATCH', None),
            'foreign-project': ('BLOCKED', 'PIPELINE_SNAPSHOT_MISMATCH', None),
            'non-push': ('BLOCKED', 'PIPELINE_SNAPSHOT_MISMATCH', None),
            'different-merge': ('BLOCKED', 'MERGE_SNAPSHOT_MISMATCH', None),
            'unmerged': ('BLOCKED', 'MERGE_SNAPSHOT_MISMATCH', None),
        }
        for scenario, expected in cases.items():
            with self.subTest(scenario=scenario):
                result = self.post_merge_handoff(scenario, method='check_merge_pipeline',
                                                 target='release/2026.12')['result']
                self.assertEqual((result['status'], result['reason'], result.get('pipeline_id')), expected)
                self.assertEqual(result['merge_sha'], 'c' * 40)
                self.assertNotIn('job_id', result)
                if result['reason'] != 'MERGE_SNAPSHOT_MISMATCH':
                    self.assertEqual(result['target_branch'], 'release/2026.12')

    def test_merge_pipeline_can_require_a_job_from_the_handoff_policy(self):
        cases = {
            'ready': ('READY', 'DEPLOY_SUCCEEDED', 81),
            'missing-job': ('BLOCKED', 'DEPLOY_JOB_MISSING', None),
            'foreign-job': ('BLOCKED', 'DEPLOY_SNAPSHOT_MISMATCH', None),
            'failed-retry': ('BLOCKED', 'DEPLOY_NOT_SUCCESSFUL', 82),
            'pipeline-superseded-after-deploy': ('PENDING', 'PIPELINE_CHANGED', None),
        }
        for scenario, expected in cases.items():
            with self.subTest(scenario=scenario):
                result = self.post_merge_handoff(scenario, method='check_merge_pipeline',
                                                 target='develop', required_job='deploy_test')['result']
                self.assertEqual((result['status'], result['reason'], result.get('job_id')), expected)

    def test_merge_pipeline_reports_its_missing_mcp_capabilities(self):
        cases = [('missing-capability', None, 'list_project_pipelines'),
                 ('missing-job-capability', 'deploy_test', 'list_pipeline_jobs')]
        for scenario, job, tool in cases:
            with self.subTest(scenario=scenario):
                response = self.post_merge_handoff(scenario, method='check_merge_pipeline',
                                                   target='develop', required_job=job)
                self.assertEqual(response['error'], {
                    'code': 'MCP_CAPABILITY_MISSING', 'operation': 'check_merge_pipeline', 'tool': tool,
                })

    def post_merge_handoff(self, scenario, *, method='check_paritet_deployment',
                           target='master', required_job=None):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = self.config(root)
            with path.open('a') as output:
                output.write(f'UER_TEST_PARITET_DEPLOYMENT = "{scenario}"\n')
                output.write(f'UER_TEST_MERGE_TARGET = "{target}"\n')
                if required_job is not None:
                    output.write(f'UER_TEST_MERGE_JOB = "{required_job}"\n')
            request = {'method': method, 'expected_merge_sha': 'c' * 40}
            if required_job is not None:
                request['required_job'] = required_job
            result = subprocess.run([sys.executable, str(SESSION), '--mcp-server', 'gitlab',
                '--codex-config', str(path), '--project-id', '388', '--mr-iid', '6236',
                '--state-dir', str(root / 'state')],
                input=json.dumps(request) + '\n', text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)

    def test_real_parent_session_runs_request_authorized_review_and_reconciles_repeated_publication(self):
        self.run_parent_session('review_authorized')

    def test_real_parent_session_preserves_exact_batch_confirmation(self):
        self.run_parent_session('user_confirmed')

    def test_file_batch_recovers_transient_identity_read_between_posts(self):
        self.run_parent_session('review_authorized', use_file=True)

    def test_profile_with_mr_management_tools_can_publish_review_findings(self):
        self.run_parent_session('review_authorized', with_management_tools=True)

    def test_large_review_context_can_publish_and_read_back_with_pagination(self):
        self.run_parent_session('review_authorized', paged_context=True)

    def test_paged_context_drift_after_preview_blocks_review_state_and_publication(self):
        self.run_parent_session('review_authorized', paged_context=True, page_fault='drift')

    def test_truncated_paged_context_blocks_review_state_and_publication(self):
        self.run_parent_session('review_authorized', paged_context=True, page_fault='truncated')

    def test_large_context_reports_missing_paged_read_capability(self):
        self.run_parent_session('review_authorized', paged_context=True, page_fault='missing_tool')

    def run_parent_session(self, authorization, *, use_file=False, with_management_tools=False,
                           paged_context=False, page_fault=None):
        from uer_state.validation import validate_state
        h = hybrid.HybridTests(); h.setUp()
        state = copy.deepcopy(h.fixture.value)
        state.update(snapshot_id='session-review', review_id='session-review', iteration=2,
                     parent_snapshot_id=h.fixture.state.snapshot_id)
        h.fixture.state = validate_state(state)
        plan = (h.fixture.plan([h.fixture.proposal(), h.fixture.proposal('F-0002', line=3)])
                if use_file else h.plan())
        publication = {'action': 'publish', 'plan': plan, 'selected': [item['fingerprint'] for item in plan['items']]}
        operations = [{'action': 'save_review_state', 'state': state}, publication]
        with tempfile.TemporaryDirectory() as directory:
            config = self.config(Path(directory))
            if use_file:
                with config.open('a') as output:
                    output.write('UER_TEST_FAIL_IDENTITY_ONCE = "1"\n')
            if with_management_tools:
                with config.open('a') as output:
                    output.write('UER_TEST_MR_MANAGEMENT_TOOLS = "1"\n')
            fault_path = Path(directory) / 'context-fault'
            if paged_context:
                with config.open('a') as output:
                    paged_mode = 'missing-tool' if page_fault == 'missing_tool' else '1'
                    output.write('UER_TEST_PAGED_CONTEXT = ' + json.dumps(paged_mode) + '\n')
                    output.write('UER_TEST_INCONSISTENT_CONTEXT_PATH = ' + json.dumps(str(fault_path)) + '\n')
            proc = subprocess.Popen([sys.executable, '-u', str(SESSION), '--mcp-server', 'gitlab',
                '--codex-config', str(config), '--project-id', '388', '--mr-iid', '6236',
                '--state-dir', str(Path(directory) / 'state')],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            def request(data):
                proc.stdin.write(json.dumps(data)+'\n'); proc.stdin.flush()
                line = proc.stdout.readline()
                self.assertTrue(line, 'parent helper ended before responding')
                return json.loads(line)
            try:
                response = request({'method': 'history'})
                self.assertNotIn('error', response)
                history = response['result']
                self.assertEqual(history['status'], 'READY')
                self.assertEqual(len(history['history']), 1)
                if use_file:
                    path = Path(directory) / 'operations.json'
                    path.touch(mode=0o600)
                    path.write_text(json.dumps(operations))
                    preview = request({'method': 'prepare', 'operations_file': str(path)})['result']
                    path.unlink()
                    binding = {'batch_id': preview['batch_id']}
                    wrong = request({'method': 'execute', 'batch_id': 'other', authorization: True})
                    self.assertEqual(wrong['error']['code'], 'PolicyDenied')
                else:
                    prepared = request({'method': 'prepare', 'operations': operations})
                    if page_fault == 'missing_tool':
                        self.assertEqual(prepared, {'error': {'code': 'MCP_CAPABILITY_MISSING',
                                                              'operation': 'get_review_context',
                                                              'tool': 'get_mr_review_context_page'}})
                        self.assertEqual(request({'method': 'history'})['result'], history)
                        return
                    self.assertNotIn('error', prepared)
                    preview = prepared['result']
                    binding = {'preview': preview}
                denied = request({'method': 'execute', **binding})
                self.assertEqual(denied['error']['code'], 'PolicyDenied')
                if page_fault:
                    fault_path.write_text(page_fault)
                    blocked = request({'method': 'execute', **binding, authorization: True})
                    self.assertIn('error', blocked)
                    self.assertEqual(request({'method': 'history'})['result'], history)
                    fault_path.unlink()
                    verified = request({'method': 'prepare', 'operations': operations})['result']
                    self.assertEqual(verified['checks'][-1]['result'][0]['status'], 'ALLOWED')
                    return
                first = request({'method': 'execute', **binding, authorization: True})
                self.assertNotIn('error', first)
                self.assertTrue(Path(first['result'][0]['storage_path']).is_file())
                self.assertNotIn('note_id', first['result'][0])
                self.assertEqual(first['result'][0]['state']['value']['snapshot_id'], 'session-review')
                count = len(plan['items'])
                self.assertEqual([item['status'] for item in first['result'][1]], ['PUBLISHED'] * count)
                prepared = request({'method': 'prepare', 'operations': [publication]})['result']
                repeated = request({'method': 'execute', 'preview': prepared, authorization: True})
                self.assertEqual([item['status'] for item in repeated['result'][0]], ['ALREADY_PUBLISHED'] * count)
                saved_history = request({'method': 'history'})['result']
                self.assertEqual(len(saved_history['history']), 2 + 2 * count)
                request({'method': 'close'})
                self.assertEqual(proc.wait(timeout=5), 0)
                command = proc.args
                proc.stdin.close(); proc.stdout.close(); proc.stderr.close()
                proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True)
                restored = request({'method': 'history'})['result']
                self.assertEqual(restored, saved_history)
                request({'method': 'close'})
                self.assertEqual(proc.wait(timeout=5), 0)
                self.assertEqual(sorted(p.name for p in Path(directory).iterdir()), ['codex.toml', 'state'])
            finally:
                if proc.poll() is None: proc.terminate(); proc.wait(timeout=5)
                proc.stdin.close(); proc.stdout.close(); proc.stderr.close()

    def test_unknown_prior_policy_scope_stops_before_starting_mcp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.config(Path(directory))
            result = subprocess.run([sys.executable, str(SESSION), '--mcp-server', 'gitlab',
                '--codex-config', str(path), '--project-id', '388', '--mr-iid', '6236',
                '--prior-policy-scope', 'unknown'], input='', text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn('UER_TEST_SETTING', result.stdout+result.stderr)

    def test_startup_reports_inventory_mismatch_without_raw_mcp_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = self.config(Path(directory))
            with path.open('a') as output:
                output.write('UER_TEST_UNKNOWN_TOOL = "1"\n')
            result = subprocess.run([sys.executable, str(SESSION), '--mcp-server', 'gitlab',
                '--codex-config', str(path), '--project-id', '388', '--mr-iid', '6236'],
                input='', text=True, capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            error = json.loads(result.stdout)['error']
            self.assertEqual(error['code'], 'SESSION_UNAVAILABLE')
            self.assertEqual(error['reason'], 'MCP_CAPABILITY_MISMATCH')
            self.assertEqual(error['unrecognized_tool_count'], 1)
            self.assertNotIn('unrecognized_tool"', result.stdout)

    def test_operations_file_is_bounded_and_private(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'operations.json'
            path.touch(mode=0o600)
            path.write_bytes(b'[]' + b' ' * (MAX_MESSAGE_BYTES - 2))
            self.assertEqual(load_operations(str(path)), [])
            with path.open('ab') as output:
                output.write(b' ')
            with self.assertRaisesRegex(ValueError, 'size limit'):
                load_operations(str(path))
            path.chmod(0o644)
            with self.assertRaisesRegex(ValueError, 'private regular file'):
                load_operations(str(path))
            link = Path(directory) / 'link.json'
            link.symlink_to(path)
            with self.assertRaises(OSError):
                load_operations(str(link))

    def test_stdio_close_releases_pipe_handles(self):
        process = McpProcess([sys.executable, '-u', str(SERVER)], INTERACTIVE_WRITE_TOOLS)
        process.close()
        self.assertTrue(process.process.stdin.closed)
        self.assertTrue(process.process.stdout.closed)

    def test_management_tools_are_unavailable_to_the_interactive_transport(self):
        command = [sys.executable, '-u', str(SERVER)]
        env = {**os.environ, 'UER_TEST_MR_MANAGEMENT_TOOLS': '1'}
        management_tools = {'merge_mr', 'delete_mr', 'mark_mr_ready', 'update_mr_merge_settings'}
        process = McpProcess(command, None, allowed_write=INTERACTIVE_WRITE_TOOLS,
                             env=env, interactive=True)
        try:
            self.assertTrue(management_tools.isdisjoint(process.tool_names))
            for name in management_tools:
                with self.subTest(name=name), self.assertRaises(PermissionError):
                    process.call(name, {})
        finally:
            process.close()

    def test_management_tools_are_rejected_in_isolated_profile(self):
        command = [sys.executable, '-u', str(SERVER)]
        env = {**os.environ, 'UER_TEST_MR_MANAGEMENT_TOOLS': '1'}
        with self.assertRaises(McpCapabilityMismatch) as raised:
            McpProcess(command, INTERACTIVE_WRITE_TOOLS, env=env)
        self.assertEqual(raised.exception.diagnostics['unexpected_write_tools'],
                         ['delete_mr', 'mark_mr_ready', 'merge_mr', 'update_mr_merge_settings'])
