#!/usr/bin/env python3
"""Protected host entry point for policy-controlled state, publication and discussion writes."""

import argparse
import json
import sys
from pathlib import Path

COMPONENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMPONENT))
sys.path.insert(0, str(COMPONENT / "src"))

from scripts.uer_operator_publication import McpProcess, private_file  # noqa: E402
from uer_hybrid.operator_runner import build_hybrid_executor  # noqa: E402
from uer_publication.service import validate_plan  # noqa: E402
from uer_state.validation import validate_state  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("save-state", "publish", "reply", "resolve"))
    parser.add_argument("--envelope", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--mcp-config", required=True, type=Path)
    parser.add_argument("--state-file", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--fingerprint", action="append")
    parser.add_argument("--finding-id")
    parser.add_argument("--reply-file", type=Path)
    parser.add_argument("--expected-state-id")
    parser.add_argument("--preflight", action="store_true", help="Read and verify all gates; deny every write")
    args = parser.parse_args()
    envelope = json.loads(private_file(args.envelope))
    key = private_file(args.key)
    config = json.loads(private_file(args.mcp_config))
    discussion_mode = args.mode in {"reply", "resolve"}
    if discussion_mode:
        if (not args.finding_id or args.reply_file is None or not args.expected_state_id or
                args.state_file or args.plan or args.fingerprint):
            raise ValueError("discussion operation requires finding ID, reply file and expected state ID only")
        project_id, mr_iid = config["project_id"], config["mr_iid"]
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
    clients = []
    def absent(_name: str, _arguments: dict) -> dict:
        raise PermissionError("write capability is absent in this execution mode")
    try:
        read = McpProcess(config["read"], None); clients.append(read)
        writer_call = publisher_call = absent
        discussion_call = None
        if discussion_mode:
            discussion = McpProcess(config["discussion_writer"], frozenset({
                "create_mr_discussion_reply", "resolve_mr_discussion"}))
            clients.append(discussion)
            # Bind identity to the actual writer connection, not only to a read token.
            from uer_state.mcp_gateway import GitLabMcpGateway
            identity = GitLabMcpGateway._decode(discussion.call("get_gitlab_write_context", {
                "projectId": str(project_id), "mrIid": mr_iid}))
            if (identity.get("project_id") != project_id or identity.get("mr_iid") != mr_iid or
                    identity.get("user", {}).get("id") != actor_id or
                    identity.get("membership", {}).get("user_id") != actor_id or
                    identity.get("membership", {}).get("state") != "active"):
                raise PermissionError("discussion writer token differs from configured actor")
            discussion_call = discussion.call
        else:
            writer = McpProcess(config["state_writer"], "create_mr_internal_note"); clients.append(writer)
            writer_call = writer.call
            if args.mode == "publish":
                publisher = McpProcess(config["review_publisher"], "create_mr_inline_discussion")
                clients.append(publisher)
                publisher_call = publisher.call
        executor = build_hybrid_executor(
            envelope=envelope, verification_key=key, project_id=project_id,
            mr_iid=mr_iid, actor_id=actor_id, read_call=read.call,
            state_write_call=writer_call, publisher_write_call=publisher_call,
            discussion_write_call=discussion_call)
        if discussion_mode:
            history = executor.repository.list_history(project_id, mr_iid)
            if history.status != "READY" or history.latest is None or history.latest.snapshot_id != args.expected_state_id:
                raise ValueError("current trusted state differs from selected follow-up")
            details = executor.gateway._decode(read.call('get_mr_details', {
                'projectId': str(project_id), 'mrIid': mr_iid}))
            if details.get('state') != 'opened' or details.get('sha') != history.latest.value['git_snapshot']['head_sha']:
                raise ValueError('MR is closed or its HEAD changed')
            operation = executor.reply_to_discussion if args.mode == 'reply' else executor.resolve_discussion
            if args.preflight:
                # The normal operation runs through policy, evidence and duplicate gates.
                def block_write(name: str, arguments: dict) -> dict:
                    raise PermissionError('PREFLIGHT_READY: ' + name)
                executor.gateway.write_call = block_write
            result = operation(args.finding_id, project_id, mr_iid, follow_up_body=body)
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
    main()
