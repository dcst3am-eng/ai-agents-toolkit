"""Schema and bounded-content validation for review state payloads."""

import json
import hashlib
import re
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from .model import ReviewState, StateError
from .project_policy import validate_project_policy


MAX_PAYLOAD_BYTES = 128 * 1024
SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "contracts/review-state-v1.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
RESOLUTION_SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "contracts/finding-resolution-v1.schema.json").read_text())
RESOLUTION_VALIDATOR = Draft202012Validator(RESOLUTION_SCHEMA, format_checker=FormatChecker())
DECISION_SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "contracts/finding-resolution-decision-v1.schema.json").read_text())
DECISION_VALIDATOR = Draft202012Validator(DECISION_SCHEMA, format_checker=FormatChecker())
SENSITIVE = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\b(?:glpat-|AKIA[0-9A-Z]{16}\b|sk-[A-Za-z0-9]{20,})|authorization\s*:\s*bearer|diff --git |@@ .+ @@", re.IGNORECASE)


class InvalidPolicyRevision(StateError):
    """The State policy anchor disagrees with the selected diff version."""


def canonical_bytes(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def validate_state(value: dict) -> ReviewState:
    if not isinstance(value, dict):
        raise StateError("state must be an object")
    if value.get("schema_version") != 1:
        raise StateError("unsupported schema version")
    errors = sorted(VALIDATOR.iter_errors(value), key=lambda error: str(error.path))
    if errors:
        raise StateError(f"invalid state: {errors[0].message} at {list(errors[0].path)}")
    if "project_policy" in value:
        validate_project_policy(value["project_policy"])
    if value["reviewer"]["state_schema_version"] != value["schema_version"]:
        raise StateError("schema versions disagree")
    if value["iteration"] == 1 and value["parent_snapshot_id"] is not None:
        raise StateError("first review cannot have a parent")
    if value["iteration"] > 1 and value["parent_snapshot_id"] is None:
        raise StateError("later review requires a parent")
    if value["parent_snapshot_id"] == value["snapshot_id"]:
        raise StateError("snapshot cannot parent itself")
    if value["reviewer"]["review_mode"] == "git_snapshot":
        if value["git_snapshot"]["policy_revision"] != value["git_snapshot"]["target_sha"]:
            raise InvalidPolicyRevision("policy_revision must equal target_sha (START of the selected diff version). "
                                        "Store the current target branch tip in target_branch_head_sha.")
        if value["git_snapshot"]["code_revision"] != value["git_snapshot"]["head_sha"]:
            raise StateError("code revision must identify reviewed head")
    if value["verdict"]["engineering"] == "Pass":
        if value["reviewer"]["review_mode"] != "git_snapshot" or value["reviewer"]["policy_status"] in {"invalid", "unavailable", "incompatible"}:
            raise StateError("Pass requires supported review mode and confirmed policy")
        if value["coverage"]["gaps"] or value["verdict"]["unconfirmed_areas"]:
            raise StateError("Pass cannot have unconfirmed coverage")
        if any(finding["disposition"] == "Required Fix" and finding["status"] == "open" for finding in value["findings"]):
            raise StateError("Pass cannot contain open Required Fix")
    ids = [finding["id"] for finding in value["findings"]]
    if len(ids) != len(set(ids)):
        raise StateError("duplicate finding ID")
    publications = value.get("publication_records", [])
    attempts = value.get("publication_attempts", [])
    if len({attempt["fingerprint"] for attempt in attempts}) != len(attempts):
        raise StateError("publication attempt fingerprint is duplicated")
    if any(attempt["finding_id"] not in ids for attempt in attempts):
        raise StateError("publication attempt references unknown finding")
    if len({record["finding_id"] for record in publications}) != len(publications):
        raise StateError("finding may be published only once")
    for record in publications:
        if not any(attempt["fingerprint"] == record["fingerprint"] for attempt in attempts):
            raise StateError("verified publication lacks a recorded attempt")
        if record["finding_id"] not in ids:
            raise StateError("publication references unknown finding")
        linked = next(item for item in value["findings"] if item["id"] == record["finding_id"])
        if linked["discussion_id"] != record["discussion_id"]:
            raise StateError("publication discussion differs from finding")
    records = value.get("resolution_records", [])
    record_ids = [item.get("id") for item in records]
    if len(record_ids) != len(set(record_ids)):
        raise StateError("duplicate resolution record ID")
    for record in records:
        errors = list(RESOLUTION_VALIDATOR.iter_errors(record))
        if errors:
            raise StateError("invalid resolution record: " + errors[0].message)
        if record["finding_id"] not in ids:
            raise StateError("resolution record references unknown finding")
        linked = next(item for item in value["findings"] if item["id"] == record["finding_id"])
        if linked["discussion_id"] != record["discussion_id"]:
            raise StateError("resolution record references a different discussion")
        if ([item["id"] for item in record["reply_versions"]] != record["reply_ids"] or
                [item["reply_id"] for item in record["actors"]] != record["reply_ids"]):
            raise StateError("resolution reply provenance is inconsistent")
        unsigned = dict(record, id="pending")
        expected_id = "resolution-" + hashlib.sha256(canonical_bytes(unsigned)).hexdigest()[:24]
        if record["id"] != expected_id:
            raise StateError("resolution ID does not match canonical content")
        if record["approval"] is not None:
            raise StateError("Phase 4.5 records cannot approve proposals")
        result = record["technical"]["result"]
        expected = {"fixed_verified": "resolved", "incorrect_finding": "dismissed",
                    "accepted_architecture": "dismissed"}.get(result, "open")
        if record["proposed_status"] not in {"open", expected}:
            raise StateError("resolution proposal bypasses technical result")
        if record["proposed_status"] != "open" and (record["needs_information"] or
                not record["needs_human_approval"] or not record["evidence_refs"] or
                not record["technical"]["previous_evidence_checked"] or
                not record["technical"]["policy_checked"] or not record["technical"]["checks"]):
            raise StateError("closure proposal lacks evidence or human decision gate")
        if record["exception_proposal"] is not None and (result != "defect_present" or
                record["proposed_status"] != "open" or not record["needs_human_approval"]):
            raise StateError("exception requires confirmed open defect and human approval")
        if record["decision_reference"] is not None and (
                record["decision_reference"]["target_sha"] != record["git_snapshot"]["target_sha"] or
                not record["decision_reference"]["applicability_evidence_refs"]):
            raise StateError("decision reference lacks target provenance or applicability evidence")
        if record["intent"] in {"question", "unclear", "conflicting"} and record["proposed_status"] != "open":
            raise StateError("ambiguous reply cannot propose closure")
    decisions = value.get("resolution_decisions", [])
    if len({item.get("id") for item in decisions}) != len(decisions):
        raise StateError("duplicate human decision ID")
    if len({item.get("proposal_id") for item in decisions}) != len(decisions):
        raise StateError("proposal has multiple human decisions")
    proposals_by_id = {item["id"]: item for item in records}
    for decision in decisions:
        errors = list(DECISION_VALIDATOR.iter_errors(decision))
        if errors:
            raise StateError("invalid human decision: " + errors[0].message)
        if decision["proposal_id"] not in proposals_by_id:
            raise StateError("human decision references unknown proposal")
        unsigned = dict(decision, id="pending")
        expected_id = "decision-" + hashlib.sha256(canonical_bytes(unsigned)).hexdigest()[:24]
        if decision["id"] != expected_id:
            raise StateError("human decision ID does not match canonical content")
    if any("file" not in finding["location"] and "other" not in finding["location"] for finding in value["findings"]):
        raise StateError("finding location requires file or other stable reference")
    if any(finding["location"].get("file", "").startswith("/") or ".." in finding["location"].get("file", "").split("/") for finding in value["findings"]):
        raise StateError("finding file must be repository-relative")
    payload = canonical_bytes(value)
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise StateError("state payload exceeds size limit")
    if SENSITIVE.search(payload.decode("utf-8")):
        raise StateError("state contains secret or diff-like content")
    return ReviewState(json.loads(payload))
