"""Plan exact diff discussions, then publish only an authorized immutable plan.

The reviewer has no reference to this module's write gateway. The publication
gateway and approval verifier are injected only into ControlledPublisher.
"""

import copy
import hashlib
import hmac
import json
import re
from pathlib import Path
from typing import Protocol

from jsonschema import Draft202012Validator

from uer_state import ReviewStateRepository, StateError
from uer_state.project_policy import verify_project_policy
from uer_state.gitlab import ApprovalRequired, IdentityPolicy
from uer_state.model import ReviewState
from uer_state.validation import SENSITIVE, canonical_bytes
from .comments import CommentQualityError, comment_language as select_language, render_finding


SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "contracts/publication-plan-v1.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
CONTEXT_VALIDATOR = Draft202012Validator(json.loads((Path(__file__).resolve().parents[2] / "contracts/gitlab-review-context-v1.schema.json").read_text()))
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
MARKER = "<!-- UER-PUB/v1:{} -->"


class PublicationError(ValueError):
    pass


def _digest(value: dict) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def _snapshot(state: ReviewState) -> dict:
    git = state.value["git_snapshot"]
    return {"base_sha": git["base_sha"], "start_sha": git["target_sha"],
            "head_sha": git["head_sha"], "target_branch_head_sha": git["target_branch_head_sha"],
            "diff_version_id": git["diff_version_id"]}


def _context_matches(context: dict, project_id: int, mr_iid: int, git: dict) -> bool:
    try:
        if not isinstance(context, dict) or not CONTEXT_VALIDATOR.is_valid(context):
            return False
        version = context["diff_version"]
        return (context["project_id"] == project_id and context["mr_iid"] == mr_iid and
                context["versions"][0]["id"] == git["diff_version_id"] and
                version["id"] == git["diff_version_id"] and
                version["base_sha"] == git["base_sha"] and
                version["target_sha"] == git["start_sha"] and
                version["head_sha"] == git["head_sha"] and
                context["current"]["mr_head_sha"] == git["head_sha"] and
                context["current"]["target_head_sha"] == git["target_branch_head_sha"] and
                context["diff"]["complete"] is True)
    except (KeyError, IndexError, TypeError):
        return False


def _position(patch: str, side: str, line: int) -> tuple[int | None, int | None] | None:
    """Resolve the requested line from unified hunks, including context lines."""
    old = new = None
    matches = []
    for raw in patch.splitlines():
        hunk = HUNK.match(raw)
        if hunk:
            old, new = int(hunk.group(1)), int(hunk.group(2))
            continue
        if old is None or new is None or raw.startswith("\\ No newline"):
            continue
        if raw.startswith("+"):
            candidate = (None, new)
            new += 1
        elif raw.startswith("-"):
            candidate = (old, None)
            old += 1
        elif raw.startswith(" "):
            candidate = (old, new)
            old += 1
            new += 1
        else:
            continue
        if candidate[0 if side == "old" else 1] == line:
            matches.append(candidate)
    return matches[0] if len(matches) == 1 else None


def _markers(context: dict, fingerprint: str) -> list[dict]:
    marker = MARKER.format(fingerprint)
    return [discussion for discussion in context.get("discussions", [])
            if any(marker in note.get("body", "") for note in discussion.get("notes", []))]


def validate_plan(plan: dict) -> None:
    errors = list(VALIDATOR.iter_errors(plan))
    if errors:
        raise PublicationError("invalid publication plan: " + errors[0].message)
    if _digest({key: value for key, value in plan.items() if key != "plan_digest"}) != plan["plan_digest"]:
        raise PublicationError("publication plan content changed")
    if len({item["finding_id"] for item in plan["items"]}) != len(plan["items"]):
        raise PublicationError("duplicate finding in publication plan")
    for item in plan["items"]:
        payload = {key: value for key, value in item.items() if key not in {"fingerprint", "status", "reason", "action", "existing_discussion_id", "approval_reference"}}
        payload.update({"project_id": plan["project_id"], "mr_iid": plan["mr_iid"],
                        "review_id": plan["review_id"], "git_snapshot": plan["git_snapshot"]})
        if _digest(payload) != item["fingerprint"]:
            raise PublicationError("publication fingerprint changed")


