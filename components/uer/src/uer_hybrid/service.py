"""Shared technical gates for interactive and signed autonomous GitLab writes."""

import hashlib
import copy
import uuid
from datetime import datetime

from uer_resolution.service import prepare_follow_up_reply
from uer_state.model import StateError
from uer_state.project_policy import verify_project_policy
from uer_state.repository import UnknownWriteOutcome

from uer_publication.service import ControlledPublisher, _context_matches, validate_plan
from uer_publication.comments import CommentQualityError, comment_language, render_resolution
from uer_state.gitlab import ApprovalRequired
from uer_state.mcp_gateway import McpTrustedContext
from uer_state.validation import RESOLUTION_VALIDATOR, SENSITIVE, canonical_bytes, validate_state

from .policy import PolicyAuthority, PolicyDenied


_RESOLVE_REPLIES = {"resolve_discussion": "reply_to_discussion", "resolve_verified_fix": "reply_to_verified_fix"}


class BatchRevisionChanged(PolicyDenied):
    """The observed revision or target no longer matches the prepared batch."""


class McpCapabilityMissing(PolicyDenied):
    """A tool required for the selected operation is absent from the interactive inventory."""

    def __init__(self, operation: str, tool: str) -> None:
        super().__init__("required controlled MCP capability is unavailable")
        self.operation = operation
        self.tool = tool


class _BoundPlanVerifier:
    def __init__(self, digest: str, selected: tuple[str, ...], reference: str) -> None:
        self.digest, self.selected, self.reference = digest, selected, reference

    def verify(self, digest: str, selected: tuple[str, ...], reference: str) -> bool:
        return (digest, selected, reference) == (self.digest, self.selected, self.reference)


def _revision_matches(snapshot: dict, git: dict, *, allow_target_tip_drift: bool = False) -> bool:
    return (snapshot.get("base_sha") == git["base_sha"] and
            snapshot.get("start_sha") == git["target_sha"] and
            snapshot.get("head_sha") == git["head_sha"] and
            (allow_target_tip_drift or snapshot.get("target_branch_head_sha") == git["target_branch_head_sha"]) and
            snapshot.get("diff_version_id") == git["diff_version_id"])


def _expected_revision(git: dict) -> dict:
    return {"base_sha": git["base_sha"], "start_sha": git["target_sha"],
            "head_sha": git["head_sha"],
            "target_branch_head_sha": git["target_branch_head_sha"],
            "diff_version_id": git["diff_version_id"]}


def _legacy_technical_body(record: dict) -> str:
    labels = {"fixed_verified": "Fixed and verified", "incorrect_finding": "Finding invalid",
              "accepted_architecture": "Validated architecture decision", "defect_present": "Still present"}
    return (f"UER technical review: {labels[record['technical']['result']]}. "
            f"Evidence: {', '.join(record['evidence_refs'])}.\n\n"
            f"<!-- UER-RES/v1:{record['id']} -->")


def _technical_bodies(record: dict) -> set[str]:
    # Existing replies are immutable. Recognize exact historical renderings
    # across locale changes, never a marker alone or arbitrary developer prose.
    bodies = {_legacy_technical_body(record)}
    for language in ("ru", "en"):
        try:
            bodies.add(render_resolution(record, language))
        except CommentQualityError:
            # Richer formatting may exceed the size budget even when an exact
            # legacy reply was valid. Recovery must still recognize that reply.
            pass
    return bodies


