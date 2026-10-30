"""Narrow, fail-closed parent workflow for policy-authorized GitLab writes."""

import hashlib
from datetime import datetime

from uer_resolution.service import prepare_follow_up_reply
from uer_state.model import StateError

from uer_publication.service import ControlledPublisher, _context_matches, validate_plan
from uer_publication.comments import CommentQualityError, comment_language, render_resolution
from uer_state.gitlab import ApprovalRequired
from uer_state.validation import RESOLUTION_VALIDATOR, SENSITIVE, validate_state

from .policy import PolicyAuthority, PolicyDenied


class _AutomaticPlanVerifier:
    def __init__(self, digest: str, selected: tuple[str, ...], reference: str) -> None:
        self.digest, self.selected, self.reference = digest, selected, reference

    def verify(self, digest: str, selected: tuple[str, ...], reference: str) -> bool:
        return (digest, selected, reference) == (self.digest, self.selected, self.reference)


def _revision_matches(snapshot: dict, git: dict) -> bool:
    return (snapshot.get("base_sha") == git["base_sha"] and
            snapshot.get("start_sha") == git["target_sha"] and
            snapshot.get("head_sha") == git["head_sha"] and
            snapshot.get("target_branch_head_sha") == git["target_branch_head_sha"] and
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
    """Construct only in a host process with a protected policy verification key."""

    def __init__(self, authority: PolicyAuthority, envelope: dict | None, gateway: object,
                 repository: object, state_writer: object, identity_policy: object) -> None:
        self.authority = authority
        self.envelope = envelope
        self.gateway = gateway
        self.repository = repository
        self.state_writer = state_writer
        self.identity_policy = identity_policy

    def _require(self, action: str, project_id: int, mr_iid: int, target: str) -> str:
        return self.authority.require_automatic(self.envelope, action, project_id, mr_iid, target)

    def _context(self, project_id: int, mr_iid: int) -> dict:
        context = self.gateway.get_review_context(project_id, mr_iid)
        if (not isinstance(context, dict) or context.get("project_id") != project_id or
                context.get("mr_iid") != mr_iid or context.get("diff", {}).get("complete") is not True):
            raise PolicyDenied("complete current MR context is required")
        return context

    def save_review_state(self, value: dict) -> object:
        state = validate_state(value)
        context = self._context(*state.mr)
        self._require("save_review_state", *state.mr, context["target_branch"])
        if not _revision_matches(self.gateway.get_mr_snapshot(*state.mr), state.value["git_snapshot"]):
            raise PolicyDenied("review state is stale")
        return self.state_writer.persist(state.value, action="persist_review_state")

    def publish(self, plan: dict, *, selected: tuple[str, ...]) -> list[dict]:
        validate_plan(plan)
        context = self._context(plan["project_id"], plan["mr_iid"])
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
        if (review["reviewer"]["review_mode"] != "git_snapshot" or
                review["reviewer"]["policy_status"] != "valid" or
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
            if item["disposition"] == "Opportunity":
                raise PolicyDenied("opportunities are not automatic publication candidates")
            if action == "publish_recommendation" and (item["severity"] not in {"P1", "P2"} or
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
                                        _AutomaticPlanVerifier(plan["plan_digest"], selected, reference))
        return publisher.publish(plan, selected_fingerprints=selected,
                                 approval_reference=reference, action="publish_inline_discussions")

    def _resolution(self, record_id: str, project_id: int, mr_iid: int):
        history = self.repository.list_history(project_id, mr_iid)
        if history.status != "READY" or history.latest is None:
            raise PolicyDenied("trusted Review State is required")
        state = history.latest.value
        record = next((item for item in state.get("resolution_records", []) if item.get("id") == record_id), None)
        if record is None or list(RESOLUTION_VALIDATOR.iter_errors(record)):
            raise PolicyDenied("validated resolution record is required")
        finding = next((item for item in state["findings"] if item["id"] == record["finding_id"]), None)
        if finding is None or finding["discussion_id"] != record["discussion_id"]:
            raise PolicyDenied("resolution is not linked to current finding")
        git = state["git_snapshot"]
        if (record["git_snapshot"]["head_sha"] != git["head_sha"] or
                record["git_snapshot"]["target_sha"] != git["target_sha"] or
                record["git_snapshot"]["diff_version_id"] != git["diff_version_id"] or
                record["git_snapshot"]["policy_revision"] != git["policy_revision"] or
                record["needs_information"] or record["limitations"] or record["exception_proposal"] is not None or
                record["technical"]["result"] == "inconclusive" or
                record["intent"] in {"question", "unclear", "conflicting"} or
                not record["technical"]["previous_evidence_checked"] or
                not record["technical"]["policy_checked"] or
                not record["technical"]["checks"] or not record["evidence_refs"]):
            raise PolicyDenied("technical resolution lacks current verified evidence or requires human risk decision")
        context = self._context(project_id, mr_iid)
        if not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), git):
            raise PolicyDenied("resolution is stale")
        discussion = self.gateway.get_discussion(project_id, mr_iid, record["discussion_id"])
        notes = discussion.get("notes", [])
        expected_bodies = _technical_bodies(record)
        versions = {note.get("id"): (note.get("updated_at"), hashlib.sha256(note.get("body", "").encode()).hexdigest())
                    for note in notes[1:] if not (note.get("body") in expected_bodies and
                    note.get("author", {}).get("id") in self.identity_policy.discussion_writer_ids)}
        if (discussion.get("id") != record["discussion_id"] or
                {item["id"]: (item["updated_at"], item["body_sha256"]) for item in record["reply_versions"]} != versions):
            raise PolicyDenied("discussion changed after technical assessment")
        return state, record, discussion, context

    def reply_to_discussion(self, record_id: str, project_id: int, mr_iid: int, *,
                            follow_up_body: str | None = None) -> dict:
        if follow_up_body is not None:
            return self._follow_up_action(record_id, project_id, mr_iid, follow_up_body, resolve=False)
        state, record, discussion, context = self._resolution(record_id, project_id, mr_iid)
        self._require("reply_to_discussion", project_id, mr_iid, context["target_branch"])
        actor = self.identity_policy.authorize("discussion_writer", project_id, self.gateway)
        marker = f"<!-- UER-RES/v1:{record_id} -->"
        matches = [note for note in discussion["notes"] if marker in note.get("body", "")]
        if len(matches) > 1:
            raise PolicyDenied("duplicate technical response marker")
        if matches:
            if matches[0].get("body") not in _technical_bodies(record) or matches[0].get("author", {}).get("id") != actor:
                raise PolicyDenied("technical response marker is not trusted")
            return {"status": "ALREADY_REPLIED", "note_id": matches[0]["id"]}
        policy = self.authority.verify(self.envelope)
        body = render_resolution(record, comment_language(project_id, policy.get("comment_language")))
        if len(body) > 4096 or SENSITIVE.search(body):
            raise PolicyDenied("technical reply content is unsafe")
        created = self.gateway.create_discussion_reply(project_id, mr_iid, record["discussion_id"], body,
                                                       _expected_revision(state["git_snapshot"]))
        fresh = self.gateway.get_discussion(project_id, mr_iid, record["discussion_id"])
        exact = [note for note in fresh.get("notes", []) if note.get("body") == body and note.get("author", {}).get("id") == actor]
        if len(exact) != 1 or created.get("id") != exact[0]["id"]:
            raise PolicyDenied("technical reply POST could not be verified")
        return {"status": "REPLIED", "note_id": exact[0]["id"]}

    def resolve_discussion(self, record_id: str, project_id: int, mr_iid: int, *,
                           follow_up_body: str | None = None) -> dict:
        if follow_up_body is not None:
            return self._follow_up_action(record_id, project_id, mr_iid, follow_up_body, resolve=True)
        state, record, discussion, context = self._resolution(record_id, project_id, mr_iid)
        self._require("resolve_discussion", project_id, mr_iid, context["target_branch"])
        actor = self.identity_policy.authorize("discussion_writer", project_id, self.gateway)
        if (record["technical"]["result"] not in {"fixed_verified", "incorrect_finding", "accepted_architecture"} or
                record["proposed_status"] not in {"resolved", "dismissed"} or
                not any(note.get("body") in _technical_bodies(record) and
                        note.get("author", {}).get("id") == actor for note in discussion["notes"])):
            raise PolicyDenied("technical response and closure evidence are required")
        if discussion["notes"][0].get("resolved") is True:
            return {"status": "ALREADY_RESOLVED"}
        result = self.gateway.resolve_discussion(project_id, mr_iid, record["discussion_id"],
                                                 _expected_revision(state["git_snapshot"]))
        fresh = self.gateway.get_discussion(project_id, mr_iid, record["discussion_id"])
        if fresh["notes"][0].get("resolved") is not True:
            raise PolicyDenied("discussion resolution could not be verified")
        return {"status": "RESOLVED", "result": result}

    def _follow_up_action(self, finding_id: str, project_id: int, mr_iid: int,
                          body: str, *, resolve: bool) -> dict:
        # Reuse the trusted append-only repository; no new resolution snapshot is fabricated.
        history = self.repository.list_history(project_id, mr_iid)
        if history.status != "READY" or history.latest is None or history.duplicate_note_ids:
            raise PolicyDenied("trusted unique follow-up Review State is required")
        state = history.latest.value
        try:
            body = prepare_follow_up_reply(state, finding_id, body)
        except StateError as exc:
            raise PolicyDenied(str(exc)) from exc
        finding = next(item for item in state["findings"] if item["id"] == finding_id)
        context = self._context(project_id, mr_iid)
        self._require("resolve_discussion" if resolve else "reply_to_discussion",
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
            created = self.gateway.create_discussion_reply(project_id, mr_iid, finding["discussion_id"],
                                                           body, _expected_revision(state["git_snapshot"]))
            fresh = self.gateway.get_discussion(project_id, mr_iid, finding["discussion_id"])
            exact = [note for note in fresh.get("notes", []) if marker in note.get("body", "")]
            if (len(exact) != 1 or exact[0].get("body") != body or
                    exact[0].get("author", {}).get("id") != actor or created.get("id") != exact[0]["id"]):
                raise PolicyDenied("follow-up reply read-after-write failed")
            return {"status": "REPLIED", "note_id": exact[0]["id"]}
        if not matches:
            raise PolicyDenied("verified follow-up reply is required before resolution")
        if notes[0].get("resolved") is True:
            return {"status": "ALREADY_RESOLVED"}
        result = self.gateway.resolve_discussion(project_id, mr_iid, finding["discussion_id"],
                                                 _expected_revision(state["git_snapshot"]))
        fresh = self.gateway.get_discussion(project_id, mr_iid, finding["discussion_id"])
        if fresh.get("id") != finding["discussion_id"] or fresh["notes"][0].get("resolved") is not True:
            raise PolicyDenied("follow-up resolution read-after-write failed")
        return {"status": "RESOLVED", "result": result}

    def approve_mr(self, project_id: int, mr_iid: int) -> dict:
        context = self._context(project_id, mr_iid)
        self._require("approve_mr", project_id, mr_iid, context["target_branch"])
        actor = self.identity_policy.authorize("mr_approver", project_id, self.gateway)
        recovery = self.repository.load_latest(project_id, mr_iid)
        if recovery.status != "READY" or recovery.latest is None:
            raise PolicyDenied("current trusted Review State is required")
        state = recovery.latest.value
        git = state["git_snapshot"]
        if (not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), git) or
                state["reviewer"]["review_mode"] != "git_snapshot" or
                state["reviewer"]["policy_status"] != "valid" or
                state["verdict"]["engineering"] != "Pass" or
                state["verdict"]["unconfirmed_areas"] or
                any(state["coverage"][key] for key in ("gaps", "limitations", "checks_not_performed")) or
                any(item["disposition"] == "Required Fix" and item["status"] == "open" for item in state["findings"])):
            raise PolicyDenied("engineering review or coverage blocks approval")
        quality = self.gateway.get_approval_context(project_id, mr_iid)
        if (not isinstance(quality, dict) or quality.get("source") != "gitlab-api" or
                quality.get("project_id") != project_id or quality.get("mr_iid") != mr_iid or
                quality.get("head_sha") != git["head_sha"] or
                quality.get("target_branch_head_sha") != git["target_branch_head_sha"] or
                quality.get("diff_version_id") != git["diff_version_id"] or
                quality.get("target_branch") != context["target_branch"] or
                quality.get("draft") is not False or
                quality.get("mandatory_rules_evaluated") is not True or
                quality.get("review_coverage_complete") is not True or
                quality.get("human_decisions_complete") is not True or
                quality.get("can_approve") is not True or
                quality.get("approval_rules_allow") is not True or
                quality.get("project_restrictions_allow") is not True or
                quality.get("unresolved_blocking_discussions") != [] or
                quality.get("required_ci_complete") is not True or
                not isinstance(quality.get("required_ci"), list) or not quality["required_ci"] or
                any(check.get("status") != "success" or not check.get("name")
                    for check in quality["required_ci"])):
            raise PolicyDenied("MR approval Quality Gates are incomplete")
        if not _revision_matches(self.gateway.get_mr_snapshot(project_id, mr_iid), git):
            raise PolicyDenied("MR revision changed before approval")
        result = self.gateway.approve_mr(project_id, mr_iid, _expected_revision(git))
        if result.get("approved_by_user_id") != actor or result.get("head_sha") != git["head_sha"]:
            raise PolicyDenied("MR approval outcome could not be verified")
        return result
