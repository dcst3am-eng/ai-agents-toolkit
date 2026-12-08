"""Deterministic gate between untrusted replies and Review State proposals.

Natural-language interpretation and technical assessment are separate inputs. This
module never interprets a comment as a command or treats a claim as evidence.
"""

import copy
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from uer_incremental import ContextRead, PlanResult
from uer_state import FileNoteBackend, MemoryNoteBackend, ReviewStateRepository, StateError
from uer_state.project_policy import verify_project_policy
from uer_state.validation import DECISION_VALIDATOR, RESOLUTION_VALIDATOR, canonical_bytes


INTENTS = {"fix_claim", "disagree", "correctness_explanation", "architecture_constraint",
           "debt", "defer", "risk_request", "question", "unclear", "conflicting", "recheck"}
RESULTS = {"fixed_verified", "incorrect_finding", "accepted_architecture",
           "defect_present", "inconclusive"}


@dataclass(frozen=True)
class Interpretation:
    """Reviewer interpretation of replies or a code-driven recheck."""

    reply_ids: tuple[int, ...]
    intent: str
    arguments: tuple[str, ...]


@dataclass(frozen=True)
class TechnicalAssessment:
    """Evidence Validation output bound to the exact planned snapshots."""

    result: str
    head_sha: str
    policy_revision: str
    evidence_refs: tuple[str, ...]
    checks: tuple[str, ...]
    counterarguments: tuple[str, ...]
    previous_evidence_checked: bool
    policy_checked: bool
    target_branch_head_sha: str = field(kw_only=True)
    limitations: tuple[str, ...] = ()
    requirements_verified: tuple[str, ...] = ()
    policy_context_digest: str | None = None
    remaining_details: tuple[str, ...] = ()