class HybridExecutor:
    """Parent-owned workflow. Legacy construction remains explicitly autonomous.

    Interactive authorization is a trusted parent assertion, not a cryptographic
    grant or an authorization from GitLab content. A review request covers State
    persistence, finding publication and verified remaining-defect replies.
    """

    def __init__(self, authority: PolicyAuthority | None, envelope: dict | None, gateway: object,
                 repository: object, state_writer: object, identity_policy: object, *,
                 mode: str = "autonomous", prior_policy_scope: str = "none") -> None:
        if mode not in {"interactive", "autonomous"}:
            raise PolicyDenied("unknown workflow mode")
        if mode == "interactive" and (envelope is not None or authority is not None or prior_policy_scope != "none"):
            raise PolicyDenied("signed policy scope must be resolved before interactive execution")
        self._mode = mode
        self._prepared_batch = None
        self._active_batch = None
        self._expected_batch_state = None
        self.authority = authority
        self.envelope = envelope
        self.gateway = gateway
        self.repository = repository
        self.state_writer = state_writer
        self.identity_policy = identity_policy
        self.policy_source = None
        self.dry_run = False
        self.before_operation_write = None
        self.expected_state_id = None
        self.interactive_write_tools = None

    def _require(self, action: str, project_id: int, mr_iid: int, target: str) -> str:
        if self.mode == "interactive":
            if self.envelope is not None or self.policy_source is not None:
                raise PolicyDenied("interactive execution cannot ignore a supplied signed policy")
            batch = self._active_batch
            if batch is None or (project_id, mr_iid, target) != (batch["project_id"], batch["mr_iid"], batch["target_branch"]):
                raise PolicyDenied("an active confirmed interactive batch is required")
            needed_tool = {"publish_required_finding": "create_mr_inline_discussion",
                           "publish_recommendation": "create_mr_inline_discussion",
                           "reply_to_discussion": "create_mr_discussion_reply",
                           "resolve_discussion": "resolve_mr_discussion",
                           "approve_mr": "approve_mr_revision_checked"}.get(action)
            if needed_tool is not None and self.interactive_write_tools is not None and needed_tool not in self.interactive_write_tools:
                raise McpCapabilityMissing(action, needed_tool)
            if action == "approve_mr" and (project_id, mr_iid) == (388, 6249):
                raise PolicyDenied("test MR 388!6249 cannot be approved")
            self._assert_batch_binding()
            return "interactive-" + batch["batch_id"]
        if self.policy_source is not None:
            self.envelope = self.policy_source()
        return self.authority.require_automatic(self.envelope, action, project_id, mr_iid, target)

    def _context(self, project_id: int, mr_iid: int) -> dict:
        context = self.gateway.get_review_context(project_id, mr_iid)
        if (not isinstance(context, dict) or context.get("project_id") != project_id or
                context.get("mr_iid") != mr_iid or context.get("diff", {}).get("complete") is not True):
            raise PolicyDenied("complete current MR context is required")
        return context

    def save_review_state(self, value: dict) -> object:
        state = validate_state(value)
        self._check_project_policy(state.value)
        context = self._context(*state.mr)
        if state.value["git_snapshot"].get("target_branch", context["target_branch"]) != context["target_branch"]:
            raise BatchRevisionChanged("Review State target branch differs from the MR target branch")
        self._require("save_review_state", *state.mr, context["target_branch"])
        revision = self.gateway.get_mr_snapshot(*state.mr)
        git = state.value["git_snapshot"]
        if revision.get("target_branch_head_sha") != git["target_branch_head_sha"]:
            raise BatchRevisionChanged("target_branch_head_sha differs from the reviewed target branch tip")
        if not _revision_matches(revision, git):
            raise PolicyDenied("review state is stale")
        history = self.repository.list_history(*state.mr)
        if history.status == "INCONCLUSIVE" or history.duplicate_note_ids:
            raise PolicyDenied("trusted unique Review State history is required")
        self.identity_policy.authorize("state_writer", state.mr[0], self.gateway)
        if self.dry_run:
            return {"status": "ALLOWED", "snapshot_id": state.snapshot_id}
        self._require("save_review_state", *state.mr, context["target_branch"])
        self._check_project_policy(state.value)
        return self.state_writer.persist(state.value, action="persist_review_state")

    def publish(self, plan: dict, *, selected: tuple[str, ...]) -> list[dict]:
        return self._publish(plan, selected=selected, explicit_p3=False)

    def _publish(self, plan: dict, *, selected: tuple[str, ...], explicit_p3: bool) -> list[dict]:
        validate_plan(plan)
        context = self._context(plan["project_id"], plan["mr_iid"])
        if context.get("current", {}).get("target_head_sha") != plan["git_snapshot"]["target_branch_head_sha"]:
            raise BatchRevisionChanged("target_branch_head_sha differs from the reviewed target branch tip")
        if not _context_matches(context, plan["project_id"], plan["mr_iid"], plan["git_snapshot"]):
            raise PolicyDenied("publication plan is stale")
        self._require("save_review_state", plan["project_id"], plan["mr_iid"], context["target_branch"])
        history = self.repository.list_history(plan["project_id"], plan["mr_iid"])
        if history.status != "READY":
            raise PolicyDenied("trusted Review State history is required")
        source = next((state for state in history.history if state.snapshot_id == plan["review_state_id"]), None)
        if source is None or source.value["review_id"] != plan["review_id"]:
            raise PolicyDenied("publication plan has no trusted source state")
        review = source.value
        self._check_project_policy(review)
        if (history.latest.value.get("project_policy", {}).get("digest") !=
                review.get("project_policy", {}).get("digest")):
            raise PolicyDenied("project policy changed since publication review; re-review required")
        if (review["reviewer"]["review_mode"] != "git_snapshot" or
                not self._project_policy_ready(review) or
                review["coverage"]["gaps"] or review["coverage"]["limitations"] or
                review["verdict"]["engineering"] == "Inconclusive"):
            raise PolicyDenied("Evidence Validation or project coverage is incomplete")
        ready = {item["fingerprint"]: item for item in plan["items"] if item["action"] == "create" and item["status"] == "READY"}
        if not selected or len(set(selected)) != len(selected) or not set(selected) <= set(ready):
            raise PolicyDenied("selection is not a unique set of ready findings")
        findings = {item["id"]: item for item in review["findings"]}
        latest = {item["id"]: item for item in history.latest.value["findings"]} if history.latest else {}
        references = set()
        for fingerprint in selected:
            item = ready[fingerprint]
            if any(note.get("body", "").strip() == item["body"] or
                   (note.get("body", "").startswith(item["body"] + "\n\n<!-- UER-PUB/v1:") and
                    f"<!-- UER-PUB/v1:{fingerprint} -->" not in note.get("body", ""))
                   for discussion in context["discussions"] for note in discussion["notes"]):
                raise PolicyDenied("matching discussion already exists without this publication fingerprint")
            finding = findings.get(item["finding_id"])
            current = latest.get(item["finding_id"])
            published = any(entry["finding_id"] == item["finding_id"] and
                            entry["fingerprint"] == fingerprint
                            for entry in history.latest.value.get("publication_records", [])) if history.latest else False
            unchanged = current == finding or (published and finding is not None and current is not None and
                         all(current[key] == finding[key] for key in finding if key != "discussion_id"))
            if (finding is None or current is None or not unchanged or finding["status"] != "open" or
                    finding["evidence_level"] != "verified" or not finding["evidence_refs"] or
                    item["evidence_level"] != "verified"):
                raise PolicyDenied("inconclusive finding cannot be published automatically")
            action = ("publish_required_finding" if item["disposition"] == "Required Fix"
                      else "publish_recommendation")
            if explicit_p3:
                if self.mode != "interactive" or (finding["severity"], finding["disposition"]) != ("P3", "Recommended"):
                    raise PolicyDenied("explicit publication is limited to Interactive Review P3 recommendations")
            elif item["disposition"] == "Opportunity":
                raise PolicyDenied("opportunities are not automatic publication candidates")
            elif action == "publish_recommendation" and (item["severity"] not in {"P1", "P2"} or
                    not finding["rule_id"] or len(finding["evidence_refs"]) < 2):
                raise PolicyDenied("recommendation does not meet anti-noise criteria")
            references.add(self._require(action, plan["project_id"], plan["mr_iid"], context["target_branch"]))
        if len(references) != 1:
            raise PolicyDenied("selected items have different policy authorities")
        try:
            self.identity_policy.authorize("review_publisher", plan["project_id"], self.gateway)
        except ApprovalRequired as exc:
            raise PolicyDenied("trusted publisher capability is unavailable") from exc
        reference = references.pop()
        publisher = ControlledPublisher(self.gateway, self.repository, self.state_writer,
                                        self.identity_policy,
                                        _BoundPlanVerifier(plan["plan_digest"], selected, reference))
        return publisher.publish(plan, selected_fingerprints=selected,
                                 approval_reference=reference, action="publish_inline_discussions",
                                 dry_run=self.dry_run,
                                 before_write=(lambda: self._require("save_review_state", plan["project_id"], plan["mr_iid"], context["target_branch"])) if self.mode == "interactive" else None,
                                 after_state_write=self._accept_publication_state if self.mode == "interactive" else None)

    def _resolution(self, record_id: str, project_id: int, mr_iid: int, *, fixed_only: bool = False,
                    allow_target_tip_drift: bool = False):
        history = self.repository.list_history(project_id, mr_iid)
        if history.status != "READY" or history.latest is None:
            raise PolicyDenied("trusted Review State is required")
        state = history.latest.value
        self._check_selected_state(state)
        record = next((item for item in state.get("resolution_records", []) if item.get("id") == record_id), None)
        if record is None or list(RESOLUTION_VALIDATOR.iter_errors(record)):
            raise PolicyDenied("validated resolution record is required")
        finding = next((item for item in state["findings"] if item["id"] == record["finding_id"]), None)
        if finding is None or finding["discussion_id"] != record["discussion_id"]:
            raise PolicyDenied("resolution is not linked to current finding")
        git = state["git_snapshot"]
        if fixed_only:
            latest = next(item for item in reversed(state["resolution_records"]) if item["finding_id"] == finding["id"])
            if (self.mode != "interactive" or state["reviewer"]["review_mode"] != "git_snapshot" or
                    state["reviewer"]["policy_status"] not in {"valid", "missing"} or latest != record or
                    record["technical"]["result"] != "fixed_verified" or record["proposed_status"] != "resolved" or
                    finding["evidence_level"] != "verified" or finding["status"] not in {"open", "resolved"}):
                raise PolicyDenied("automatic discussion closure requires a current verified fix")
            assessed_tip = record["git_snapshot"].get("target_branch_head_sha")
            if assessed_tip is None:
                # Legacy records inherit the tip of the first snapshot that saved their evidence.
                origin = next(snapshot.value for snapshot in history.history
                              if any(item["id"] == record_id for item in snapshot.value.get("resolution_records", [])))
                assessed_tip = origin["git_snapshot"]["target_branch_head_sha"]
            if assessed_tip != git["target_branch_head_sha"]:
                raise PolicyDenied("verified fix was assessed on a different target branch tip")
        if (record["git_snapshot"]["base_sha"] != git["base_sha"] or
                record["git_snapshot"]["head_sha"] != git["head_sha"] or
                record["git_snapshot"]["target_sha"] != git["target_sha"] or
                record["git_snapshot"]["diff_version_id"] != git["diff_version_id"] or
                record["git_snapshot"]["policy_revision"] != git["policy_revision"] or
                record["git_snapshot"].get("policy_context_digest") != state.get("project_policy", {}).get("digest") or
                record["needs_information"] or record["limitations"] or record["exception_proposal"] is not None or
                record["technical"]["result"] == "inconclusive" or
                record["intent"] in {"question", "unclear", "conflicting"} or
                not record["technical"]["previous_evidence_checked"] or
                not record["technical"]["policy_checked"] or
                not record["technical"]["checks"] or not record["evidence_refs"]):
            raise PolicyDenied("technical resolution lacks current verified evidence or requires human risk decision")
        context = self._context(project_id, mr_iid)
        if not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), git,
                                 allow_target_tip_drift=allow_target_tip_drift):
            raise PolicyDenied("resolution is stale")
        discussion = self.gateway.get_discussion(project_id, mr_iid, record["discussion_id"])
        notes = discussion.get("notes", [])
        expected_bodies = _technical_bodies(record)
        versions = {note.get("id"): (note.get("updated_at"), hashlib.sha256(note.get("body", "").encode()).hexdigest())
                    for note in notes[1:] if not (note.get("body") in expected_bodies and
                    note.get("author", {}).get("id") in self.identity_policy.discussion_writer_ids)}
        if (discussion.get("id") != record["discussion_id"] or not notes or
                {item["id"]: (item["updated_at"], item["body_sha256"]) for item in record["reply_versions"]} != versions):
            raise PolicyDenied("discussion changed after technical assessment")
        if fixed_only and (notes[0].get("resolvable") is not True or not isinstance(notes[0].get("resolved"), bool)):
            raise PolicyDenied("automatic closure requires a resolvable discussion with a known status")
        return state, record, discussion, context

    def reply_to_discussion(self, record_id: str, project_id: int, mr_iid: int, *,
                            follow_up_body: str | None = None, remaining_defect_only: bool = False,
                            fixed_only: bool = False) -> dict:
        if remaining_defect_only and (self.mode != "interactive" or follow_up_body is not None):
            raise PolicyDenied("remaining-defect replies require a canonical interactive operation")
        if follow_up_body is not None:
            if fixed_only:
                raise PolicyDenied("automatic fixed-finding replies require a canonical resolution record")
            return self._follow_up_action(record_id, project_id, mr_iid, follow_up_body, resolve=False)
        state, record, discussion, context = self._resolution(record_id, project_id, mr_iid, fixed_only=fixed_only)
        if fixed_only and discussion["notes"][0]["resolved"]:
            return {"status": "ALREADY_RESOLVED"}
        if remaining_defect_only:
            finding = next(item for item in state["findings"] if item["id"] == record["finding_id"])
            if (state["reviewer"]["review_mode"] != "git_snapshot" or
                    finding["status"] != "open" or finding["evidence_level"] != "verified" or
                    record["technical"]["result"] != "defect_present" or
                    record["proposed_status"] != "open" or record["needs_human_approval"] or
                    not record["technical"].get("remaining_details") or
                    discussion["notes"][0].get("resolved") is not False):
                raise PolicyDenied("automatic reply requires a verified open defect with new technical details")
        reference = self._require("reply_to_discussion", project_id, mr_iid, context["target_branch"])
        actor = self.identity_policy.authorize("discussion_writer", project_id, self.gateway)
        marker = f"<!-- UER-RES/v1:{record_id} -->"
        matches = [note for note in discussion["notes"] if marker in note.get("body", "")]
        if len(matches) > 1:
            raise PolicyDenied("duplicate technical response marker")
        if matches:
            if matches[0].get("body") not in _technical_bodies(record) or matches[0].get("author", {}).get("id") != actor:
                raise PolicyDenied("technical response marker is not trusted")
            return {"status": "ALREADY_REPLIED", "note_id": matches[0]["id"]}
        body = self._resolution_body(record, project_id)
        if len(body) > 4096 or SENSITIVE.search(body):
            raise PolicyDenied("technical reply content is unsafe")
        digest = self._prepare_discussion_write("reply_to_discussion", state, context, discussion, actor, reference)
        if self.before_operation_write is not None:
            self.before_operation_write()
        self._check_project_policy(state)
        if self.dry_run:
            return {"status": "ALLOWED", "discussion_id": record["discussion_id"]}
        created = self.gateway.create_discussion_reply(project_id, mr_iid, record["discussion_id"], body,
                                                       _expected_revision(state["git_snapshot"]),
                                                       expected_discussion_sha256=digest)
        fresh = self._read_written_discussion(project_id, mr_iid, record["discussion_id"])
        exact = [note for note in fresh.get("notes", []) if note.get("body") == body and note.get("author", {}).get("id") == actor]
        if len(exact) != 1 or created.get("id") != exact[0]["id"]:
            raise UnknownWriteOutcome("technical reply POST could not be verified; reconcile before retry")
        return {"status": "REPLIED", "note_id": exact[0]["id"]}

    def resolve_discussion(self, record_id: str, project_id: int, mr_iid: int, *,
                           follow_up_body: str | None = None, fixed_only: bool = False) -> dict:
        if follow_up_body is not None:
            if fixed_only:
                raise PolicyDenied("automatic discussion closure requires a canonical resolution record")
            return self._follow_up_action(record_id, project_id, mr_iid, follow_up_body, resolve=True)
        state, record, discussion, context = self._resolution(record_id, project_id, mr_iid, fixed_only=fixed_only)
        if fixed_only and discussion["notes"][0]["resolved"]:
            return {"status": "ALREADY_RESOLVED"}
        reference = self._require("resolve_discussion", project_id, mr_iid, context["target_branch"])
        actor = self.identity_policy.authorize("discussion_writer", project_id, self.gateway)
        if (record["technical"]["result"] not in {"fixed_verified", "incorrect_finding", "accepted_architecture"} or
                record["proposed_status"] not in {"resolved", "dismissed"} or
                not any(note.get("body") in _technical_bodies(record) and
                        note.get("author", {}).get("id") == actor for note in discussion["notes"])):
            raise PolicyDenied("technical response and closure evidence are required")
        if discussion["notes"][0].get("resolved") is True:
            return {"status": "ALREADY_RESOLVED"}
        digest = self._prepare_discussion_write("resolve_discussion", state, context, discussion, actor, reference)
        if self.before_operation_write is not None:
            self.before_operation_write()
        self._check_project_policy(state)
        if self.dry_run:
            return {"status": "ALLOWED", "discussion_id": record["discussion_id"]}
        result = self.gateway.resolve_discussion(project_id, mr_iid, record["discussion_id"],
                                                 _expected_revision(state["git_snapshot"]),
                                                 expected_discussion_sha256=digest)
        fresh = self._read_written_discussion(project_id, mr_iid, record["discussion_id"])
        if fresh["notes"][0].get("resolved") is not True:
            raise UnknownWriteOutcome("discussion resolution could not be verified; reconcile before retry")
        return {"status": "RESOLVED", "result": result}

    def _follow_up_action(self, finding_id: str, project_id: int, mr_iid: int,
                          body: str, *, resolve: bool) -> dict:
        # Reuse the trusted append-only repository; no new resolution snapshot is fabricated.
        history = self.repository.list_history(project_id, mr_iid)
        if history.status != "READY" or history.latest is None or history.duplicate_note_ids:
            raise PolicyDenied("trusted unique follow-up Review State is required")
        state = history.latest.value
        self._check_selected_state(state)
        try:
            body = prepare_follow_up_reply(state, finding_id, body)
        except StateError as exc:
            raise PolicyDenied(str(exc)) from exc
        finding = next(item for item in state["findings"] if item["id"] == finding_id)
        context = self._context(project_id, mr_iid)
        reference = self._require("resolve_discussion" if resolve else "reply_to_discussion",
                      project_id, mr_iid, context["target_branch"])
        actor = self.identity_policy.authorize("discussion_writer", project_id, self.gateway)
        if not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), state["git_snapshot"]):
            raise PolicyDenied("follow-up revision changed")
        discussion = self.gateway.get_discussion(project_id, mr_iid, finding["discussion_id"])
        records = [item for item in state.get("publication_records", [])
                   if item["finding_id"] == finding_id and item["discussion_id"] == finding["discussion_id"]]
        notes = discussion.get("notes", [])
        if (discussion.get("id") != finding["discussion_id"] or len(records) != 1 or not notes or
                notes[0].get("id") != records[0]["note_id"] or
                notes[0].get("author", {}).get("id") not in self.identity_policy.review_publisher_ids or
                f"<!-- UER-PUB/v1:{records[0]['fingerprint']} -->" not in notes[0].get("body", "")):
            raise PolicyDenied("original finding note and publication record disagree")
        marker = f"<!-- UER-RES/v1:{state['snapshot_id']}:{finding_id} -->"
        matches = [note for note in notes if marker in note.get("body", "")]
        if len(matches) > 1 or any(note.get("body") != body or note.get("author", {}).get("id") != actor
                                   for note in matches):
            raise PolicyDenied("duplicate or untrusted follow-up response marker")
        # Only system notes already present when this follow-up completed can be ignored.
        completed = datetime.fromisoformat(state["reviewer"]["completed_at"].replace("Z", "+00:00"))
        for note in notes[1:]:
            if note in matches:
                continue
            try:
                updated = datetime.fromisoformat(note["updated_at"].replace("Z", "+00:00"))
            except (KeyError, TypeError, ValueError) as exc:
                raise PolicyDenied("discussion contains an unassessed reply") from exc
            if note.get("system") is not True or updated > completed:
                raise PolicyDenied("discussion changed after follow-up review")
        if not resolve:
            if matches:
                return {"status": "ALREADY_REPLIED", "note_id": matches[0]["id"]}
            digest = self._prepare_discussion_write("reply_to_discussion", state, context, discussion, actor, reference)
            if self.before_operation_write is not None:
                self.before_operation_write()
            self._check_project_policy(state)
            if self.dry_run:
                return {"status": "ALLOWED", "discussion_id": finding["discussion_id"]}
            created = self.gateway.create_discussion_reply(project_id, mr_iid, finding["discussion_id"],
                                                           body, _expected_revision(state["git_snapshot"]),
                                                           expected_discussion_sha256=digest)
            fresh = self._read_written_discussion(project_id, mr_iid, finding["discussion_id"])
            exact = [note for note in fresh.get("notes", []) if marker in note.get("body", "")]
            if (len(exact) != 1 or exact[0].get("body") != body or
                    exact[0].get("author", {}).get("id") != actor or created.get("id") != exact[0]["id"]):
                raise UnknownWriteOutcome("follow-up reply read-after-write failed; reconcile before retry")
            return {"status": "REPLIED", "note_id": exact[0]["id"]}
        if not matches:
            raise PolicyDenied("verified follow-up reply is required before resolution")
        if notes[0].get("resolved") is True:
            return {"status": "ALREADY_RESOLVED"}
        digest = self._prepare_discussion_write("resolve_discussion", state, context, discussion, actor, reference)
        if self.before_operation_write is not None:
            self.before_operation_write()
        self._check_project_policy(state)
        if self.dry_run:
            return {"status": "ALLOWED", "discussion_id": finding["discussion_id"]}
        result = self.gateway.resolve_discussion(project_id, mr_iid, finding["discussion_id"],
                                                 _expected_revision(state["git_snapshot"]),
                                                 expected_discussion_sha256=digest)
        fresh = self._read_written_discussion(project_id, mr_iid, finding["discussion_id"])
        if fresh.get("id") != finding["discussion_id"] or fresh["notes"][0].get("resolved") is not True:
            raise UnknownWriteOutcome("follow-up resolution read-after-write failed; reconcile before retry")
        return {"status": "RESOLVED", "result": result}

    @staticmethod
    def _discussion_digest(discussion: dict) -> str:
        import json
        notes = [[note.get("id"), note.get("author", {}).get("id"), note.get("body"),
                  note.get("updated_at"), note.get("system") is True] for note in discussion.get("notes", [])]
        return hashlib.sha256(json.dumps(notes, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

    def _prepare_discussion_write(self, action: str, state: dict, context: dict,
                                  discussion: dict, actor: int, reference: str) -> str:
        project_id, mr_iid = state["project_id"], state["mr_iid"]
        self._before_write(action, project_id, mr_iid, context["target_branch"], reference, state)
        fresh = self.gateway.get_discussion(project_id, mr_iid, discussion["id"])
        if canonical_bytes(fresh) != canonical_bytes(discussion):
            raise PolicyDenied("discussion changed before write")
        if self.identity_policy.authorize("discussion_writer", project_id, self.gateway) != actor:
            raise PolicyDenied("discussion writer changed before write")
        # Recheck revocation after the discussion/identity reads.
        if self._require(action, project_id, mr_iid, context["target_branch"]) != reference:
            raise PolicyDenied("execution policy changed during operation")
        self._check_project_policy(state)
        return self._discussion_digest(fresh)

    @staticmethod
    def _check_project_policy(state: dict) -> None:
        if "project_policy" in state:
            try:
                verify_project_policy(state["project_policy"])
            except StateError as exc:
                raise PolicyDenied(str(exc)) from exc

    def _check_selected_state(self, state: dict) -> None:
        self._check_project_policy(state)
        if self.expected_state_id is not None and state["snapshot_id"] != self.expected_state_id:
            raise PolicyDenied("Review State changed from selected snapshot")

    def _read_written_discussion(self, project_id: int, mr_iid: int, discussion_id: str) -> dict:
        try:
            fresh = self.gateway.get_discussion(project_id, mr_iid, discussion_id)
            if (not isinstance(fresh, dict) or fresh.get("id") != discussion_id or
                    not isinstance(fresh.get("notes"), list) or not fresh["notes"]):
                raise ValueError("incomplete discussion readback")
            return fresh
        except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
            raise UnknownWriteOutcome("discussion reread unavailable; reconcile before retry") from exc

    def _before_write(self, action: str, project_id: int, mr_iid: int,
                      target: str, reference: str, state: dict) -> None:
        self._check_selected_state(state)
        if self._require(action, project_id, mr_iid, target) != reference:
            raise PolicyDenied("execution policy changed during operation")
        latest = self.repository.list_history(project_id, mr_iid)
        if (latest.status != "READY" or latest.latest is None or latest.duplicate_note_ids or
                latest.latest.snapshot_id != state["snapshot_id"]):
            raise PolicyDenied("Review State changed before write")
        allow_target_tip_drift = action == "approve_mr" and self._reviewed_approval_target(state) == target
        if not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), state["git_snapshot"],
                                 allow_target_tip_drift=allow_target_tip_drift):
            raise PolicyDenied("MR revision changed before write")
        self._check_project_policy(state)

    def _reviewed_approval_target(self, state: dict) -> str | None:
        # Legacy snapshots and signed autonomous operations retain the exact-tip gate.
        return state.get("git_snapshot", {}).get("target_branch") if self.mode == "interactive" else None

    def _approval_quality(self, quality: dict, state: dict, target: str, actor: int) -> None:
        if (not isinstance(quality, dict) or not isinstance(quality.get("approved_by"), list) or
                not isinstance(quality.get("draft"), bool)):
            raise PolicyDenied("GitLab approval context is incomplete")
        git = state["git_snapshot"]
        gates = self._approval_gates()
        if (not isinstance(quality, dict) or quality.get("source") != "gitlab-api" or
                quality.get("project_id") != state["project_id"] or quality.get("mr_iid") != state["mr_iid"] or
                quality.get("head_sha") != git["head_sha"] or
                (self._reviewed_approval_target(state) is None and
                 quality.get("target_branch_head_sha") != git["target_branch_head_sha"]) or
                quality.get("diff_version_id") != git["diff_version_id"] or
                quality.get("target_branch") != target or quality.get("actor_id") != actor or
                quality.get("state") != "opened" or quality.get("approval_ready") is not True or
                quality.get("constraints_verified") is not True or
                quality.get("reauthentication_required") is not False or
                (quality.get("can_approve") is not True and actor not in quality.get("approved_by", [])) or
                not isinstance(quality.get("approved_by"), list) or
                any(type(user_id) is not int or user_id <= 0 for user_id in quality["approved_by"]) or
                (quality.get("draft") is not False and not gates["allow_draft"])):
            raise PolicyDenied("GitLab approval constraints are incomplete or block approval")
        # API facts cannot establish the reviewer's coverage or normative quality gates.
        # Required linked findings must also be closed in the current full discussion read.
        if gates["require_pipeline"]:
            pipeline = quality.get("pipeline")
            if (not isinstance(pipeline, dict) or pipeline.get("sha") != git["head_sha"] or
                    pipeline.get("status") != "success"):
                raise PolicyDenied("required successful pipeline for reviewed HEAD is absent")

    def _approval_discussions(self, state: dict, context: dict) -> None:
        discussions = {item["id"]: item for item in context["discussions"]}
        for finding in state["findings"]:
            if finding["disposition"] != "Required Fix" or finding.get("discussion_id") is None:
                continue
            discussion = discussions.get(finding["discussion_id"], {})
            notes = [note for note in discussion.get("notes", []) if note.get("resolvable") is True]
            if not notes or any(note.get("resolved") is not True for note in notes):
                raise PolicyDenied("required finding discussion is not resolved")
            records = [record for record in state.get("resolution_records", [])
                       if record["finding_id"] == finding["id"] and record["discussion_id"] == finding["discussion_id"]]
            if records:
                # Reuse the existing exact reply ID/timestamp/body-hash bindings and evidence checks.
                self._resolution(records[-1]["id"], state["project_id"], state["mr_iid"],
                                 allow_target_tip_drift=self._reviewed_approval_target(state) is not None)
                continue
            completed = datetime.fromisoformat(state["reviewer"]["completed_at"].replace("Z", "+00:00"))
            marker = f"<!-- UER-RES/v1:{state['snapshot_id']}:{finding['id']} -->"
            for note in discussion.get("notes", [])[1:]:
                text = note.get("body", "")
                if text.endswith(marker) and note.get("author", {}).get("id") in self.identity_policy.discussion_writer_ids:
                    try:
                        if prepare_follow_up_reply(state, finding["id"], text[:-len(marker)].rstrip()) == text:
                            continue
                    except StateError:
                        pass
                try:
                    updated = datetime.fromisoformat(note["updated_at"].replace("Z", "+00:00"))
                except (KeyError, TypeError, ValueError) as exc:
                    raise PolicyDenied("required discussion has unassessed replies") from exc
                if updated > completed:
                    raise PolicyDenied("required discussion changed after review")

    def approve_mr(self, project_id: int, mr_iid: int) -> dict:
        context = self._context(project_id, mr_iid)
        reference = self._require("approve_mr", project_id, mr_iid, context["target_branch"])
        actor = self.identity_policy.authorize("mr_approver", project_id, self.gateway)
        recovery = self.repository.list_history(project_id, mr_iid)
        if recovery.status != "READY" or recovery.latest is None or recovery.duplicate_note_ids:
            raise PolicyDenied("current trusted unique Review State is required")
        state = recovery.latest.value
        self._check_selected_state(state)
        git = state["git_snapshot"]
        reviewed_target = self._reviewed_approval_target(state)
        if reviewed_target is not None and reviewed_target != context["target_branch"]:
            raise BatchRevisionChanged("MR targets a different branch than the review")
        approval_arguments = {"expected_target_branch": reviewed_target} if reviewed_target is not None else {}
        if (not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), git,
                                  allow_target_tip_drift=reviewed_target is not None) or
                state["reviewer"]["review_mode"] != "git_snapshot" or
                not self._project_policy_ready(state) or
                state["verdict"]["engineering"] != "Pass" or
                state["verdict"]["unconfirmed_areas"] or
                any(state["coverage"][key] for key in ("gaps", "limitations", "checks_not_performed")) or
                any(item["disposition"] == "Required Fix" and (item["evidence_level"] != "verified" or
                    not item["evidence_refs"]) for item in state["findings"]) or
                any(item["status"] == "open" and (item["disposition"] == "Required Fix" or
                    item["severity"] in {"P0", "P1"}) for item in state["findings"])):
            raise PolicyDenied("engineering review or coverage blocks approval")
        self._approval_discussions(state, context)
        quality = self.gateway.get_approval_context(project_id, mr_iid, **approval_arguments)
        self._approval_quality(quality, state, context["target_branch"], actor)
        self._before_write("approve_mr", project_id, mr_iid, context["target_branch"], reference, state)
        # Fresh API constraints immediately before POST; no cached approval decision is reused.
        quality = self.gateway.get_approval_context(project_id, mr_iid, **approval_arguments)
        self._approval_quality(quality, state, context["target_branch"], actor)
        self._approval_discussions(state, self._context(project_id, mr_iid))
        self._before_write("approve_mr", project_id, mr_iid, context["target_branch"], reference, state)
        if actor in quality["approved_by"]:
            return {"status": "ALREADY_APPLIED", "approved_by_user_id": actor, "head_sha": git["head_sha"]}
        if self.before_operation_write is not None:
            self.before_operation_write()
        self._check_project_policy(state)
        if self.dry_run:
            return {"status": "ALLOWED", "approved_by_user_id": actor, "head_sha": git["head_sha"]}
        # Expiration/revocation is checked again after the last network round trip.
        self._before_write("approve_mr", project_id, mr_iid, context["target_branch"], reference, state)
        try:
            self.gateway.approve_mr(project_id, mr_iid, _expected_revision(git), **approval_arguments)
        except (UnknownWriteOutcome, OSError, RuntimeError):
            # A server may have committed a POST even when the response was lost.
            pass
        try:
            fresh = self.gateway.get_approval_context(project_id, mr_iid, **approval_arguments)
            if (not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), git,
                                      allow_target_tip_drift=reviewed_target is not None) or
                    fresh.get("target_branch") != context["target_branch"] or
                    fresh.get("head_sha") != git["head_sha"] or fresh.get("actor_id") != actor or
                    fresh.get("approval_ready") is not True or actor not in fresh.get("approved_by", [])):
                raise UnknownWriteOutcome("approval read-after-write is inconclusive; reconcile before retry")
        except (OSError, ValueError, RuntimeError) as exc:
            raise UnknownWriteOutcome("approval read-after-write is inconclusive; reconcile before retry") from exc
        return {"status": "EXECUTED_VERIFIED", "approved_by_user_id": actor, "head_sha": git["head_sha"]}

    @property
    def mode(self) -> str:
        return self._mode

    def _project_policy_ready(self, state: dict) -> bool:
        status = state["reviewer"]["policy_status"]
        if status == "missing" and self.mode == "interactive":
            return not any(state["coverage"][key] for key in ("gaps", "limitations", "checks_not_performed"))
        return status == "valid"

    def _approval_gates(self) -> dict:
        if self.mode == "interactive":
            return {"allow_draft": False, "require_pipeline": True}
        return self.authority.verify(self.envelope).get("approval_gates", {"allow_draft": False, "require_pipeline": True})

    def _resolution_body(self, record: dict, project_id: int) -> str:
        language = None if self.mode == "interactive" else self.authority.verify(self.envelope).get("comment_language")
        return render_resolution(record, comment_language(project_id, language))

    def _accept_publication_state(self, state: dict) -> None:
        self._expected_batch_state = self._state_binding(state)
        self._assert_batch_binding()

    @staticmethod
    def _state_binding(state: dict | None) -> dict:
        return {"snapshot_id": state["snapshot_id"] if state else None,
                "sha256": hashlib.sha256(canonical_bytes(state)).hexdigest()}

    def _batch_state(self, project_id: int, mr_iid: int) -> dict:
        history = self.repository.list_history(project_id, mr_iid)
        if history.status == "INCONCLUSIVE" or history.duplicate_note_ids:
            raise PolicyDenied("trusted unique Review State history is required")
        state = history.latest.value if history.latest else None
        return self._state_binding(state)

    def _batch_revision_and_actor(self, project_id: int, mr_iid: int) -> tuple[dict, dict]:
        trusted = getattr(self.gateway, "trusted_context", None)
        if isinstance(trusted, McpTrustedContext) and (project_id, mr_iid) == (trusted.project_id, trusted.mr_iid):
            observed = trusted.read()
            return observed["revision"], observed["user"]
        return self.gateway.get_mr_snapshot(project_id, mr_iid), self.gateway.get_current_user()

    def _assert_batch_binding(self) -> None:
        batch = self._active_batch
        if batch is None:
            raise PolicyDenied("an active confirmed interactive batch is required")
        project_id, mr_iid = batch["project_id"], batch["mr_iid"]
        if batch.get("project_policy") is not None:
            self._check_project_policy({"project_policy": batch["project_policy"]})
        context = self._context(project_id, mr_iid)
        if context["target_branch"] != batch["target_branch"]:
            raise BatchRevisionChanged("target_branch changed since preview")
        revision, actor = self._batch_revision_and_actor(project_id, mr_iid)
        confirmed_revision = batch["revision"]
        if "approval_target_branch" in batch:
            revision = {key: value for key, value in revision.items() if key != "target_branch_head_sha"}
            confirmed_revision = {key: value for key, value in confirmed_revision.items()
                                  if key != "target_branch_head_sha"}
        if canonical_bytes(revision) != canonical_bytes(confirmed_revision):
            fields = ("base_sha", "start_sha", "head_sha", "target_branch_head_sha", "diff_version_id")
            changed = [key for key in fields
                       if canonical_bytes(revision.get(key)) != canonical_bytes(confirmed_revision.get(key))]
            raise BatchRevisionChanged("MR revision changed since preview" + (": " + ", ".join(changed) if changed else ""))
        if actor != batch["actor"] or self._batch_state(project_id, mr_iid) != self._expected_batch_state:
            raise PolicyDenied("interactive batch actor or Review State changed")

    @staticmethod
    def _normalize_operations(project_id: int, mr_iid: int, operations: list[dict]) -> list[dict]:
        if not isinstance(operations, list) or not operations or len(operations) > 50:
            raise PolicyDenied("a bounded nonempty operation batch is required")
        allowed = {"publish_p3": {"action", "plan", "selected"},
                   "save_review_state": {"action", "state"}, "publish": {"action", "plan", "selected"},
                   "reply_to_discussion": {"action", "finding_id", "body"},
                   "reply_to_remaining_defect": {"action", "finding_id"},
                   "reply_to_verified_fix": {"action", "finding_id"},
                   "resolve_verified_fix": {"action", "finding_id"},
                   "resolve_discussion": {"action", "finding_id", "body"}, "approve_mr": {"action"}}
        result = copy.deepcopy(operations)
        for operation in result:
            if not isinstance(operation, dict) or operation.get("action") not in allowed:
                raise PolicyDenied("unsupported interactive operation")
            action = operation["action"]
            permitted = allowed[action]
            if not set(operation) <= permitted or not (permitted - {"body"}) <= set(operation):
                raise PolicyDenied("interactive operation payload is incomplete or unknown")
            if "finding_id" in permitted and (
                    not isinstance(operation["finding_id"], str) or not operation["finding_id"] or
                    ("body" in operation and not isinstance(operation["body"], str))):
                raise PolicyDenied("discussion operation requires an exact finding and body")
            if action in {"save_review_state", "publish", "publish_p3"}:
                value = operation["state" if action == "save_review_state" else "plan"]
                if not isinstance(value, dict) or (value.get("project_id"), value.get("mr_iid")) != (project_id, mr_iid):
                    raise PolicyDenied("operation payload differs from selected project/MR")
            if action in {"publish", "publish_p3"} and (not isinstance(operation["selected"], list) or
                    not all(isinstance(item, str) for item in operation["selected"])):
                raise PolicyDenied("publication requires an exact fingerprint selection")
        if any(operation["action"] == "approve_mr" for operation in result) and len(result) != 1:
            raise PolicyDenied("approval requires a separate singleton confirmation")
        return result

    def _dispatch(self, project_id: int, mr_iid: int, operation: dict):
        action = operation["action"]
        try:
            if action == "save_review_state":
                return self.save_review_state(operation["state"])
            if action == "publish":
                return self.publish(operation["plan"], selected=tuple(operation["selected"]))
            if action == "publish_p3":
                return self._publish(operation["plan"], selected=tuple(operation["selected"]), explicit_p3=True)
            if action == "approve_mr":
                return self.approve_mr(project_id, mr_iid)
            if action == "reply_to_remaining_defect":
                return self.reply_to_discussion(operation["finding_id"], project_id, mr_iid, remaining_defect_only=True)
            if action == "reply_to_verified_fix":
                return self.reply_to_discussion(operation["finding_id"], project_id, mr_iid, fixed_only=True)
            if action == "resolve_verified_fix":
                return self.resolve_discussion(operation["finding_id"], project_id, mr_iid, fixed_only=True)
            method = self.reply_to_discussion if action == "reply_to_discussion" else self.resolve_discussion
            return method(operation["finding_id"], project_id, mr_iid, follow_up_body=operation.get("body"))
        except McpCapabilityMissing as exc:
            raise McpCapabilityMissing(action, exc.tool) from exc

    def _describe_operation(self, project_id: int, mr_iid: int, operation: dict) -> dict:
        """Exact user-visible write payloads, including marker and resolution target."""
        action = operation["action"]
        if action in {"publish", "publish_p3"}:
            return {"comments": [{"finding_id": item["finding_id"], "fingerprint": item["fingerprint"],
                                  "body": item["body"] + "\n\n<!-- UER-PUB/v1:" + item["fingerprint"] + " -->",
                                  "old_path": item["old_path"], "new_path": item["new_path"],
                                  "old_line": item["old_line"], "new_line": item["new_line"]}
                                 for item in operation["plan"]["items"] if item["fingerprint"] in operation["selected"]],
                    "consequence": "Append publication attempts/results to Review State; publish or reconcile selected findings."}
        if action == "save_review_state":
            return {"snapshot_id": operation["state"]["snapshot_id"], "consequence": "Append immutable Review State to local storage; no GitLab note or notification."}
        if action == "approve_mr":
            return {"consequence": "Approve the exact reviewed revision as the displayed GitLab actor."}
        history = self.repository.list_history(project_id, mr_iid)
        if history.latest is None:
            raise PolicyDenied("trusted Review State is required")
        state = history.latest.value
        if operation.get("body") is not None:
            finding = next((item for item in state["findings"] if item["id"] == operation["finding_id"]), None)
            if finding is None:
                raise PolicyDenied("selected finding is absent")
            discussion_id = finding["discussion_id"]
            body = prepare_follow_up_reply(state, finding["id"], operation["body"])
        else:
            record = next((item for item in state.get("resolution_records", []) if item["id"] == operation["finding_id"]), None)
            if record is None:
                raise PolicyDenied("validated resolution record is required")
            if action == "resolve_discussion" and (record["technical"]["result"] not in {"fixed_verified", "incorrect_finding", "accepted_architecture"} or record["proposed_status"] not in {"resolved", "dismissed"}):
                raise PolicyDenied("validated closure evidence is required")
            discussion_id = record["discussion_id"]
            body = self._resolution_body(record, project_id)
        if action in _RESOLVE_REPLIES:
            return {"discussion_id": discussion_id, "body": None,
                    "consequence": "Resolve the verified finding discussion."}
        return {"discussion_id": discussion_id, "body": body, "consequence": "Append a verified technical reply."}

    def prepare_batch(self, project_id: int, mr_iid: int, operations: list[dict]) -> dict:
        """Read-only JSON preview; execution still needs scoped parent authorization."""
        if self.mode != "interactive" or self._active_batch is not None:
            raise PolicyDenied("interactive preview cannot replace autonomous execution or an active batch")
        if self.envelope is not None or self.policy_source is not None:
            raise PolicyDenied("interactive execution cannot ignore a supplied signed policy")
        operations = self._normalize_operations(project_id, mr_iid, operations)
        self._prepared_batch = None
        context = self._context(project_id, mr_iid)
        latest = self.repository.list_history(project_id, mr_iid).latest
        policy_state = next((operation["state"] for operation in operations
                             if operation["action"] == "save_review_state"), latest.value if latest else {})
        self._check_project_policy(policy_state)
        revision, actor = self._batch_revision_and_actor(project_id, mr_iid)
        preview = {"project_policy": copy.deepcopy(policy_state.get("project_policy")), "mode": "interactive", "batch_id": uuid.uuid4().hex,
                   "project_id": project_id, "mr_iid": mr_iid, "target_branch": context["target_branch"],
                   "revision": copy.deepcopy(revision), "actor": copy.deepcopy(actor),
                   "selected_review_state": self._batch_state(project_id, mr_iid),
                   "operations": operations, "checks": [], "payloads": [], "discussions": {}}
        if operations[0]["action"] == "approve_mr":
            reviewed_target = self._reviewed_approval_target(policy_state)
            if reviewed_target is not None:
                if reviewed_target != context["target_branch"]:
                    raise BatchRevisionChanged("MR targets a different branch than the review")
                preview["approval_target_branch"] = reviewed_target
        # Simulate only append-only state persistence in a temporary memory backend.
        # Subsequent checks are explicitly CONDITIONAL on that real write succeeding.
        from uer_state import MemoryNoteBackend, ReviewStateRepository
        original_repo = self.repository
        simulated = original_repo
        if any(operation["action"] == "save_review_state" for operation in operations):
            simulated = ReviewStateRepository(MemoryNoteBackend())
            for state in original_repo.list_history(project_id, mr_iid).history:
                simulated.save_snapshot(state.value)
        previous_dry_run = self.dry_run
        self.repository = simulated
        self._active_batch = preview
        self._expected_batch_state = preview["selected_review_state"]
        self.dry_run = True
        prior_replies = set()
        state_dependency = None
        try:
            for index, operation in enumerate(operations):
                payload = self._describe_operation(project_id, mr_iid, operation)
                preview["payloads"].append(payload)
                if payload.get("discussion_id") is not None:
                    discussion_id = payload["discussion_id"]
                    preview["discussions"].setdefault(discussion_id, self.gateway.get_discussion(project_id, mr_iid, discussion_id))
                check = {"operation": index, "status": "CONDITIONAL" if state_dependency is not None else "ALLOWED"}
                if state_dependency is not None:
                    check.update(depends_on=state_dependency, reason="Real Review State persistence must succeed; technical gates rerun before write.")
                try:
                    result = self._dispatch(project_id, mr_iid, operation)
                    check["result"] = result
                    if isinstance(result, list) and any(item["status"] not in {"ALLOWED", "ALREADY_PUBLISHED", "RECOVERED", "SKIPPED", "UNKNOWN_POST_OUTCOME"} for item in result):
                        raise PolicyDenied("publication preflight blocked: " + str(result))
                    if isinstance(result, list) and any(item["status"] == "UNKNOWN_POST_OUTCOME" for item in result):
                        check.update(status="RECONCILIATION_REQUIRED", reason="Prior POST outcome is unknown; execution reconciles and never blindly retries.")
                except PolicyDenied as exc:
                    key = (_RESOLVE_REPLIES.get(operation["action"]), operation.get("finding_id"), operation.get("body"))
                    if (key not in prior_replies or
                            str(exc) not in {"verified follow-up reply is required before resolution", "technical response and closure evidence are required"}):
                        raise
                    check.update(status="CONDITIONAL", reason="Verified technical reply must exist; closure gates rerun after the preceding reply.")
                preview["checks"].append(check)
                if operation["action"] in _RESOLVE_REPLIES.values():
                    prior_replies.add((operation["action"], operation["finding_id"], operation.get("body")))
                if operation["action"] == "save_review_state":
                    simulated.save_snapshot(operation["state"])
                    self._expected_batch_state = self._batch_state(project_id, mr_iid)
                    state_dependency = index
        finally:
            self.repository = original_repo
            self._active_batch = None
            self._expected_batch_state = None
            self.dry_run = previous_dry_run
        self._prepared_batch = copy.deepcopy(preview)
        return preview

    def execute_batch(self, preview: dict | str, *, user_confirmed: bool = False,
                      review_authorized: bool = False) -> list:
        """Consume one bound preview, passed in full or by ID from this executor.

        The parent may assert review_authorized only for a trusted user request
        covering State persistence, automatic finding publication, canonical
        replies about verified remaining defects and verified-fix closure.
        Explicit P3 publication, generic discussion actions and approval
        require user_confirmed.
        Neither boolean proves a chat conversation or is inferred from GitLab.
        An execution failure consumes the preview; reconcile before preparing another.
        """
        if self.mode != "interactive" or (user_confirmed is not True and review_authorized is not True):
            raise PolicyDenied("trusted review authorization or explicit batch confirmation is required")
        if self._active_batch is not None or self._prepared_batch is None:
            raise PolicyDenied("interactive preview is unknown, modified or already consumed")
        matches = (preview == self._prepared_batch["batch_id"] if isinstance(preview, str) else
                   canonical_bytes(preview) == canonical_bytes(self._prepared_batch))
        if not matches:
            raise PolicyDenied("interactive preview is unknown, modified or already consumed")
        batch = self._prepared_batch
        review_actions = {"save_review_state", "publish", "reply_to_remaining_defect",
                          "reply_to_verified_fix", "resolve_verified_fix"}
        if user_confirmed is not True and any(operation["action"] not in review_actions
                                               for operation in batch["operations"]):
            raise PolicyDenied("this operation requires confirmation of the exact interactive batch")
        self._prepared_batch = None
        self._active_batch = batch
        self._expected_batch_state = batch["selected_review_state"]
        results = []
        try:
            self._assert_batch_binding()
            project_id, mr_iid = batch["project_id"], batch["mr_iid"]
            for discussion_id, expected in batch["discussions"].items():
                if canonical_bytes(self.gateway.get_discussion(project_id, mr_iid, discussion_id)) != canonical_bytes(expected):
                    raise PolicyDenied("discussion changed since confirmed preview")
            for operation in batch["operations"]:
                self._assert_batch_binding()
                result = self._dispatch(project_id, mr_iid, operation)
                results.append(result)
                if operation["action"] == "save_review_state":
                    self._expected_batch_state = self._state_binding(operation["state"])
                # Never advance a related batch after a partial/unknown publication.
                if isinstance(result, list) and any(item["status"] not in {"PUBLISHED", "RECOVERED", "ALREADY_PUBLISHED", "SKIPPED"} for item in result):
                    break
                self._assert_batch_binding()
            return results
        finally:
            self._active_batch = None
            self._expected_batch_state = None
