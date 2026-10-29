import hashlib
import hmac
import copy
import tempfile
import unittest
from pathlib import Path

import test_publication
from uer_publication import ControlledPublisher
from uer_publication.trusted_grants import (
    GrantedStateWriter, OneUseGrantStore, OperatorGrantVerifier,
    _decode, _encode, issue_grant,
)
from uer_state.gitlab import ApprovalRequired
from uer_state.validation import canonical_bytes


PUBLISHER_KEY = b"p" * 32
STATE_KEY = b"s" * 32


class TrustedGrantTests(unittest.TestCase):
    def setUp(self):
        self.fixture = test_publication.PublicationTests()
        self.fixture.setUp()
        self.plan = self.fixture.plan()
        self.selected = (self.plan["items"][0]["fingerprint"],)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = OneUseGrantStore(Path(self.temp.name))

    def grant(self, operation="publish_inline_discussions", *, state_sha256=None, now=1000):
        key = PUBLISHER_KEY if operation == "publish_inline_discussions" else STATE_KEY
        return issue_grant(self.plan, self.selected, issuer="operator-denis",
                           operation=operation, actor_id=83, secret=key,
                           state_sha256=state_sha256, now=now)

    def verifier(self, operation="publish_inline_discussions", *, state_sha256=None, now=1001):
        key = PUBLISHER_KEY if operation == "publish_inline_discussions" else STATE_KEY
        return OperatorGrantVerifier(self.plan, selected=self.selected,
                                     issuer="operator-denis", operation=operation,
                                     actor_id=83, secret=key, store=self.store,
                                     state_sha256=state_sha256, now=now)

    def resign(self, reference, changes, *, key=PUBLISHER_KEY):
        grant_id, _ = reference.rsplit(":", 1)
        claims = _decode(grant_id.removeprefix("UER-GRANT-v1."))
        claims.update(changes)
        changed_id = "UER-GRANT-v1." + _encode(claims)
        message = canonical_bytes({"grant_id": changed_id,
                                   "plan_digest": self.plan["plan_digest"],
                                   "selected_fingerprints": list(self.selected)})
        return changed_id + ":" + hmac.new(key, message, hashlib.sha256).hexdigest()

    def test_missing_agent_json_unsigned_and_expired_grants_refuse_before_write(self):
        verifier = self.verifier()
        valid = self.grant()
        self.assertFalse(verifier.inspect(self.plan["plan_digest"], self.selected, ""))
        self.assertFalse(verifier.inspect(self.plan["plan_digest"], self.selected,
                                          '{"approved": true, "issuer": "operator-denis"}'))
        self.assertFalse(verifier.inspect(self.plan["plan_digest"], self.selected,
                                          valid.rsplit(":", 1)[0]))
        self.assertFalse(self.verifier(now=2000).inspect(self.plan["plan_digest"],
                                                     self.selected, valid))
        self.assertEqual(self.fixture.gateway.posts, 0)

    def test_signed_wrong_mr_actor_head_version_or_body_refuses(self):
        valid = self.grant()
        verifier = self.verifier()
        mutations = [
            {"mr_iid": self.plan["mr_iid"] + 1},
            {"actor_id": 999},
            {"git_snapshot": {**self.plan["git_snapshot"], "head_sha": "f" * 40}},
            {"git_snapshot": {**self.plan["git_snapshot"], "diff_version_id": 999}},
            {"body_sha256": {self.selected[0]: "f" * 64}},
            {"issuer": "agent"},
            {"operation": "persist_review_state"},
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.assertFalse(verifier.inspect(self.plan["plan_digest"], self.selected,
                                                  self.resign(valid, mutation)))
        self.assertEqual(self.fixture.gateway.posts, 0)

    def test_one_use_and_unknown_post_block_second_call(self):
        valid = self.grant()
        verifier = self.verifier()
        self.assertTrue(verifier.inspect(self.plan["plan_digest"], self.selected, valid))
        self.fixture.gateway.unknown = True
        publisher = ControlledPublisher(self.fixture.gateway, self.fixture.repo,
                                        self.fixture.writer, self.fixture.policy, verifier)
        result = publisher.publish(self.plan, selected_fingerprints=self.selected,
                                   approval_reference=valid, action="publish_inline_discussions")
        self.assertEqual(result[0]["status"], "UNKNOWN_POST_OUTCOME")
        self.assertEqual(self.fixture.gateway.posts, 1)
        with self.assertRaises(ApprovalRequired):
            publisher.publish(self.plan, selected_fingerprints=self.selected,
                              approval_reference=valid, action="publish_inline_discussions")
        self.assertEqual(self.fixture.gateway.posts, 1)

    def test_state_and_publisher_grants_are_independent(self):
        digest = hashlib.sha256(canonical_bytes(self.fixture.value)).hexdigest()
        state_grant = self.grant("persist_review_state", state_sha256=digest)
        publisher_grant = self.grant()
        state_verifier = self.verifier("persist_review_state", state_sha256=digest)
        publisher_verifier = self.verifier()
        self.assertFalse(publisher_verifier.inspect(self.plan["plan_digest"], self.selected,
                                                    state_grant))
        self.assertFalse(state_verifier.inspect(self.plan["plan_digest"], self.selected,
                                                publisher_grant))
        writer = GrantedStateWriter(self.fixture.writer, self.plan, self.selected,
                                    state_verifier, publisher_grant)
        with self.assertRaises(ApprovalRequired):
            writer.persist(self.fixture.value, action="persist_review_state")
        self.assertTrue(state_verifier.inspect(self.plan["plan_digest"], self.selected,
                                               state_grant))
        self.assertEqual(self.fixture.gateway.posts, 0)

    def test_exact_state_grant_rejects_changed_note_bytes(self):
        digest = hashlib.sha256(canonical_bytes(self.fixture.value)).hexdigest()
        state_grant = self.grant("persist_review_state", state_sha256=digest)
        writer = GrantedStateWriter(self.fixture.writer, self.plan, self.selected,
                                    self.verifier("persist_review_state", state_sha256=digest),
                                    state_grant)
        changed = copy.deepcopy(self.fixture.value)
        changed["coverage"]["checks_performed"].append("unapproved change")
        with self.assertRaises(ApprovalRequired):
            writer.persist(changed, action="persist_review_state")
        self.assertEqual(self.fixture.gateway.posts, 0)

    def test_publisher_requires_independent_event_writer_grant(self):
        publisher_grant = self.grant()
        state_grant = self.grant("persist_publication_events")
        publisher_verifier = self.verifier()
        state_verifier = self.verifier("persist_publication_events")
        audit_reference = "grant-" + hashlib.sha256(publisher_grant.encode()).hexdigest()[:32]
        self.fixture.writer.repository = self.fixture.repo
        writer = GrantedStateWriter(self.fixture.writer, self.plan, self.selected,
                                    state_verifier, state_grant,
                                    publisher_audit_reference=audit_reference)
        publisher = ControlledPublisher(self.fixture.gateway, self.fixture.repo,
                                        writer, self.fixture.policy, publisher_verifier)
        result = publisher.publish(self.plan, selected_fingerprints=self.selected,
                                   approval_reference=publisher_grant,
                                   action="publish_inline_discussions")
        self.assertEqual(result[0]["status"], "PUBLISHED", result)
        self.assertEqual(self.fixture.gateway.posts, 1)
        self.assertFalse(state_verifier.verify(self.plan["plan_digest"], self.selected,
                                               state_grant))


if __name__ == "__main__":
    unittest.main()