def propose_resolution(recovery, context: dict, plan_result: PlanResult, read: ContextRead,
                       finding_id: str, interpretation: Interpretation, technical: TechnicalAssessment,
                       verified_roles: Mapping[int, str] | None = None,
                       decision_reference: dict | None = None,
                       verified_decisions: Mapping[str, tuple[str, str]] | None = None,
                       review_triggers: tuple[str, ...] = ()) -> dict:
    """Build and validate a proposal. No state or external-system write occurs."""
    if recovery.status != "READY" or recovery.latest is None:
        raise StateError("trusted previous Review State required")
    old = recovery.latest.value
    if (old["project_id"], old["mr_iid"]) != (context["project_id"], context["mr_iid"]):
        raise StateError("foreign MR context")
    if plan_result.status != "READY" or plan_result.plan is None:
        raise StateError("ready incremental plan required")
    plan = plan_result.plan
    version = context["diff_version"]
    checked = plan.checked_shas
    if any((checked["diff_version_id"] != version["id"],
            checked["base_sha"] != version["base_sha"],
            checked["start_sha"] != version["target_sha"],
            checked["head_sha"] != version["head_sha"],
            checked["target_head_sha"] != context["current"]["target_head_sha"],
            checked["policy_revision"] != version["target_sha"])):
        raise StateError("plan and selected Git snapshot disagree")
    if (technical.head_sha != version["head_sha"] or technical.policy_revision != version["target_sha"] or
            technical.target_branch_head_sha != checked["target_head_sha"]):
        raise StateError("technical assessment is stale")
    if technical.policy_context_digest != checked.get("policy_context_digest"):
        raise StateError("technical assessment project policy context is stale")
    if interpretation.intent not in INTENTS or technical.result not in RESULTS:
        raise StateError("unsupported interpretation or technical result")
    if len(set(interpretation.reply_ids)) != len(interpretation.reply_ids):
        raise StateError("reply IDs must be unique")
    if not interpretation.reply_ids and interpretation.intent != "recheck":
        raise StateError("reply interpretation requires at least one reply")
    finding = next((item for item in old["findings"] if item["id"] == finding_id), None)
    if finding is None or not finding["discussion_id"]:
        raise StateError("finding has no linked discussion")
    discussion = next((item for item in context["discussions"] if item["id"] == finding["discussion_id"]), None)
    if discussion is None:
        raise StateError("linked discussion absent")
    notes = {note["id"]: note for note in discussion["notes"]}
    if not notes or len(notes) != len(discussion["notes"]) or any(reply_id not in notes for reply_id in interpretation.reply_ids):
        raise StateError("reply IDs missing or duplicated in discussion")
    expected_replies = {note["id"] for note in discussion["notes"][1:]}
    if set(interpretation.reply_ids) != expected_replies:
        raise StateError("all discussion replies must be considered")
    if any(not isinstance(arg, str) or not arg.strip() for arg in interpretation.arguments):
        raise StateError("arguments must be nonempty text")
    action = next((item.action for item in plan.findings if item.finding_id == finding_id), None)
    if action is None:
        raise StateError("finding absent from incremental plan")
    roles = verified_roles or {}
    if any(role not in {"developer", "reviewer", "risk_owner"} for role in roles.values()):
        raise StateError("unsupported verified role")
    actors = []
    for reply_id in interpretation.reply_ids:
        author = notes[reply_id]["author"]
        role = roles.get(author["id"], "unknown")
        actors.append({"reply_id": reply_id, "user_id": author["id"],
                       "username": author["username"], "role": role,
                       "role_verified": author["id"] in roles})

    complete = (read.snapshot_status == "consistent" and read.source_complete and
                all(read.sections_complete.get(section) is True for section in
                    ("summary", "versions", "commits", "diff", "discussions")) and
                not plan.coverage_gaps and technical.previous_evidence_checked and
                technical.policy_checked and bool(technical.checks) and
                bool(technical.evidence_refs) and not technical.limitations)
    if decision_reference is not None:
        if (decision_reference.get("target_sha") != version["target_sha"] or
                not decision_reference.get("applicability_evidence_refs")):
            raise StateError("decision reference lacks selected policy provenance or applicability evidence")
        # A path or rule ID alone cannot establish applicability.
        path = decision_reference.get("path", "")
        if not isinstance(path, str) or not path.startswith("docs/engineering/review-decisions/") or ".." in Path(path).parts:
            raise StateError("decision reference path is invalid")
        if (verified_decisions or {}).get(decision_reference.get("id")) != (path, version["target_sha"]):
            raise StateError("decision is not confirmed by trusted target-policy inventory")

    eligible = complete and interpretation.intent not in {"question", "unclear", "conflicting"}
    status = "open"
    if eligible and technical.result == "fixed_verified":
        status = "resolved"
    elif eligible and technical.result in {"incorrect_finding", "accepted_architecture"}:
        status = "dismissed"
    needs_info = not eligible or technical.result == "inconclusive"
    needs_approval = status != "open" or interpretation.intent in {"debt", "defer", "risk_request"}
    exception = None
    if technical.result == "defect_present" and interpretation.intent in {"debt", "defer", "risk_request"}:
        exception = {"kind": "risk_acceptance" if interpretation.intent == "risk_request" else "technical_debt",
                     "rationale": "; ".join(interpretation.arguments) or "Developer requests deferral",
                     "review_triggers": list(review_triggers), "task_ref": None, "target_date": None}
    reasons = [f"technical result: {technical.result}", f"planned action: {action}"]
    if not complete:
        reasons.append("complete current evidence and discussion history not established")
    if interpretation.intent in {"question", "unclear", "conflicting"}:
        reasons.append("reply interpretation cannot support closure")
    if technical.result == "defect_present":
        reasons.append("confirmed defect remains open")
    if decision_reference:
        reasons.append("decision applicability requires evidence; reference alone does not suppress finding")
    snapshot = {"diff_version_id": version["id"], "base_sha": version["base_sha"],
                "target_sha": version["target_sha"], "head_sha": version["head_sha"],
                "target_branch_head_sha": technical.target_branch_head_sha,
                "policy_revision": checked["policy_revision"]}
    if "policy_context_digest" in checked:
        snapshot["policy_context_digest"] = checked["policy_context_digest"]
    record = {"schema_version": 1, "id": "pending", "finding_id": finding_id,
              "discussion_id": discussion["id"], "reply_ids": list(interpretation.reply_ids),
              "reply_versions": [{"id": reply_id, "updated_at": notes[reply_id]["updated_at"],
                                  "body_sha256": hashlib.sha256(notes[reply_id]["body"].encode("utf-8")).hexdigest()}
                                 for reply_id in interpretation.reply_ids],
              "actors": actors, "git_snapshot": snapshot, "arguments": list(interpretation.arguments),
              "intent": interpretation.intent, "evidence_refs": list(technical.evidence_refs),
              "technical": {"result": technical.result, "plan_action": action,
                            "checks": list(technical.checks),
                            "counterarguments": list(technical.counterarguments),
                            "previous_evidence_checked": technical.previous_evidence_checked,
                            "policy_checked": technical.policy_checked},
              "needs_information": needs_info, "needs_human_approval": needs_approval,
              "proposed_status": status, "reasons": reasons,
              "limitations": list(technical.limitations) + list(plan.coverage_gaps),
              "exception_proposal": exception, "decision_reference": decision_reference,
              "approval": None}
    if technical.requirements_verified:
        record["technical"]["requirements_verified"] = list(technical.requirements_verified)
    if technical.remaining_details:
        record["technical"]["remaining_details"] = list(technical.remaining_details)
    record["id"] = "resolution-" + hashlib.sha256(canonical_bytes(record)).hexdigest()[:24]
    errors = list(RESOLUTION_VALIDATOR.iter_errors(record))
    if errors:
        raise StateError("invalid resolution proposal: " + errors[0].message)
    return record