class PublicationPlanner:
    def read_patches(self, gateway: object, state: ReviewState, context: dict) -> dict[tuple[str, str], str]:
        """Read addressed patches from the selected immutable diff version."""
        git = _snapshot(state)
        if not _context_matches(context, *state.mr, git):
            raise PublicationError("STALE_REVIEW: cannot read patches for a different revision")
        patches = {}
        for file in context["diff"]["files"]:
            if file["collapsed"] or file["too_large"]:
                continue
            raw = gateway.get_diff_version_file(*state.mr, git["diff_version_id"],
                                                file["old_path"], file["new_path"])
            if (raw.get("project_id") != state.mr[0] or raw.get("mr_iid") != state.mr[1] or
                    raw.get("diff_version_id") != git["diff_version_id"] or
                    raw.get("base_sha") != git["base_sha"] or
                    raw.get("start_sha") != git["start_sha"] or
                    raw.get("head_sha") != git["head_sha"] or
                    raw.get("old_path") != file["old_path"] or
                    raw.get("new_path") != file["new_path"] or
                    not isinstance(raw.get("diff"), str)):
                raise PublicationError("diff patch provenance mismatch")
            patches[(file["old_path"], file["new_path"])] = raw["diff"]
        return patches

    def plan(self, state: ReviewState, context: dict, patches: dict[tuple[str, str], str],
             proposals: list[dict], *, comment_language: str | None = None) -> dict:
        if state.value["reviewer"]["review_mode"] != "git_snapshot":
            raise PublicationError("only Git Snapshot Review can be published")
        git = _snapshot(state)
        if not _context_matches(context, *state.mr, git):
            raise PublicationError("STALE_REVIEW: MR revision or complete diff differs from review")
        by_id = {finding["id"]: finding for finding in state.value["findings"]}
        seen = set()
        items = []
        try:
            language = select_language(state.mr[0], comment_language)
        except CommentQualityError as exc:
            raise PublicationError(str(exc)) from exc
        for proposal in proposals:
            finding_id = proposal.get("finding_id")
            if finding_id in seen or finding_id not in by_id:
                raise PublicationError("duplicate or unknown finding ID")
            seen.add(finding_id)
            finding = by_id[finding_id]
            side, line = proposal.get("side"), proposal.get("line")
            try:
                # A linked historical finding is skip-only; do not require new
                # presentation fields or rewrite its previously published plan.
                body = (finding["description"] if finding["discussion_id"] else
                        render_finding(finding, language))
            except CommentQualityError as exc:
                raise PublicationError(f"COMMENT_QUALITY: {finding_id}: {exc}") from exc
            if "body" in proposal and proposal["body"] != body:
                raise PublicationError("proposal body differs from validated structured finding")
            if side not in {"old", "new"} or type(line) is not int or line < 1:
                raise PublicationError("proposal requires an explicit diff side and positive line")
            if (not isinstance(body, str) or not body.strip() or len(body) > 4096 or
                    SENSITIVE.search(body) or "<!-- UER-PUB" in body):
                raise PublicationError("comment is empty, unsafe, or too long")
            files = [file for file in context["diff"]["files"]
                     if file["old_path"] == proposal.get("old_path") and
                     file["new_path"] == proposal.get("new_path")]
            old_path = proposal.get("old_path")
            new_path = proposal.get("new_path")
            if not isinstance(old_path, str) or not old_path or not isinstance(new_path, str) or not new_path:
                raise PublicationError("both GitLab diff paths are required")
            if finding["location"].get("file") not in {old_path, new_path}:
                raise PublicationError("proposal path disagrees with validated finding")
            if finding["location"].get("line") is not None and finding["location"]["line"] != line:
                raise PublicationError("proposal line disagrees with validated finding")
            coordinates = None
            reason = None
            if finding["status"] != "open" or finding["evidence_level"] != "verified":
                reason = "FINDING_NOT_PUBLISHABLE"
            elif len(files) != 1 or files[0]["collapsed"] or files[0]["too_large"]:
                reason = "DIFF_FILE_UNAVAILABLE"
            elif (old_path, new_path) not in patches:
                reason = "DIFF_PATCH_UNAVAILABLE"
            else:
                coordinates = _position(patches[(old_path, new_path)], side, line)
                if coordinates is None:
                    reason = "LINE_NOT_IN_DIFF"
            old_line, new_line = coordinates or (None, None)
            base = {"finding_id": finding_id, "severity": finding["severity"],
                    "disposition": finding["disposition"], "evidence_level": finding["evidence_level"],
                    "old_path": old_path, "new_path": new_path, "side": side, "line": line, "old_line": old_line,
                    "new_line": new_line, "body": body.strip()}
            fingerprint = _digest({**base, "project_id": state.mr[0], "mr_iid": state.mr[1],
                                   "review_id": state.value["review_id"], "git_snapshot": git})
            existing = finding["discussion_id"]
            if not existing:
                matches = _markers(context, fingerprint)
                if len(matches) > 1:
                    reason = "AMBIGUOUS_DUPLICATE"
                elif matches:
                    existing = matches[0]["id"]
            if existing:
                reason = "ALREADY_PUBLISHED"
            items.append({**base, "existing_discussion_id": existing, "fingerprint": fingerprint,
                          "action": "skip" if reason else "create",
                          "status": "ALREADY_PUBLISHED" if existing else ("BLOCKED" if reason else "READY"),
                          "reason": reason, "approval_reference": None})
        plan = {"schema_version": 1, "project_id": state.mr[0], "mr_iid": state.mr[1],
                "review_id": state.value["review_id"], "review_state_id": state.snapshot_id,
                "git_snapshot": git, "items": items}
        plan["plan_digest"] = _digest(plan)
        validate_plan(plan)
        return plan


