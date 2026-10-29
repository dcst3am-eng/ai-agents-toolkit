"""Operator-issued, one-use grants for a single reviewed publication plan.

The signing keys and consumption directory belong to a separate local runner.
Reviewer processes must not receive either capability or the write MCP connection.
"""

import base64
import binascii
import copy
import hashlib
import hmac
import json
import os
import secrets
import stat
import time
from pathlib import Path

from uer_state.gitlab import ApprovalRequired
from uer_state.validation import validate_state
from uer_state.validation import canonical_bytes

from .service import HmacApprovalVerifier, validate_plan


OPERATIONS = frozenset({"persist_review_state", "persist_publication_events",
                        "publish_inline_discussions"})


def _body_hashes(plan: dict, selected: tuple[str, ...]) -> dict[str, str]:
    items = {item["fingerprint"]: item for item in plan["items"]}
    return {fingerprint: hashlib.sha256(items[fingerprint]["body"].encode("utf-8")).hexdigest()
            for fingerprint in selected}


def _encode(claims: dict) -> str:
    return base64.urlsafe_b64encode(canonical_bytes(claims)).decode("ascii").rstrip("=")


def _decode(encoded: str) -> dict | None:
    try:
        if len(encoded) > 8192 or not encoded or any(char not in
                "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for char in encoded):
            return None
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        claims = json.loads(raw)
        return claims if isinstance(claims, dict) and _encode(claims) == encoded else None
    except (ValueError, TypeError, binascii.Error):
        return None


def issue_grant(plan: dict, selected: tuple[str, ...], *, issuer: str, operation: str,
                actor_id: int, secret: bytes, lifetime_seconds: int = 300,
                state_sha256: str | None = None, now: int | None = None) -> str:
    """Called only by the operator's isolated runner, never by a reviewer."""
    validate_plan(plan)
    ready = {item["fingerprint"] for item in plan["items"] if item["action"] == "create"}
    if (operation not in OPERATIONS or not issuer or type(actor_id) is not int or actor_id < 1 or
            not selected or len(selected) != len(set(selected)) or not set(selected) <= ready or
            type(lifetime_seconds) is not int or not 1 <= lifetime_seconds <= 600 or
            (state_sha256 is not None and (len(state_sha256) != 64 or
             any(c not in "0123456789abcdef" for c in state_sha256)))):
        raise ValueError("invalid grant scope")
    if operation == "persist_review_state" and state_sha256 is None:
        raise ValueError("state writer grant requires exact state digest")
    HmacApprovalVerifier(secret)
    issued = int(time.time()) if now is None else now
    claims = {"schema_version": 1, "grant_id": secrets.token_hex(16), "issuer": issuer,
              "operation": operation, "actor_id": actor_id,
              "project_id": plan["project_id"], "mr_iid": plan["mr_iid"],
              "review_id": plan["review_id"], "plan_digest": plan["plan_digest"],
              "selected_fingerprints": list(selected), "body_sha256": _body_hashes(plan, selected),
              "git_snapshot": plan["git_snapshot"], "issued_at": issued,
              "expires_at": issued + lifetime_seconds, "state_sha256": state_sha256}
    grant_id = "UER-GRANT-v1." + _encode(claims)
    message = canonical_bytes({"grant_id": grant_id, "plan_digest": plan["plan_digest"],
                               "selected_fingerprints": list(selected)})
    signature = hmac.new(secret, message, hashlib.sha256).hexdigest()
    return grant_id + ":" + signature


class OneUseGrantStore:
    """Durable O_EXCL claim, performed before the first possible GitLab write."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        mode = directory.lstat()
        if (not stat.S_ISDIR(mode.st_mode) or mode.st_uid != os.getuid() or
                stat.S_IMODE(mode.st_mode) & 0o077):
            raise ValueError("grant store must be a private operator-owned directory")

    def consume(self, grant_id: str) -> bool:
        name = hashlib.sha256(grant_id.encode("ascii")).hexdigest()
        path = self.directory / name
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            return False
        with os.fdopen(fd, "w") as out:
            out.write(grant_id[:32] + "\n")
            out.flush()
            os.fsync(out.fileno())
        directory_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        return True


class OperatorGrantVerifier:
    """Adapter for ControlledPublisher's ApprovalVerifier protocol."""

    def __init__(self, plan: dict, *, selected: tuple[str, ...], issuer: str,
                 operation: str, actor_id: int, secret: bytes, store: OneUseGrantStore,
                 state_sha256: str | None = None, now: int | None = None) -> None:
        validate_plan(plan)
        if operation not in OPERATIONS or not issuer or type(actor_id) is not int or actor_id < 1:
            raise ValueError("invalid verifier scope")
        self.plan = plan
        self.selected = selected
        self.issuer = issuer
        self.operation = operation
        self.actor_id = actor_id
        self.state_sha256 = state_sha256
        self.hmac = HmacApprovalVerifier(secret)
        self.store = store
        self.now = now

    def inspect(self, plan_digest: str, selected_fingerprints: tuple[str, ...],
                approval_reference: str) -> bool:
        return self._check(plan_digest, selected_fingerprints, approval_reference, consume=False)

    def verify(self, plan_digest: str, selected_fingerprints: tuple[str, ...],
               approval_reference: str) -> bool:
        return self._check(plan_digest, selected_fingerprints, approval_reference, consume=True)

    def _check(self, plan_digest: str, selected_fingerprints: tuple[str, ...],
               approval_reference: str, *, consume: bool) -> bool:
        try:
            grant_id, _ = approval_reference.rsplit(":", 1)
            prefix = "UER-GRANT-v1."
            claims = _decode(grant_id[len(prefix):]) if grant_id.startswith(prefix) else None
            if claims is None:
                return False
            now = int(time.time()) if self.now is None else self.now
            expected = {"schema_version": 1, "issuer": self.issuer,
                        "operation": self.operation, "actor_id": self.actor_id,
                        "project_id": self.plan["project_id"], "mr_iid": self.plan["mr_iid"],
                        "review_id": self.plan["review_id"], "plan_digest": self.plan["plan_digest"],
                        "selected_fingerprints": list(self.selected),
                        "body_sha256": _body_hashes(self.plan, self.selected),
                        "git_snapshot": self.plan["git_snapshot"],
                        "state_sha256": self.state_sha256}
            if (plan_digest != self.plan["plan_digest"] or selected_fingerprints != self.selected or
                    set(claims) != set(expected) | {"grant_id", "issued_at", "expires_at"} or
                    any(claims.get(key) != value for key, value in expected.items()) or
                    not isinstance(claims.get("grant_id"), str) or len(claims["grant_id"]) != 32 or
                    any(c not in "0123456789abcdef" for c in claims["grant_id"]) or
                    type(claims.get("issued_at")) is not int or type(claims.get("expires_at")) is not int or
                    not claims["issued_at"] <= now < claims["expires_at"] or
                    claims["expires_at"] - claims["issued_at"] > 600 or
                    not self.hmac.verify(plan_digest, selected_fingerprints, approval_reference)):
                return False
            return self.store.consume(grant_id) if consume else True
        except (AttributeError, ValueError, TypeError, OSError, KeyError):
            return False


class GrantedStateWriter:
    """Limit the state-writer connection to one signed state or this plan's events."""

    def __init__(self, writer: object, plan: dict, selected: tuple[str, ...],
                 verifier: OperatorGrantVerifier, approval_reference: str,
                 *, publisher_audit_reference: str | None = None) -> None:
        if verifier.operation not in {"persist_review_state", "persist_publication_events"}:
            raise ValueError("state writer requires an independent state grant")
        self.writer = writer
        self.plan = plan
        self.selected = selected
        self.verifier = verifier
        self.approval_reference = approval_reference
        self.publisher_audit_reference = publisher_audit_reference
        self.authorized = False

    def _event(self, value: dict) -> None:
        history = self.writer.repository.list_history(self.plan["project_id"], self.plan["mr_iid"])
        if history.status != "READY" or history.latest is None:
            raise ApprovalRequired("publication event history is unavailable")
        current = history.latest
        before = current.value
        attempts = value.get("publication_attempts", [])
        records = value.get("publication_records", [])
        old_attempts = before.get("publication_attempts", [])
        old_records = before.get("publication_records", [])
        if len(attempts) == len(old_attempts) + 1 and records == old_records:
            kind, record = "attempt", attempts[-1]
            allowed_keys = {"source_review_id", "source_snapshot_id", "finding_id",
                            "fingerprint", "approval_reference"}
        elif len(records) == len(old_records) + 1 and attempts == old_attempts:
            kind, record = "verified", records[-1]
            allowed_keys = {"source_review_id", "source_snapshot_id", "finding_id",
                            "fingerprint", "discussion_id", "note_id",
                            "approval_reference", "verification"}
        else:
            raise ApprovalRequired("state writer grant does not cover this state transition")
        by_fingerprint = {item["fingerprint"]: item for item in self.plan["items"]}
        if (not isinstance(record, dict) or set(record) != allowed_keys or
                record.get("fingerprint") not in self.selected or
                record.get("finding_id") != by_fingerprint[record["fingerprint"]]["finding_id"] or
                record.get("source_review_id") != self.plan["review_id"] or
                record.get("source_snapshot_id") != self.plan["review_state_id"] or
                record.get("approval_reference") != self.publisher_audit_reference or
                (kind == "verified" and record.get("verification") != "read_after_write")):
            raise ApprovalRequired("publication event is outside the signed plan")
        expected = copy.deepcopy(before)
        if kind == "attempt":
            expected.setdefault("publication_attempts", []).append(record)
        else:
            expected.setdefault("publication_records", []).append(record)
            for finding in expected["findings"]:
                if finding["id"] == record["finding_id"]:
                    finding["discussion_id"] = record["discussion_id"]
        event_id = hashlib.sha256(canonical_bytes({"parent": current.snapshot_id,
                                                   "kind": kind, "record": record})).hexdigest()[:24]
        expected.update({"parent_snapshot_id": current.snapshot_id,
                         "iteration": before["iteration"] + 1,
                         "snapshot_kind": "publication",
                         "review_id": "publication-" + event_id,
                         "snapshot_id": "publication-" + event_id})
        if value != expected:
            raise ApprovalRequired("publication state differs from the controlled transition")

    def persist(self, value: dict, *, action: str) -> object:
        if action != "persist_review_state":
            raise ApprovalRequired("state writer action is not authorized")
        state = validate_state(value)
        if state.mr != (self.plan["project_id"], self.plan["mr_iid"]):
            raise ApprovalRequired("state writer grant belongs to another MR")
        if self.verifier.operation == "persist_review_state":
            digest = hashlib.sha256(canonical_bytes(value)).hexdigest()
            if digest != self.verifier.state_sha256:
                raise ApprovalRequired("state writer grant does not cover these state bytes")
        else:
            self._event(value)
        if not self.verifier.inspect(self.plan["plan_digest"], self.selected,
                                     self.approval_reference):
            raise ApprovalRequired("state writer grant expired or no longer matches")
        if not self.authorized:
            if not self.verifier.verify(self.plan["plan_digest"], self.selected,
                                        self.approval_reference):
                raise ApprovalRequired("independent state writer grant is missing or invalid")
            self.authorized = True
        return self.writer.persist(value, action=action)