def record_proposal(repo: ReviewStateRepository, recovery, context: dict, record: dict):
    """Append to fixture-backed Review State; repeat input returns existing snapshot."""
    if not isinstance(repo.backend, (MemoryNoteBackend, FileNoteBackend)):
        raise StateError("Phase 4.5 persistence supports fixture backends only")
    if recovery.status != "READY" or recovery.latest is None:
        raise StateError("trusted previous Review State required")
    latest = repo.load_latest(context["project_id"], context["mr_iid"])
    if latest.status != "READY" or latest.latest is None:
        raise StateError("trusted current Review State required")
    errors = list(RESOLUTION_VALIDATOR.iter_errors(record))
    if errors or record["approval"] is not None:
        raise StateError("invalid or approved resolution proposal")
    version = context["diff_version"]
    current_tip = context["current"]["target_head_sha"]
    if any((record["git_snapshot"]["head_sha"] != version["head_sha"],
            record["git_snapshot"]["target_sha"] != version["target_sha"],
            record["git_snapshot"]["base_sha"] != version["base_sha"],
            record["git_snapshot"]["diff_version_id"] != version["id"],
            record["git_snapshot"].get("target_branch_head_sha", current_tip) != current_tip,
            record["git_snapshot"]["policy_revision"] != version["target_sha"],
            record["git_snapshot"].get("policy_context_digest") != latest.latest.value.get("project_policy", {}).get("digest"))):
        raise StateError("resolution proposal is stale")
    discussion = next((item for item in context["discussions"] if item["id"] == record["discussion_id"]), None)
    if discussion is None or {note["id"] for note in discussion["notes"][1:]} != set(record["reply_ids"]):
        raise StateError("discussion replies changed; reanalyze before recording")
    current_versions = {note["id"]: (note["updated_at"], hashlib.sha256(note["body"].encode("utf-8")).hexdigest())
                        for note in discussion["notes"][1:]}
    if any(current_versions.get(item["id"]) != (item["updated_at"], item["body_sha256"])
           for item in record["reply_versions"]):
        raise StateError("discussion reply was edited; reanalyze before recording")
    old_records = latest.latest.value.get("resolution_records", [])
    previous = next((item for item in old_records if item["id"] == record["id"]), None)
    if previous:
        if previous == record:
            return latest.latest
        raise StateError("resolution ID reused with different content")
    if latest.latest.snapshot_id != recovery.latest.snapshot_id:
        raise StateError("Review State changed; replan before recording")
    if "project_policy" in latest.latest.value:
        verify_project_policy(latest.latest.value["project_policy"])
    value = copy.deepcopy(recovery.latest.value)
    value["iteration"] += 1
    value["parent_snapshot_id"] = recovery.latest.snapshot_id
    value["snapshot_id"] = "snapshot-resolution-" + record["id"]
    value["review_id"] = "review-resolution-" + record["id"]
    value["resolution_records"] = copy.deepcopy(old_records) + [copy.deepcopy(record)]
    value["git_snapshot"].update(base_sha=version["base_sha"], target_sha=version["target_sha"],
                                  head_sha=version["head_sha"], diff_version_id=version["id"],
                                  target_branch_head_sha=context["current"]["target_head_sha"],
                                  policy_revision=version["target_sha"], code_revision=version["head_sha"])
    value["reviewer"]["completed_at"] = context["retrieval"]["finished_at"]
    if version["target_sha"] != recovery.latest.value["git_snapshot"]["target_sha"]:
        value["reviewer"]["policy_status"] = "unavailable"
    value["verdict"] = {"engineering": "Inconclusive", "reasons": ["resolution proposal only"],
                        "unconfirmed_areas": ["full MR verdict not reevaluated"]}
    return repo.save_snapshot(value)


