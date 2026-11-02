import copy
import json
import tempfile
import unittest
from pathlib import Path
import test_operations as operations
from uer_hybrid import PolicyDenied


class OperationAuditTests(unittest.TestCase):
    def test_audit_and_recovery_after_local_save_failure(self):
        from uer_hybrid.operations import OperationRunner, PrivateAudit
        f=operations.OperationsTests();f.setUp();executor=f.approval()
        with tempfile.TemporaryDirectory() as directory:
            audit=PrivateAudit(Path(directory)/'audit.jsonl')
            original=audit.append;count=0
            def append(record):
                nonlocal count
                count+=1
                if record['phase']=='result':raise OSError('disk failure')
                original(record)
            audit.append=append
            with self.assertRaises(OSError):OperationRunner(executor,audit).run('approve_mr',388,6236)
            self.assertEqual(f.gateway.approvals,1)
            audit.append=original
            result=OperationRunner(executor,audit).run('approve_mr',388,6236)
            self.assertEqual(result['status'],'ALREADY_APPLIED')
            self.assertEqual(f.gateway.approvals,1)
            records=[json.loads(line) for line in (Path(directory)/'audit.jsonl').read_text().splitlines()]
            self.assertTrue(records[-1]['idempotency_identity'])
            self.assertEqual(records[-1]['actor_id'],83)
            self.assertEqual(records[-1]['head_sha'],f.gateway.source['current']['mr_head_sha'])
            self.assertNotIn('signature',(Path(directory)/'audit.jsonl').read_text())
            self.assertNotIn('verification_key',(Path(directory)/'audit.jsonl').read_text())

    def test_invalid_policy_returns_explicit_denial_with_no_write(self):
        from uer_hybrid.operations import OperationRunner, PrivateAudit
        f=operations.OperationsTests();f.setUp();executor=f.approval();executor.envelope['signature']='0'*64
        with tempfile.TemporaryDirectory() as directory:
            result=OperationRunner(executor,PrivateAudit(Path(directory)/'audit.jsonl')).run('approve_mr',388,6236)
            self.assertEqual(result['status'],'DENIED_BY_POLICY')
            self.assertEqual(f.gateway.approvals,0)

    def test_preflight_audit_cannot_enable_writes(self):
        from uer_hybrid.operations import OperationRunner, PrivateAudit
        f=operations.OperationsTests();f.setUp();executor=f.approval();executor.dry_run=True
        with tempfile.TemporaryDirectory() as directory:
            result=OperationRunner(executor,PrivateAudit(Path(directory)/'audit.jsonl')).run('approve_mr',388,6236)
            self.assertEqual(result['status'],'ALLOWED');self.assertEqual(f.gateway.approvals,0)

    def test_expected_state_remains_pinned_across_executor_recovery(self):
        from uer_hybrid.operations import OperationRunner, PrivateAudit
        f=operations.OperationsTests();f.setUp();executor=f.approval()
        normal=f.fixture.repo.list_history;calls=0
        def recover(*args,**kwargs):
            nonlocal calls
            calls+=1
            if calls==2:
                state=copy.deepcopy(normal(388,6236).latest.value)
                state.update(snapshot_id='unexpected',review_id='unexpected-review',iteration=3,parent_snapshot_id='clean')
                f.fixture.repo.save_snapshot(state)
            return normal(*args,**kwargs)
        f.fixture.repo.list_history=recover
        with tempfile.TemporaryDirectory() as directory:
            result=OperationRunner(executor,PrivateAudit(Path(directory)/'audit.jsonl')).run('approve_mr',388,6236,expected_state_id='clean')
            self.assertEqual(result['status'],'STALE_REVIEW')
            self.assertEqual(f.gateway.approvals,0)
