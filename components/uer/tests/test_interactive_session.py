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
from scripts.uer_operator_publication import McpProcess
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

    def test_real_parent_session_runs_request_authorized_review_and_reconciles_repeated_publication(self):
        self.run_parent_session('review_authorized')

    def test_real_parent_session_preserves_exact_batch_confirmation(self):
        self.run_parent_session('user_confirmed')

    def test_file_batch_recovers_transient_identity_read_between_posts(self):
        self.run_parent_session('review_authorized', use_file=True)

    def run_parent_session(self, authorization, *, use_file=False):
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
                history = request({'method': 'history'})['result']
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
                    preview = request({'method': 'prepare', 'operations': operations})['result']
                    binding = {'preview': preview}
                denied = request({'method': 'execute', **binding})
                self.assertEqual(denied['error']['code'], 'PolicyDenied')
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
