"""Selected GitLab writes fail closed with a safe session diagnostic."""

import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts.uer_review_session import serve
import test_hybrid_policy as hybrid
import test_finding_resolution as resolution
import test_interactive_workflow as workflow
from uer_hybrid.operator_runner import INTERACTIVE_WRITE_TOOLS
from uer_hybrid.service import McpCapabilityMissing


INLINE_DISCUSSION = "create_mr_inline_discussion"


class InteractiveCapabilityErrorTests(unittest.TestCase):
    def setUp(self):
        self.fixture = hybrid.HybridTests()
        self.fixture.setUp()
        self.executor = workflow.InteractiveTests.interactive(self.fixture)

    def request(self, method, **args):
        raw = json.dumps({"method": method, **args}).encode() + b"\n"
        output = io.StringIO()
        with patch("sys.stdin", SimpleNamespace(buffer=io.BytesIO(raw))), patch("sys.stdout", output):
            serve(self.executor, 388, 6236)
        return json.loads(output.getvalue())

    @staticmethod
    def publication(fixture):
        plan = fixture.plan()
        return {"action": "publish", "plan": plan, "selected": [plan["items"][0]["fingerprint"]]}

    def assert_missing_inline_tool(self, response, operation):
        self.assertEqual(response, {"error": {"code": "MCP_CAPABILITY_MISSING",
                                               "operation": operation,
                                               "tool": INLINE_DISCUSSION}})

    def test_prepare_reports_missing_selected_write(self):
        self.executor.interactive_write_tools = INTERACTIVE_WRITE_TOOLS - {INLINE_DISCUSSION}
        response = self.request("prepare", operations=[self.publication(self.fixture)])
        self.assert_missing_inline_tool(response, "publish")
        self.assertEqual(self.fixture.gateway.posts, 0)
        self.assertEqual(len(self.fixture.fixture.repo.list_history(388, 6236).history), 1)

    def test_explicit_p3_reports_its_operation_when_the_inline_tool_is_missing(self):
        fixture = workflow.ExplicitP3PublicationTests()
        fixture.setUp()
        operation = fixture.p3_publication()
        self.executor = fixture.e
        self.executor.interactive_write_tools = INTERACTIVE_WRITE_TOOLS - {INLINE_DISCUSSION}
        response = self.request("prepare", operations=[operation])
        self.assert_missing_inline_tool(response, "publish_p3")
        self.assertEqual(fixture.h.gateway.posts, 0)

    def test_prepare_uses_the_explicit_public_operation_name(self):
        fixture = resolution.FindingResolutionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        record = fixture.proposal()
        executor, gateway = fixture.discussion_executor(record)
        executor.interactive_write_tools = INTERACTIVE_WRITE_TOOLS - {"resolve_mr_discussion"}
        operations = [{"action": action, "finding_id": record["id"]}
                      for action in ("reply_to_verified_fix", "resolve_verified_fix")]
        with self.assertRaises(McpCapabilityMissing) as caught:
            executor.prepare_batch(388, 6199, operations)
        self.assertEqual((caught.exception.operation, caught.exception.tool),
                         ("resolve_verified_fix", "resolve_mr_discussion"))
        self.assertEqual((gateway.replies, gateway.resolutions), (0, 0))

    def test_execute_preserves_consent_and_reports_missing_write_if_capabilities_narrow(self):
        self.executor.interactive_write_tools = INTERACTIVE_WRITE_TOOLS
        preview = self.request("prepare", operations=[self.publication(self.fixture)])["result"]
        self.executor.interactive_write_tools = INTERACTIVE_WRITE_TOOLS - {INLINE_DISCUSSION}
        refused = self.request("execute", batch_id=preview["batch_id"])
        self.assertEqual(refused["error"]["code"], "PolicyDenied")
        response = self.request("execute", batch_id=preview["batch_id"], review_authorized=True)
        self.assert_missing_inline_tool(response, "publish")
        self.assertEqual(self.fixture.gateway.posts, 0)
        self.assertEqual(len(self.fixture.fixture.repo.list_history(388, 6236).history), 1)
