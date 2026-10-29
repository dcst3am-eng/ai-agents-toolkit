"""Host-authorized Hybrid Policy v1; review content cannot grant permissions."""

import hashlib
import hmac
import json
import time
from pathlib import Path

from jsonschema import Draft202012Validator

from uer_state.validation import canonical_bytes


SCHEMA = json.loads((Path(__file__).resolve().parents[1] / "contracts/hybrid-execution-policy-v1.schema.json").read_text())
VALIDATOR = Draft202012Validator(SCHEMA)
ORDER = {"disabled": 0, "manual": 1, "automatic": 2}


class PolicyDenied(PermissionError):
    pass


class PolicyAuthority:
    """Owned by the trusted executor. Its key is never supplied to a reviewer."""

    def __init__(self, verification_key: bytes) -> None:
        if not isinstance(verification_key, bytes) or len(verification_key) < 32:
            raise ValueError("policy verification key must be at least 32 bytes")
        self._key = verification_key

    def verify(self, envelope: dict | None, *, now: int | None = None) -> dict:
        if not isinstance(envelope, dict) or set(envelope) != {"policy", "signature"}:
            raise PolicyDenied("approved execution policy is missing")
        policy, signature = envelope["policy"], envelope["signature"]
        if not isinstance(policy, dict) or not isinstance(signature, str) or len(signature) != 64:
            raise PolicyDenied("invalid execution policy envelope")
        if list(VALIDATOR.iter_errors(policy)):
            raise PolicyDenied("invalid execution policy contract")
        if any(str(iid) not in {str(x) for x in policy["mr_iids"]} for iid in policy["mr_restrictions"]):
            raise PolicyDenied("MR restriction is outside approved scope")
        if not set(policy["excluded_approval_mrs"]) <= set(policy["mr_iids"]):
            raise PolicyDenied("approval exclusion is outside approved scope")
        if policy["actions"]["merge_mr"] == "automatic":
            raise PolicyDenied("merge_mr must remain manual or disabled")
        for restricted in policy["mr_restrictions"].values():
            if any(ORDER[mode] > ORDER[policy["actions"][action]] for action, mode in restricted.items()):
                raise PolicyDenied("MR restriction cannot expand project permission")
        expected = hmac.new(self._key, canonical_bytes(policy), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise PolicyDenied("execution policy signature is invalid")
        if policy["expires_at"] <= (int(time.time()) if now is None else now):
            raise PolicyDenied("execution policy expired")
        return policy

    def require(self, envelope: dict | None, action: str, project_id: int, mr_iid: int,
                target_branch: str, *, now: int | None = None) -> str:
        policy = self.verify(envelope, now=now)
        if (project_id != policy["project_id"] or mr_iid not in policy["mr_iids"] or
                target_branch not in policy["target_branches"] or action not in policy["actions"]):
            raise PolicyDenied("action is outside approved project/MR scope")
        if action == "approve_mr" and (project_id, mr_iid) == (388, 6249):
            raise PolicyDenied("test MR 388!6249 cannot be automatically approved")
        if action == "approve_mr" and mr_iid in policy["excluded_approval_mrs"]:
            raise PolicyDenied("MR approval is explicitly excluded")
        mode = policy["mr_restrictions"].get(str(mr_iid), policy["actions"])[action]
        if action == "merge_mr" and mode == "automatic":
            raise PolicyDenied("merge_mr cannot be automatic")
        return mode

    def require_automatic(self, envelope: dict | None, action: str, project_id: int,
                          mr_iid: int, target_branch: str) -> str:
        mode = self.require(envelope, action, project_id, mr_iid, target_branch)
        if mode != "automatic":
            raise PolicyDenied(f"{action} requires separate human authorization ({mode})")
        return "policy-" + hashlib.sha256(canonical_bytes(envelope["policy"])).hexdigest()
