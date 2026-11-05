"""Conservative, read-only incremental re-review planning."""

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Mapping, Sequence

from jsonschema import Draft202012Validator, FormatChecker

from uer_state import Recovery, StateError
from uer_state.project_policy import verify_project_policy
from .git import ChangedFile, GitReader


_SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "contracts/gitlab-review-context-v1.schema.json").read_text())
_VALIDATOR = Draft202012Validator(_SCHEMA, format_checker=FormatChecker())
_POLICY_FILES = {"AGENTS.md", "AGENTS.override.md", "adapter.yaml", "SKILL.md"}
_DEPENDENCY_FILES = {"composer.json", "composer.lock", "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "requirements.txt", "pyproject.toml"}


@dataclass(frozen=True)
class PolicySnapshot:
    status: str
    revision: str
    provenance: str
    contract_paths: tuple[str, ...] = ()
    critical_paths: tuple[str, ...] = ()
    normative_paths: tuple[str, ...] = ()
    project_policy: dict | None = None


@dataclass(frozen=True)
class EvidenceBinding:
    ref: str
    source_path: str
    source_revision: str
    dependency_paths: tuple[str, ...]
    dependency_scope_complete: bool
    source_available: bool


@dataclass(frozen=True)
class ContextRead:
    snapshot_status: str
    source_complete: bool
    sections_complete: Mapping[str, bool]


@dataclass(frozen=True)
class FindingAction:
    finding_id: str
    action: str
    reason: str


@dataclass(frozen=True)
class ReviewPlan:
    schema_version: int
    review_type: str
    strategy: str
    checked_shas: Mapping[str, str | int]
    changed_files: tuple[ChangedFile, ...]
    current_mr_files: tuple[ChangedFile, ...]
    target_branch_changes: tuple[ChangedFile, ...]
    findings: tuple[FindingAction, ...]
    new_risk_areas: tuple[str, ...]
    reusable_evidence: tuple[str, ...]
    stale_evidence: tuple[str, ...]
    mandatory_checks: tuple[str, ...]
    coverage_gaps: tuple[str, ...]
    reasons_for_escalation: tuple[str, ...]
    limitations: tuple[str, ...]

    def to_dict(self) -> dict:
        """Return the Review Plan v1 JSON shape for a reviewer handoff."""
        return asdict(self)


@dataclass(frozen=True)
class PlanResult:
    status: str
    plan: ReviewPlan | None
    diagnostics: tuple[str, ...] = ()


def _policy_file(path: str) -> bool:
    return path.rsplit("/", 1)[-1] in _POLICY_FILES or path.startswith("docs/engineering/")


def _in_scope(path: str, modules: Sequence[str]) -> bool:
    return any(module == "." or path == module.rstrip("/") or path.startswith(module.rstrip("/") + "/")
               for module in modules)


def plan_review(recovery: Recovery, context: dict, repo_path: Path, policy: PolicySnapshot,
                evidence: Sequence[EvidenceBinding] = (), read: ContextRead | None = None) -> PlanResult:
    """Return a plan or a diagnostic; never make a finding verdict or write state."""
    errors = list(_VALIDATOR.iter_errors(context))
    if errors:
        return PlanResult("DIAGNOSTIC", None, ("invalid GitLab context: " + errors[0].message,))
    version = context["diff_version"]
    if recovery.status == "READY" and recovery.latest and recovery.latest.mr != (context["project_id"], context["mr_iid"]):
        return PlanResult("DIAGNOSTIC", None, ("Review State belongs to a different MR",))
    if (version not in context["versions"] or
            context["diff"]["returned_files"] != len(context["diff"]["files"]) or
            (context["diff"]["expected_files"] is not None and context["diff"]["complete"] and
             context["diff"]["expected_files"] != len(context["diff"]["files"]))):
        return PlanResult("DIAGNOSTIC", None, ("contradictory diff version or file count",))
    if read and read.snapshot_status != "consistent":
        return PlanResult("DIAGNOSTIC", None, ("GitLab snapshot inconsistent",))
    if version["id"] == max(item["id"] for item in context["versions"]) and version["head_sha"] != context["current"]["mr_head_sha"]:
        return PlanResult("DIAGNOSTIC", None, ("latest diff version HEAD disagrees with current MR HEAD",))
    if policy.project_policy is not None:
        try:
            verify_project_policy(policy.project_policy)
            if Path(policy.project_policy["root"]) != Path(repo_path).resolve():
                raise StateError("policy root differs from reviewed repository")
        except StateError as exc:
            return PlanResult("DIAGNOSTIC", None, ("project policy changed or unavailable: " + str(exc),))
        expected_provenance = "project_directory:" + policy.project_policy["digest"]
    else:
        expected_provenance = f"git:{policy.revision}"
    if policy.provenance != expected_provenance or policy.revision != version["target_sha"]:
        return PlanResult("DIAGNOSTIC", None, ("policy provenance does not match selected target snapshot",))
    if policy.status not in {"missing", "valid", "invalid", "unavailable", "incompatible"}:
        return PlanResult("DIAGNOSTIC", None, ("invalid policy status",))
    if len({item.ref for item in evidence}) != len(evidence):
        return PlanResult("DIAGNOSTIC", None, ("duplicate evidence binding reference",))

    git = GitReader(repo_path)
    old = recovery.latest if recovery.status == "READY" else None
    reasons: list[str] = []
    gaps: list[str] = []
    limits: list[str] = []
    risks: list[str] = []
    checks = ["read complete selected MR diff",
              "apply frozen project-directory policy" if policy.project_policy is not None else "apply policy from selected target SHA",
              "trace changed behavior through callers, contracts and tests", "validate every candidate finding"]
    if recovery.status == "INCONCLUSIVE":
        limits.append("previous Review State history is inconclusive: " + "; ".join(recovery.diagnostics))
        reasons.append("previous state cannot be trusted")
    limits.append("GitLab API reads are not atomic; page consistency does not prove historical discussions completeness")
    if not context["diff"]["complete"] or (read and not read.source_complete):
        gaps.append("selected GitLab MR diff is incomplete")
        reasons.append("full current diff coverage unavailable")
    if read:
        gaps.extend(f"GitLab {section} section incomplete" for section in ("summary", "versions", "commits", "diff", "discussions")
                    if read.sections_complete.get(section) is not True)
    if not git.has_commit(version["head_sha"]) or not git.has_commit(version["base_sha"]) or not git.has_commit(version["target_sha"]):
        gaps.append("selected Git objects unavailable locally")
        reasons.append("source snapshot cannot be fully inspected")
    if policy.status in {"invalid", "unavailable", "incompatible"}:
        gaps.append("required project policy coverage unconfirmed")
        reasons.append("applicable policy is untrusted")
    if version["head_sha"] != context["current"]["mr_head_sha"]:
        limits.append("historical diff version selected; current MR HEAD is different")
    if context["current"]["target_head_sha"] != version["target_sha"]:
        limits.append("current target HEAD differs from selected policy snapshot")

    mr_files = tuple(ChangedFile("MR", f["old_path"], f["new_path"]) for f in context["diff"]["files"])
    if git.has_commit(version["base_sha"]) and git.has_commit(version["head_sha"]):
        try:
            mr_files = git.diff(version["base_sha"], version["head_sha"])
        except ValueError as exc:
            gaps.append("full MR tree comparison failed")
            limits.append(str(exc))
        else:
            if context["diff"]["complete"]:
                source_paths = {path for item in context["diff"]["files"] for path in
                                (item["old_path"], item["new_path"]) if path}
                tree_paths = {path for item in mr_files for path in
                              (item.old_path, item.new_path) if path}
                if source_paths != tree_paths:
                    return PlanResult("DIAGNOSTIC", None, ("GitLab diff paths disagree with selected Git trees",))
    changes: tuple[ChangedFile, ...] = ()
    target_changes: tuple[ChangedFile, ...] = ()
    delta_unavailable = False
    changed_lines = 0
    binary_delta = False
    if old and git.has_commit(old.value["git_snapshot"]["head_sha"]) and git.has_commit(version["head_sha"]):
        try:
            changes = git.diff(old.value["git_snapshot"]["head_sha"], version["head_sha"])
            changed_lines, binary_delta = git.diff_size(old.value["git_snapshot"]["head_sha"], version["head_sha"])
        except ValueError as exc:
            delta_unavailable = True
            reasons.append("old-to-new tree delta unavailable")
            limits.append(str(exc))
    elif old:
        delta_unavailable = True
        limits.append("previous reviewed Git object unavailable")
        reasons.append("old-to-new tree delta unavailable")
    if old and old.value["git_snapshot"]["target_branch_head_sha"] != context["current"]["target_head_sha"]:
        limits.append("observed target branch HEAD moved since previous review")
    if old and old.value["git_snapshot"]["target_sha"] != version["target_sha"]:
        reasons.append("selected target policy snapshot changed")
        old_target = old.value["git_snapshot"]["target_sha"]
        new_target = version["target_sha"]
        if git.has_commit(old_target) and git.has_commit(new_target):
            try:
                target_changes = git.diff(old_target, new_target)
            except ValueError as exc:
                limits.append("selected target tree delta unavailable: " + str(exc))
        else:
            limits.append("selected target tree delta unavailable: Git object missing")
    policy_context_same = (old is None or
        old.value.get("project_policy", {}).get("digest") ==
        (policy.project_policy or {}).get("digest"))
    if not policy_context_same:
        reasons.append("project policy context changed")
    if old and old.value["reviewer"]["policy_status"] != policy.status:
        reasons.append("policy interpretation changed")
    if old and old.value["git_snapshot"]["head_sha"] != version["head_sha"] and not git.is_ancestor(old.value["git_snapshot"]["head_sha"], version["head_sha"]):
        reasons.append("reviewed HEAD is not ancestor of selected HEAD")

    changed_paths = {path for change in changes for path in (change.old_path, change.new_path) if path}
    for change in changes:
        if change.status in {"A", "R", "D"}:
            path = change.new_path or change.old_path
            risks.append(path)
            reasons.append("file structure changed: " + path)
    for path in sorted(changed_paths):
        if _policy_file(path) or path in policy.normative_paths:
            risks.append(path)
            reasons.append("project rules changed: " + path)
        elif path.rsplit("/", 1)[-1] in _DEPENDENCY_FILES:
            risks.append(path)
            reasons.append("dependency declaration changed: " + path)
        elif path in policy.contract_paths:
            risks.append(path)
            reasons.append("contract changed: " + path)
        elif path in policy.critical_paths:
            risks.append(path)
            reasons.append("critical dependency changed: " + path)
        elif old and not _in_scope(path, old.value["coverage"]["modules"]):
            risks.append(path)
            reasons.append("new path outside reviewed scope: " + path)

    binding_by_ref = {item.ref: item for item in evidence}
    reusable: list[str] = []
    stale: list[str] = []
    actions: list[FindingAction] = []
    if old:
        old_sha = old.value["git_snapshot"]["head_sha"]
        policy_same = (policy_context_same and old.value["git_snapshot"]["target_sha"] == version["target_sha"] and
                       old.value["reviewer"]["policy_status"] == policy.status and
                       not any(_policy_file(path) or path in policy.normative_paths for path in changed_paths))
        reuse_allowed = (policy_same and old.value["reviewer"]["review_mode"] == "git_snapshot" and
                         old.value["verdict"]["engineering"] != "Inconclusive" and
                         not old.value["coverage"]["gaps"] and
                         not any(path in policy.critical_paths or
                                 path.rsplit("/", 1)[-1] in _DEPENDENCY_FILES for path in changed_paths))
        for finding in old.value["findings"]:
            refs = finding["evidence_refs"]
            fresh = True
            for ref in refs:
                binding = binding_by_ref.get(ref)
                if (not binding or not binding.source_available or not binding.dependency_scope_complete or
                        binding.source_revision != old_sha or not reuse_allowed or
                        not binding.source_path or binding.source_path not in binding.dependency_paths or
                        any(git.blob_oid(old_sha, path) is None or
                                git.blob_oid(old_sha, path) != git.blob_oid(version["head_sha"], path)
                                for path in binding.dependency_paths)):
                    stale.append(ref)
                    fresh = False
                else:
                    reusable.append(ref)
            location = finding["location"].get("file")
            discussion = next((d for d in context["discussions"] if d["id"] == finding["discussion_id"]), None)
            resolved = bool(discussion and any(note["resolved"] is True for note in discussion["notes"]))
            if not policy_same:
                action, reason = "reassess_applicability", "policy snapshot changed"
            elif location and location in changed_paths and finding["status"] in {"resolved", "dismissed"}:
                action, reason = "investigate_regression", "previously closed finding location changed"
            elif location and location in changed_paths:
                action, reason = "revalidate_fix", "finding location changed; inspect behavior"
            elif not fresh:
                action, reason = "require_additional_evidence", "evidence freshness unproven"
            elif resolved:
                action, reason = "verify_still_present", "discussion resolved without code proof"
            else:
                action, reason = "preserve_subject_to_freshness", "bound source and dependencies unchanged"
            actions.append(FindingAction(finding["id"], action, reason))
        checks.append("revalidate every prior finding according to its planned action")
    if old and (old.value["coverage"]["gaps"] or old.value["reviewer"]["review_mode"] != "git_snapshot" or
                old.value["verdict"]["engineering"] == "Inconclusive"):
        reasons.append("previous coverage or review mode cannot support targeted review")

    if old is None:
        strategy = "full"
        reasons.append("no trusted previous Review State")
    elif (gaps or delta_unavailable or old.value["coverage"]["gaps"] or old.value["reviewer"]["review_mode"] != "git_snapshot" or
          old.value["verdict"]["engineering"] == "Inconclusive"):
        strategy = "full"
    elif len(changes) >= 10 and len(changes) * 2 >= max(1, len(mr_files)):
        strategy = "full"
        reasons.append("tree delta spans at least ten files and half the current MR")
    elif changed_lines >= 500:
        strategy = "full"
        reasons.append("tree delta changes at least 500 text lines")
    elif binary_delta:
        strategy = "expanded"
        reasons.append("opaque binary delta requires additional inspection")
    elif risks or any("target" in reason or "ancestor" in reason or "policy interpretation" in reason or "project policy context" in reason for reason in reasons):
        strategy = "expanded"
    else:
        strategy = "targeted"
    if strategy != "targeted":
        checks.append("inspect newly affected callers and dependent contracts")
    checks.extend("resolve coverage gap: " + gap for gap in gaps)
    checked = {"base_sha": version["base_sha"], "start_sha": version["target_sha"],
               "head_sha": version["head_sha"], "target_head_sha": context["current"]["target_head_sha"],
               "diff_version_id": version["id"], "policy_revision": policy.revision}
    if policy.project_policy is not None:
        checked["policy_context_digest"] = policy.project_policy["digest"]
    return PlanResult("READY", ReviewPlan(1, "follow_up" if old else "initial", strategy, checked,
                                          changes, mr_files, target_changes, tuple(actions), tuple(sorted(set(risks))),
                                          tuple(sorted(set(reusable))), tuple(sorted(set(stale))),
                                          tuple(dict.fromkeys(checks)), tuple(dict.fromkeys(gaps)),
                                          tuple(dict.fromkeys(reasons)), tuple(limits)))
