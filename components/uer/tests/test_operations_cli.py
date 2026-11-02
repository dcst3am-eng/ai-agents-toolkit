import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import test_operations as operations
import test_hybrid_policy as hybrid
from scripts import uer_hybrid_operator as cli


class OperationsCliTests(unittest.TestCase):
    def test_preflight_starts_only_read_profile(self):
        f=operations.OperationsTests();f.setUp();executor=f.approval();executor.dry_run=True
        profiles=[]
        class Client:
            def __init__(self,command,expected):
                profiles.append(expected)
                if expected is not None:raise AssertionError('dry-run opened a write connection')
            def call(self,name,args):
                return {'content':[{'type':'text','text':json.dumps({'target_branch':f.fixture.source['target_branch']})}]}
            def close(self):pass
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name,value in [('envelope',json.dumps(hybrid.signed(f.policy))),('key','h'*32),('config',json.dumps({'project_id':388,'mr_iid':6236,'actor_id':83,'read':['offline']}))]:
                (root/name).write_text(value);os.chmod(root/name,0o600)
            argv=['operator','approve','--preflight','--expected-state-id','clean','--envelope',str(root/'envelope'),'--key',str(root/'key'),'--mcp-config',str(root/'config')]
            output=io.StringIO()
            with patch('sys.argv',argv),patch.object(cli,'McpProcess',Client),patch.object(cli,'build_hybrid_executor',return_value=executor),contextlib.redirect_stdout(output):
                cli.main()
            self.assertEqual(json.loads(output.getvalue())['status'],'ALLOWED')
            self.assertEqual(profiles,[None]);self.assertEqual(f.gateway.approvals,0)

    def test_startup_policy_denial_is_audited_without_opening_writer(self):
        for missing in (False,True):
            with self.subTest(missing=missing),tempfile.TemporaryDirectory() as directory:
                f=operations.OperationsTests();f.setUp();f.approval();root=Path(directory)
                envelope=hybrid.signed(f.policy);envelope['signature']='0'*64
                for name,value in [('envelope',json.dumps(envelope)),('key','h'*32),('config',json.dumps({'project_id':388,'mr_iid':6236,'actor_id':83,'read':['offline']}))]:
                    (root/name).write_text(value);os.chmod(root/name,0o600)
                if missing:(root/'envelope').unlink()
                class Client:
                    def __init__(self,command,expected):
                        if expected is not None:raise AssertionError('opened writer on invalid policy')
                    def call(self,name,args):
                        return {'content':[{'type':'text','text':json.dumps({'target_branch':f.fixture.source['target_branch'],'user':{'id':83},'revision':{'head_sha':'c'*40}})}]}
                    def close(self):pass
                argv=['operator','approve','--preflight','--expected-state-id','clean','--envelope',str(root/'envelope'),'--key',str(root/'key'),'--mcp-config',str(root/'config')]
                output=io.StringIO()
                with patch('sys.argv',argv),patch.object(cli,'McpProcess',Client),contextlib.redirect_stdout(output):cli.main()
                self.assertEqual(json.loads(output.getvalue())['status'],'DENIED_BY_POLICY')
                record=json.loads((root/'operations-audit.jsonl').read_text().splitlines()[-1])
                self.assertEqual(record['policy_evaluation'],'DENY')
                self.assertIsNone(record['review_snapshot_id'])
