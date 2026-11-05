"""The installed parent helper uses one existing stdio MCP, without keys or grants."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.uer_review_session import load_stdio_server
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

    def run_parent_session(self, authorization):
        from uer_state.validation import validate_state
        h = hybrid.HybridTests(); h.setUp()
        state = copy.deepcopy(h.fixture.value)
        state.update(snapshot_id='session-review', review_id='session-review', iteration=2,
                     parent_snapshot_id=h.fixture.state.snapshot_id)
        h.fixture.state = validate_state(state)
        plan = h.plan()
        publication = {'action': 'publish', 'plan': plan, 'selected': [plan['items'][0]['fingerprint']]}
        operations = [{'action': 'save_review_state', 'state': state}, publication]
        with tempfile.TemporaryDirectory() as directory:
            config = self.config(Path(directory))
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
                preview = request({'method': 'prepare', 'operations': operations})['result']
                denied = request({'method': 'execute', 'preview': preview})
                self.assertEqual(denied['error']['code'], 'PolicyDenied')
                first = request({'method': 'execute', 'preview': preview, authorization: True})
                self.assertNotIn('error', first)
                self.assertTrue(Path(first['result'][0]['storage_path']).is_file())
                self.assertNotIn('note_id', first['result'][0])
                self.assertEqual(first['result'][0]['state']['value']['snapshot_id'], 'session-review')
                self.assertEqual(first['result'][1][0]['status'], 'PUBLISHED')
                prepared = request({'method': 'prepare', 'operations': [publication]})['result']
                repeated = request({'method': 'execute', 'preview': prepared, authorization: True})
                self.assertEqual(repeated['result'][0][0]['status'], 'ALREADY_PUBLISHED')
                saved_history = request({'method': 'history'})['result']
                self.assertEqual(len(saved_history['history']), 4)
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

    def test_stdio_close_releases_pipe_handles(self):
        process = McpProcess([sys.executable, '-u', str(SERVER)], INTERACTIVE_WRITE_TOOLS)
        process.close()
        self.assertTrue(process.process.stdin.closed)
        self.assertTrue(process.process.stdout.closed)