class PublicationGateway(Protocol):
    def get_review_context(self, project_id: int, mr_iid: int) -> dict: ...
    def create_inline_discussion(self, project_id: int, mr_iid: int, body: str, position: dict,
                                 expected_revision: dict) -> dict: ...
    def get_discussion(self, project_id: int, mr_iid: int, discussion_id: str) -> dict: ...
    def get_diff_version_file(self, project_id: int, mr_iid: int, version_id: int,
                              old_path: str, new_path: str) -> dict: ...
    def get_current_user(self) -> dict: ...
    def get_project_membership(self, project_id: int, user_id: int) -> dict: ...


class ApprovalVerifier(Protocol):
    def verify(self, plan_digest: str, selected_fingerprints: tuple[str, ...],
               approval_reference: str) -> bool: ...


class HmacApprovalVerifier:
    """Verify a grant issued by a separate, human-authorized control plane.

    The signing key must not be exposed to the reviewer or the publisher's
    caller. A grant is bound to the exact plan and ordered selection.
    """

    def __init__(self, secret: bytes) -> None:
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError("approval verification key must be at least 32 bytes")
        self._secret = secret

    def verify(self, plan_digest: str, selected_fingerprints: tuple[str, ...],
               approval_reference: str) -> bool:
        try:
            grant_id, signature = approval_reference.rsplit(":", 1)
            if not grant_id or len(signature) != 64 or any(char not in "0123456789abcdef" for char in signature):
                return False
            message = canonical_bytes({"grant_id": grant_id, "plan_digest": plan_digest,
                                       "selected_fingerprints": list(selected_fingerprints)})
            expected = hmac.new(self._secret, message, hashlib.sha256).hexdigest()
            return hmac.compare_digest(expected, signature)
        except (AttributeError, ValueError, TypeError):
            return False


