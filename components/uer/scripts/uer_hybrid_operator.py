#!/usr/bin/env python3
"""Protected parent entry point; reviewer has no keys or write connections."""
import argparse
import hashlib
from datetime import datetime, timezone
import json
import sys
from pathlib import Path

COMPONENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMPONENT))
sys.path.insert(0, str(COMPONENT / "src"))

from scripts.uer_operator_publication import McpProcess, private_file  # noqa: E402
from uer_hybrid.operator_runner import build_hybrid_executor  # noqa: E402
from uer_hybrid.operations import OperationRunner, PrivateAudit  # noqa: E402
from uer_hybrid.policy import PolicyAuthority, PolicyDenied  # noqa: E402
from uer_publication.service import validate_plan  # noqa: E402
from uer_state.mcp_gateway import GitLabMcpGateway  # noqa: E402
from uer_state.validation import canonical_bytes, validate_state  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("save-state", "publish", "reply", "resolve", "approve"))
    parser.add_argument("--envelope", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--mcp-config", required=True, type=Path)
    parser.add_argument("--state-file", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--fingerprint", action="append")
    parser.add_argument("--finding-id")
    parser.add_argument("--reply-file", type=Path)
    parser.add_argument("--expected-state-id")
    parser.add_argument("--audit", type=Path)
    parser.add_argument("--preflight", action="store_true", help="Only read MCP is started; no GitLab writes")
    args = parser.parse_args()
    try:
        envelope = json.loads(private_file(args.envelope))
    except (OSError, ValueError):
        envelope = None  # Missing/unreadable/unparseable policy is denied, never regenerated.
    key = private_file(args.key)
    config = json.loads(private_file(args.mcp_config))
    discussion_mode = args.mode in {"reply", "resolve"}
    operations_mode = discussion_mode or args.mode == "approve"
    if args.preflight and not operations_mode:
        raise ValueError("preflight supports reply, resolve and approve only")
    body = None
    if operations_mode:
        if (not args.expected_state_id or args.state_file or args.plan or args.fingerprint or
                (discussion_mode and (not args.finding_id or args.reply_file is None)) or
                (not discussion_mode and (args.finding_id or args.reply_file))):
            raise ValueError("operation requires selected state ID and, for a discussion, finding and reply")
        project_id, mr_iid = config["project_id"], config["mr_iid"]
        if discussion_mode:
            body = args.reply_file.read_text().rstrip()
    elif args.mode == "save-state":
        if args.state_file is None or args.plan is not None or args.fingerprint:
            raise ValueError("save-state requires only a state file")
        state = validate_state(json.loads(args.state_file.read_text()))
        project_id, mr_iid = state.mr
    else:
        if args.plan is None or args.state_file is not None or not args.fingerprint:
            raise ValueError("publish requires plan and selected fingerprints")
        plan = json.loads(args.plan.read_text())
        validate_plan(plan)
        project_id, mr_iid = plan["project_id"], plan["mr_iid"]
    if config.get("project_id") != project_id or config.get("mr_iid") != mr_iid:
        raise ValueError("MCP profile scope differs from requested MR")
    actor_id = config.get("actor_id")
    def guarded(call):
        def invoke(name, arguments):
            current = json.loads(private_file(args.envelope))
            PolicyAuthority(key).verify(current)
            if canonical_bytes(current) != canonical_bytes(envelope):
                raise PolicyDenied("execution policy changed; restart with fresh authorization")
            return call(name, arguments)
        return invoke
    clients = []

    def absent(_name: str, _arguments: dict) -> dict:
        raise PermissionError("write capability is absent in this execution mode")

    try:
        read = McpProcess(config["read"], None)
        clients.append(read)
        writer_call = publisher_call = absent
        discussion_call = approval_call = None
        denied = False
        if operations_mode:
            details = GitLabMcpGateway._decode(read.call("get_mr_details", {
                "projectId": str(project_id), "mrIid": mr_iid}))
            action = {"reply": "reply_to_discussion", "resolve": "resolve_discussion", "approve": "approve_mr"}[args.mode]
            try:
                PolicyAuthority(key).require_automatic(envelope, action, project_id, mr_iid, details["target_branch"])
            except PolicyDenied:
                # Persist the denial through the runner, without opening a writer.
                denied = True
        if operations_mode and not args.preflight and not denied:
            profile = "discussion_writer" if discussion_mode else "mr_approver"
            tools = frozenset({"create_mr_discussion_reply", "resolve_mr_discussion"}) if discussion_mode else "approve_mr_revision_checked"
            client = McpProcess(config[profile], tools)
            clients.append(client)
            identity = GitLabMcpGateway._decode(client.call("get_gitlab_write_context", {
                "projectId": str(project_id), "mrIid": mr_iid}))
            if (identity.get("project_id") != project_id or identity.get("mr_iid") != mr_iid or
                    identity.get("user", {}).get("id") != actor_id or
                    identity.get("membership", {}).get("user_id") != actor_id or
                    identity.get("membership", {}).get("state") != "active"):
                raise PermissionError("writer token differs from configured actor")
            if discussion_mode:
                discussion_call = guarded(client.call)
            else:
                approval_call = guarded(client.call)
        elif not operations_mode:
            writer = McpProcess(config["state_writer"], "create_mr_internal_note")
            clients.append(writer)
            writer_call = guarded(writer.call)
            if args.mode == "publish":
                publisher = McpProcess(config["review_publisher"], "create_mr_inline_discussion")
                clients.append(publisher)
                publisher_call = guarded(publisher.call)
        try:
            executor = build_hybrid_executor(
                envelope=envelope, verification_key=key, project_id=project_id,
                mr_iid=mr_iid, actor_id=actor_id, read_call=read.call,
                state_write_call=writer_call, publisher_write_call=publisher_call,
                discussion_write_call=discussion_call, approver_write_call=approval_call,
                dry_run=args.preflight)
        except PolicyDenied as exc:
            if not operations_mode:
                raise
            result = {"status": "DENIED_BY_POLICY", "reason": str(exc)}
            observed = {}
            try:
                observed = GitLabMcpGateway._decode(read.call("get_gitlab_write_context", {
                    "projectId": str(project_id), "mrIid": mr_iid}))
            except (RuntimeError, OSError, ValueError):
                pass
            policy = envelope.get("policy") if isinstance(envelope, dict) else None
            event = {"project_id": project_id, "mr_iid": mr_iid, "operation": action,
                     "actor_id": observed.get("user", {}).get("id") if observed.get("source") == "gitlab-api" else None,
                     "policy_id": policy.get("policy_id") if isinstance(policy, dict) else None,
                     "policy_identity": hashlib.sha256(canonical_bytes(policy)).hexdigest(),
                     "policy_verified": False, "review_snapshot_id": None,
                     "requested_snapshot_id": args.expected_state_id,
                     "head_sha": observed.get("revision", {}).get("head_sha") if observed.get("source") == "gitlab-api" else None,
                     "dry_run": args.preflight}
            event["idempotency_identity"] = hashlib.sha256(canonical_bytes(event)).hexdigest()
            with PrivateAudit(args.audit or args.envelope.parent / "operations-audit.jsonl").locked() as journal:
                journal.append({**event, "phase": "result", "policy_evaluation": "DENY",
                    "executed_at": datetime.now(timezone.utc).isoformat(), "gitlab_response": result,
                    "read_after_write": "NOT_ATTEMPTED"})
            print(json.dumps(result))
            return
        executor.policy_source = lambda: json.loads(private_file(args.envelope))
        if operations_mode:
            result = OperationRunner(executor, PrivateAudit(args.audit or args.envelope.parent / "operations-audit.jsonl")).run(
                action, project_id, mr_iid, finding_id=args.finding_id, body=body,
                expected_state_id=args.expected_state_id)
            print(json.dumps(result, ensure_ascii=False))
        elif args.mode == "save-state":
            result = executor.save_review_state(state.value)
            print(json.dumps({"snapshot_id": result.state.snapshot_id, "note_id": result.note_id,
                              "current": result.current}))
        else:
            print(json.dumps(executor.publish(plan, selected=tuple(args.fingerprint)), ensure_ascii=False))
    finally:
        for client in reversed(clients):
            client.close()


if __name__ == "__main__":
    try:
        main()
    except PolicyDenied as exc:
        print(json.dumps({"status": "DENIED_BY_POLICY", "reason": str(exc)}))