def record_human_decision(repo: ReviewStateRepository, project_id: int, mr_iid: int,
                          proposal_id: str, decision: str, actor_id: int, username: str,
                          authority_ref: str, verified_authorities: Mapping[int, tuple[str, str]],
                          reason: str, decided_at: str):
    """Fixture-only import of an explicit human decision from a trusted caller.

    The caller must independently verify identity and authority. Discussion text
    and its GitLab resolved flag cannot supply verified_authorities.
    """
    if not isinstance(repo.backend, (MemoryNoteBackend, FileNoteBackend)):
        raise StateError("Phase 4.5 persistence supports fixture backends only")
    recovery = repo.load_latest(project_id, mr_iid)
    if recovery.status != "READY" or recovery.latest is None:
        raise StateError("trusted current Review State required")
    proposal = next((item for item in recovery.latest.value.get("resolution_records", [])
                     if item["id"] == proposal_id), None)
    if proposal is None:
        raise StateError("unknown resolution proposal")
    if (next((item for item in reversed(recovery.latest.value["resolution_records"])
              if item["finding_id"] == proposal["finding_id"]), None) != proposal or
            proposal["git_snapshot"]["head_sha"] != recovery.latest.value["git_snapshot"]["head_sha"] or
            proposal["git_snapshot"]["policy_revision"] != recovery.latest.value["git_snapshot"]["policy_revision"] or
            proposal["git_snapshot"].get("policy_context_digest") != recovery.latest.value.get("project_policy", {}).get("digest")):
        raise StateError("proposal is superseded or bound to an older snapshot")
    role, verified_ref = verified_authorities.get(actor_id, (None, None))
    required_role = "risk_owner" if proposal["exception_proposal"] is not None else "reviewer"
    if role != required_role or verified_ref != authority_ref or not authority_ref:
        raise StateError("human authority is not verified for this decision")
    if decision not in {"approved", "rejected"}:
        raise StateError("unsupported human decision")
    item = {"schema_version": 1, "id": "pending", "proposal_id": proposal_id,
            "decision": decision, "actor": {"user_id": actor_id, "username": username,
                                           "role_verified": True},
            "authority_ref": authority_ref, "decided_at": decided_at, "reason": reason}
    item["id"] = "decision-" + hashlib.sha256(canonical_bytes(item)).hexdigest()[:24]
    errors = list(DECISION_VALIDATOR.iter_errors(item))
    if errors:
        raise StateError("invalid human decision: " + errors[0].message)
    old_decisions = recovery.latest.value.get("resolution_decisions", [])
    existing = next((entry for entry in old_decisions if entry["proposal_id"] == proposal_id), None)
    if existing:
        if existing == item:
            return recovery.latest
        raise StateError("proposal already has a different human decision")
    value = copy.deepcopy(recovery.latest.value)
    value["iteration"] += 1
    value["parent_snapshot_id"] = recovery.latest.snapshot_id
    value["snapshot_id"] = "snapshot-" + item["id"]
    value["review_id"] = "review-" + item["id"]
    value["resolution_decisions"] = copy.deepcopy(old_decisions) + [item]
    value["reviewer"]["completed_at"] = decided_at
    value["verdict"] = {"engineering": "Inconclusive", "reasons": ["human decision recorded; full MR verdict not reevaluated"],
                        "unconfirmed_areas": ["full MR verdict not reevaluated"]}
    return repo.save_snapshot(value)


def prepare_follow_up_reply(state: dict, finding_id: str, body: str) -> str:
    """Bind operator-reviewed prose to an existing verified follow-up, without a proposal or write.

    Follow-up reviews need no developer interpretation. The trusted operator supplies
    prose checked against the saved evidence; this function cannot assess new code.
    """
    from uer_state.validation import SENSITIVE, validate_state
    validate_state(state)
    finding = next((item for item in state['findings'] if item['id'] == finding_id), None)
    if (state['snapshot_kind'] != 'review' or not state['review_id'].endswith('-follow_up') or
            state['reviewer']['review_mode'] != 'git_snapshot' or
            state['reviewer']['policy_status'] != 'valid' or
            state['verdict']['engineering'] != 'Pass' or state['verdict']['unconfirmed_areas'] or
            state['coverage']['gaps'] or finding is None or finding['status'] != 'resolved' or
            finding['evidence_level'] != 'verified' or not finding['discussion_id'] or
            not any(ref.startswith('Technical result: FIXED_VERIFIED') for ref in finding['evidence_refs']) or
            not state['coverage']['checks_performed'] or
            any(record['finding_id'] == finding_id and
                (record['exception_proposal'] is not None or record['needs_information'] or
                 record['technical']['result'] != 'fixed_verified')
                for record in state.get('resolution_records', []))):
        raise StateError('current trusted follow-up does not establish FIXED_VERIFIED')
    if (not body.strip() or len(body) > 3800 or SENSITIVE.search(body) or '<!-- UER-' in body or
            f'**{finding_id} —' not in body or 'FIXED_VERIFIED' not in body or
            state['git_snapshot']['head_sha'] not in body):
        raise StateError('follow-up reply must identify finding, verified status and full revision')
    return body.rstrip() + f"\n\n<!-- UER-RES/v1:{state['snapshot_id']}:{finding_id} -->"