class ControlledPublisher:
    def __init__(self, gateway: PublicationGateway, repository: ReviewStateRepository,
                 state_writer: object, policy: IdentityPolicy, approval_verifier: ApprovalVerifier) -> None:
        self.gateway = gateway
        self.repository = repository
        self.state_writer = state_writer
        self.policy = policy
        self.approval_verifier = approval_verifier

    @staticmethod
    def _check_project_policy(state: ReviewState) -> None:
        if "project_policy" in state.value:
            try:
                verify_project_policy(state.value["project_policy"])
            except StateError as exc:
                raise PublicationError(str(exc)) from exc

    def _append_event(self, value: dict, current: ReviewState, record: dict, *, kind: str) -> dict:
        value["parent_snapshot_id"] = current.snapshot_id
        value["iteration"] += 1
        value["snapshot_kind"] = "publication"
        event_id = _digest({"parent": current.snapshot_id, "kind": kind, "record": record})[:24]
        value["review_id"] = "publication-" + event_id
        value["snapshot_id"] = "publication-" + event_id
        self._check_project_policy(current)
        self.state_writer.persist(value, action="persist_review_state")
        return value

    def _attempt(self, plan: dict, item: dict, approval_reference: str) -> dict:
        history = self.repository.list_history(plan["project_id"], plan["mr_iid"])
        if history.status != "READY" or not history.latest:
            raise PublicationError("review state history unavailable before POST")
        current = history.latest
        source = next((state for state in history.history if state.snapshot_id == plan["review_state_id"]), None)
        if source is None or source.value.get("project_policy", {}).get("digest") != current.value.get("project_policy", {}).get("digest"):
            raise PublicationError("project policy changed since publication review; re-review required")
        self._check_project_policy(source)
        if any(a["fingerprint"] == item["fingerprint"] for a in current.value.get("publication_attempts", [])):
            raise PublicationError("publication attempt already recorded; reconcile before retry")
        record = {"source_review_id": plan["review_id"], "source_snapshot_id": plan["review_state_id"],
                  "finding_id": item["finding_id"], "fingerprint": item["fingerprint"],
                  "approval_reference": approval_reference}
        value = copy.deepcopy(current.value)
        value.setdefault("publication_attempts", []).append(record)
        return self._append_event(value, current, record, kind="attempt")

    def _record(self, plan: dict, item: dict, discussion: dict, note: dict, approval_reference: str) -> dict | None:
        history = self.repository.list_history(plan["project_id"], plan["mr_iid"])
        if history.status != "READY" or not history.latest:
            raise PublicationError("review state history unavailable after POST")
        current = history.latest
        source = next((state for state in history.history if state.snapshot_id == plan["review_state_id"]), None)
        if source is None or source.value.get("project_policy", {}).get("digest") != current.value.get("project_policy", {}).get("digest"):
            raise PublicationError("project policy changed since publication review; re-review required")
        self._check_project_policy(source)
        if any(record["finding_id"] == item["finding_id"] for record in current.value.get("publication_records", [])):
            return None
        value = copy.deepcopy(current.value)
        record = {"source_review_id": plan["review_id"], "source_snapshot_id": plan["review_state_id"],
                  "finding_id": item["finding_id"], "fingerprint": item["fingerprint"],
                  "discussion_id": discussion["id"], "note_id": note["id"],
                  "approval_reference": approval_reference, "verification": "read_after_write"}
        value.setdefault("publication_records", []).append(record)
        for finding in value["findings"]:
            if finding["id"] == item["finding_id"]:
                finding["discussion_id"] = discussion["id"]
        return self._append_event(value, current, record, kind="verified")

    def publish(self, plan: dict, *, selected_fingerprints: tuple[str, ...],
                approval_reference: str, action: str, dry_run: bool = False,
                before_write=None, after_state_write=None) -> list[dict]:
        validate_plan(plan)
        if action != "publish_inline_discussions" or not approval_reference:
            raise ApprovalRequired("explicit publication action and approval reference required")
        ready = {item["fingerprint"] for item in plan["items"] if item["action"] == "create"}
        if not selected_fingerprints or len(set(selected_fingerprints)) != len(selected_fingerprints) or not set(selected_fingerprints) <= ready:
            raise ApprovalRequired("selection is not an exact subset of publishable plan items")
        if not self.approval_verifier.verify(plan["plan_digest"], selected_fingerprints, approval_reference):
            raise ApprovalRequired("approval does not bind the selected content and MR revision")
        audit_reference = ("grant-" + hashlib.sha256(approval_reference.encode("utf-8")).hexdigest()[:32]
                           if approval_reference.startswith("UER-GRANT-v1.") else
                           approval_reference.split(":", 1)[0])
        if not audit_reference or len(audit_reference) > 256:
            raise ApprovalRequired("approval reference is not suitable for state audit")
        publisher_id = self.policy.authorize("review_publisher", plan["project_id"], self.gateway)
        history = self.repository.list_history(plan["project_id"], plan["mr_iid"])
        if history.status != "READY" or not any(s.snapshot_id == plan["review_state_id"] and
                s.value["review_id"] == plan["review_id"] for s in history.history):
            raise PublicationError("review state is absent or inconclusive")
        source = next(s for s in history.history if s.snapshot_id == plan["review_state_id"])
        self._check_project_policy(source)
        if (history.latest is None or history.latest.value.get("project_policy", {}).get("digest") !=
                source.value.get("project_policy", {}).get("digest")):
            raise PublicationError("project policy changed since publication review; re-review required")
        results = []
        for item in plan["items"]:
            if item["fingerprint"] not in selected_fingerprints:
                results.append({"finding_id": item["finding_id"], "status": "SKIPPED"})
                continue
            post_started = False
            try:
                context = self.gateway.get_review_context(plan["project_id"], plan["mr_iid"])
                if not _context_matches(context, plan["project_id"], plan["mr_iid"], plan["git_snapshot"]):
                    results.append({"finding_id": item["finding_id"], "status": "STALE_REVIEW"})
                    break
                history = self.repository.list_history(plan["project_id"], plan["mr_iid"])
                if history.status != "READY" or not history.latest:
                    raise PublicationError("review state history unavailable")
                records = history.latest.value.get("publication_records", [])
                if any(r["finding_id"] == item["finding_id"] for r in records):
                    results.append({"finding_id": item["finding_id"], "status": "ALREADY_PUBLISHED"})
                    continue
                source = next(s for s in history.history if s.snapshot_id == plan["review_state_id"])
                self._check_project_policy(source)
                self._check_project_policy(history.latest)
                if (history.latest.value.get("project_policy", {}).get("digest") !=
                        source.value.get("project_policy", {}).get("digest")):
                    raise PublicationError("project policy changed since publication review; re-review required")
                original = next((f for f in source.value["findings"] if f["id"] == item["finding_id"]), None)
                latest = next((f for f in history.latest.value["findings"] if f["id"] == item["finding_id"]), None)
                keys = ("status", "description", "evidence_refs", "location", "severity", "disposition", "evidence_level")
                if (not original or not latest or any(original[key] != latest[key] for key in keys) or
                        original.get("comment") != latest.get("comment") or
                        latest["status"] != "open" or latest["discussion_id"] is not None):
                    raise PublicationError("finding changed since approved plan; revalidation required")
                if original.get("comment") is not None and item["body"] != render_finding(
                        original, original["comment"]["language"]):
                    raise PublicationError("approved text differs from validated structured finding")
                if (item["severity"] != original["severity"] or
                        item["disposition"] != original["disposition"] or
                        item["evidence_level"] != original["evidence_level"] or
                        original["location"].get("file") not in {item["old_path"], item["new_path"]}):
                    raise PublicationError("approved item differs from validated finding")
                requested_side = item["side"]
                requested_line = item["line"]
                if original["location"].get("line") is not None and original["location"]["line"] != requested_line:
                    raise PublicationError("approved line differs from validated finding")
                raw_patch = self.gateway.get_diff_version_file(
                    plan["project_id"], plan["mr_iid"], plan["git_snapshot"]["diff_version_id"],
                    item["old_path"], item["new_path"])
                if (raw_patch.get("project_id") != plan["project_id"] or
                        raw_patch.get("mr_iid") != plan["mr_iid"] or
                        raw_patch.get("diff_version_id") != plan["git_snapshot"]["diff_version_id"] or
                        raw_patch.get("base_sha") != plan["git_snapshot"]["base_sha"] or
                        raw_patch.get("start_sha") != plan["git_snapshot"]["start_sha"] or
                        raw_patch.get("head_sha") != plan["git_snapshot"]["head_sha"] or
                        raw_patch.get("old_path") != item["old_path"] or
                        raw_patch.get("new_path") != item["new_path"] or
                        not isinstance(raw_patch.get("diff"), str) or
                        _position(raw_patch["diff"], requested_side, requested_line) !=
                        (item["old_line"], item["new_line"])):
                    raise PublicationError("approved diff position cannot be revalidated")
                matches = _markers(context, item["fingerprint"])
                if len(matches) > 1:
                    raise PublicationError("ambiguous prior POST; no retry")
                if matches:
                    discussion = self.gateway.get_discussion(plan["project_id"], plan["mr_iid"], matches[0]["id"])
                    recovered = True
                else:
                    if any(a["fingerprint"] == item["fingerprint"] for a in history.latest.value.get("publication_attempts", [])):
                        results.append({"finding_id": item["finding_id"], "status": "UNKNOWN_POST_OUTCOME"})
                        break
                    if dry_run:
                        results.append({"finding_id": item["finding_id"], "status": "ALLOWED"})
                        continue
                    if before_write is not None:
                        before_write()
                    self._check_project_policy(source)
                    appended = self._attempt(plan, item, audit_reference)
                    if after_state_write is not None:
                        after_state_write(appended)
                    latest_context = self.gateway.get_review_context(plan["project_id"], plan["mr_iid"])
                    if not _context_matches(latest_context, plan["project_id"], plan["mr_iid"], plan["git_snapshot"]):
                        results.append({"finding_id": item["finding_id"], "status": "STALE_REVIEW"})
                        break
                    if _markers(latest_context, item["fingerprint"]):
                        results.append({"finding_id": item["finding_id"], "status": "CONCURRENT_PUBLICATION"})
                        break
                    position = {"position_type": "text", "base_sha": plan["git_snapshot"]["base_sha"],
                                "start_sha": plan["git_snapshot"]["start_sha"],
                                "head_sha": plan["git_snapshot"]["head_sha"],
                                "old_path": item["old_path"], "new_path": item["new_path"]}
                    if item["old_line"] is not None:
                        position["old_line"] = item["old_line"]
                    if item["new_line"] is not None:
                        position["new_line"] = item["new_line"]
                    body = item["body"] + "\n\n" + MARKER.format(item["fingerprint"])
                    if before_write is not None:
                        before_write()
                    self._check_project_policy(source)
                    try:
                        post_started = True
                        created = self.gateway.create_inline_discussion(plan["project_id"], plan["mr_iid"], body,
                                                                        position, plan["git_snapshot"])
                    except Exception:
                        results.append({"finding_id": item["finding_id"], "status": "UNKNOWN_POST_OUTCOME"})
                        break
                    if not isinstance(created, dict) or not isinstance(created.get("id"), str):
                        results.append({"finding_id": item["finding_id"], "status": "UNKNOWN_POST_OUTCOME"})
                        break
                    discussion = self.gateway.get_discussion(plan["project_id"], plan["mr_iid"], created["id"])
                    recovered = False
                notes = [note for note in discussion.get("notes", [])
                         if MARKER.format(item["fingerprint"]) in note.get("body", "")]
                if discussion.get("id") != (matches[0]["id"] if matches else created["id"]) or len(notes) != 1 or \
                        notes[0].get("body") != item["body"] + "\n\n" + MARKER.format(item["fingerprint"]) or \
                        notes[0].get("author", {}).get("id") != publisher_id:
                    raise PublicationError("read-after-write body or discussion mismatch")
                actual_position = notes[0].get("position", discussion.get("position"))
                if not isinstance(actual_position, dict) or any(actual_position.get(key) != expected for key, expected in
                        {"base_sha": plan["git_snapshot"]["base_sha"], "start_sha": plan["git_snapshot"]["start_sha"],
                         "head_sha": plan["git_snapshot"]["head_sha"], "old_path": item["old_path"],
                         "new_path": item["new_path"], "old_line": item["old_line"],
                         "new_line": item["new_line"]}.items()):
                    raise PublicationError("read-after-write diff position mismatch")
                after = self.gateway.get_review_context(plan["project_id"], plan["mr_iid"])
                if not _context_matches(after, plan["project_id"], plan["mr_iid"], plan["git_snapshot"]):
                    results.append({"finding_id": item["finding_id"], "status": "PUBLISHED_STALE_REVIEW",
                                    "discussion_id": discussion["id"], "note_id": notes[0]["id"]})
                    break
                if not dry_run:
                    if before_write is not None:
                        before_write()
                    self._check_project_policy(source)
                    appended = self._record(plan, item, discussion, notes[0], audit_reference)
                    if after_state_write is not None and appended is not None:
                        after_state_write(appended)
                results.append({"finding_id": item["finding_id"], "status": "RECOVERED" if recovered else "PUBLISHED",
                                "discussion_id": discussion["id"], "note_id": notes[0]["id"]})
            except Exception as exc:
                results.append({"finding_id": item["finding_id"],
                                "status": "UNKNOWN_POST_OUTCOME" if post_started else "FAILED",
                                "reason": str(exc)})
                break
        return results
