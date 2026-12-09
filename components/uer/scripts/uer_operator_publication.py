#!/usr/bin/env python3
"""Private operator CLI for issuing grants and executing the bounded pilot.

Run outside the reviewer's filesystem and MCP session. Secret files, grant
outputs, ledger, and MCP command config must be operator-owned (mode 0600/0700).
"""

import argparse
import hashlib
import json
import os
import select
import stat
import subprocess
import sys
import time
from pathlib import Path

COMPONENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMPONENT))
sys.path.insert(0, str(COMPONENT / "src"))

from uer_publication.operator_runner import run_authorized_publication, run_authorized_state_write  # noqa: E402
from uer_publication.service import PublicationPlanner, validate_plan  # noqa: E402
from uer_publication.trusted_grants import issue_grant  # noqa: E402
from uer_state.validation import canonical_bytes, validate_state  # noqa: E402


WRITE_TOOLS = frozenset({"create_mr_inline_discussion", "create_mr_internal_note",
                         "post_review_comment", "create_mr_draft_comment", "approve_mr",
                         "create_mr_discussion_reply", "resolve_mr_discussion", "approve_mr_revision_checked"})
READ_TOOLS = frozenset({"get_gitlab_write_context", "get_mr_review_context",
                        "get_mr_diff_version_file", "get_mr_discussion",
                        "get_mr_notes_page", "get_mr_note"})
MR_MANAGEMENT_TOOLS = frozenset({"delete_mr", "mark_mr_ready", "merge_mr", "update_mr_merge_settings"})


def private_file(path: Path) -> bytes:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
            stat.S_IMODE(info.st_mode) & 0o077):
        raise ValueError(f"{path}: expected a private operator-owned regular file")
    return path.read_bytes()


def write_private(path: Path, content: str) -> None:
    parent = path.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or
            stat.S_IMODE(parent.st_mode) & 0o077):
        raise ValueError("grant output directory must be private and operator-owned")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as output:
        output.write(content + "\n")
        output.flush()
        os.fsync(output.fileno())


ALLOWED_READ_TOOLS = READ_TOOLS | frozenset({
    "list_open_mrs", "get_mr_details", "get_mr_diff", "get_source_file", "get_mr_notes",
    "get_mr_review_context_page", "search_mrs", "get_mrs_by_issue", "get_mr_approval_context",
    "list_mr_pipelines", "list_project_pipelines", "list_pipeline_jobs", "get_job_trace"})


class McpCapabilityMismatch(ValueError):
    def __init__(self, *, missing: set[str], unexpected_writes: set[str], unrecognized: set[str]) -> None:
        super().__init__("MCP capability profile does not match the isolated runner role")
        self.diagnostics = {"missing_tools": sorted(missing), "unexpected_write_tools": sorted(unexpected_writes),
                            "unrecognized_tool_count": len(unrecognized)}


class McpProcess:
    def __init__(self, command: list[str], expected_write: str | frozenset[str] | None, *,
                 allowed_write: frozenset[str] | None = None, env: dict[str, str] | None = None,
                 interactive: bool = False) -> None:
        if not command or not all(isinstance(arg, str) and arg for arg in command):
            raise ValueError("MCP command must be a nonempty argv array")
        if any("GITLAB_TOKEN=" in arg or "MCP_AUTH_TOKEN=" in arg for arg in command):
            raise ValueError("tokens must be supplied through private Docker secrets, not argv")
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=None, start_new_session=True, env=env)
        self.buffer = b""
        self.next_id = 1
        try:
            self.request("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                        "clientInfo": {"name": "uer-operator-runner", "version": "1"}})
            self.send({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})
            listing = self.request("tools/list", {})
            names = {tool["name"] for tool in listing["tools"]}
            expected = (expected_write if isinstance(expected_write, frozenset)
                        else ({expected_write} if expected_write else set()))
            # Existing interactive profiles may still advertise this deprecated
            # tool. Never call it; local state does not require a writer profile.
            disabled = {"create_mr_internal_note"}
            # The shared interactive MCP also serves separate MR management workflows.
            if interactive:
                disabled.update(MR_MANAGEMENT_TOOLS)
            available = names - disabled
            actual = available & WRITE_TOOLS
            permitted = expected if allowed_write is None else allowed_write
            if (not permitted <= WRITE_TOOLS or not expected <= permitted or
                    not READ_TOOLS <= names or not expected <= actual or not actual <= permitted or
                    (allowed_write is None and actual != expected) or
                    not available <= ALLOWED_READ_TOOLS | permitted):
                raise McpCapabilityMismatch(missing=set((READ_TOOLS | expected) - names),
                                            unexpected_writes=(actual - permitted) | (available & MR_MANAGEMENT_TOOLS),
                                            unrecognized=available - ALLOWED_READ_TOOLS - WRITE_TOOLS - MR_MANAGEMENT_TOOLS)
            self.tool_names = frozenset(available)
        except Exception:
            self.close()
            raise

    def send(self, message: dict) -> None:
        self.process.stdin.write((json.dumps(message, separators=(",", ":")) + "\n").encode())
        self.process.stdin.flush()

    def _line(self) -> dict:
        deadline = time.monotonic() + 30
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.process.stdout], [], [], remaining)[0]:
                raise TimeoutError("MCP response timed out")
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk or len(self.buffer) + len(chunk) > 2_000_000:
                raise RuntimeError("MCP response ended or exceeded size limit")
            self.buffer += chunk
        line, self.buffer = self.buffer.split(b"\n", 1)
        return json.loads(line)

    def request(self, method: str, params: dict) -> dict:
        request_id = self.next_id
        self.next_id += 1
        self.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        while True:
            response = self._line()
            if response.get("id") != request_id:
                continue
            if "error" in response:
                raise RuntimeError(f"MCP {method} failed: {response['error']}")
            return response["result"]

    def call(self, name: str, arguments: dict) -> dict:
        if name == "create_mr_internal_note":
            raise PermissionError("MR state notes are disabled; state is stored locally")
        if name not in self.tool_names:
            raise PermissionError("MCP tool is unavailable to this UER profile")
        return self.request("tools/call", {"name": name, "arguments": arguments})

    def close(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        for stream in (self.process.stdin, self.process.stdout):
            if stream is not None:
                stream.close()


def _confirm(plan: dict, selected: tuple[str, ...], action: str) -> None:
    print(f"{action}: {plan['project_id']}!{plan['mr_iid']} review={plan['review_id']}")
    print(f"plan_digest={plan['plan_digest']}")
    print(f"HEAD={plan['git_snapshot']['head_sha']} diff_version={plan['git_snapshot']['diff_version_id']}")
    for item in plan["items"]:
        if item["fingerprint"] in selected:
            print(f"fingerprint={item['fingerprint']} {item['new_path']}:{item['new_line']}")
            print(item["body"])
    with open("/dev/tty", "r+") as terminal:
        terminal.write("Type APPROVE 388!6249 to continue: ")
        terminal.flush()
        if terminal.readline().strip() != "APPROVE 388!6249":
            raise PermissionError("operator confirmation was not given")


def execute_plan(plan: dict, state_value: dict, *, selected: tuple[str, ...],
                 issuer: str, actor_id: int, state_key: bytes, publisher_key: bytes,
                 grant_store: Path, read_call, state_write_call, publisher_write_call,
                 state_root: Path | None = None) -> dict:
    """Parent-only composition of existing pilot operations after one confirmation.

    This assertion is not a human-identity verifier. The trusted parent must
    obtain approval for the exact state, plan and four possible POSTs first.
    Keys and write profiles must never be passed to the independent reviewer.
    """
    from uer_state import ReviewStateRepository
    from uer_state.assembly import build_local_state
    from uer_state.mcp_gateway import GitLabMcpGateway

    validate_plan(plan)
    source = validate_state(state_value)
    if set(selected) != {item["fingerprint"] for item in plan["items"] if item["action"] == "create"}:
        raise ValueError("combined pilot execution requires the complete approved selection")
    gateway = GitLabMcpGateway(read_call)
    details = gateway._decode(read_call("get_mr_details", {
        "projectId": str(plan["project_id"]), "mrIid": plan["mr_iid"]}))
    if details.get("state") != "opened" or details.get("target_branch") != "iss_master_rev":
        raise ValueError("pilot MR must remain opened on iss_master_rev")
    context = gateway.get_review_context(plan["project_id"], plan["mr_iid"])
    planner = PublicationPlanner()
    patches = planner.read_patches(gateway, source, context)
    for item in plan["items"]:
        if any(note.get("body", "").strip() == item["body"] or
               (note.get("body", "").startswith(item["body"] + "\n\n<!-- UER-PUB/v1:") and
                f"<!-- UER-PUB/v1:{item['fingerprint']} -->" not in note.get("body", ""))
               for discussion in context["discussions"] for note in discussion["notes"]):
            raise ValueError("matching discussion exists without the approved fingerprint")
    fresh = planner.plan(source, context, patches, [
        {key: item[key] for key in ("finding_id", "side", "line", "body", "old_path", "new_path")}
        for item in plan["items"]])
    # A completed rerun may only differ by the existing publication link.
    for actual, expected in zip(fresh["items"], plan["items"]):
        if actual != expected and not (actual["status"] == "ALREADY_PUBLISHED" and
                all(actual[key] == expected[key] for key in expected if key not in
                    {"existing_discussion_id", "action", "status", "reason"})):
            raise ValueError("current publication plan differs from approved content")
    initial = run_authorized_state_write(
        plan, state_value, state_grant=issue_grant(
            plan, selected, issuer=issuer, operation="persist_review_state", actor_id=actor_id,
            secret=state_key, state_sha256=hashlib.sha256(canonical_bytes(state_value)).hexdigest()),
        state_key=state_key, grant_store=grant_store, issuer=issuer, actor_id=actor_id,
        read_call=read_call, state_write_call=state_write_call, state_root=state_root)
    print(json.dumps({"storage_path": initial.storage_path, "current": initial.current}), flush=True)
    if initial.current is not True:
        raise RuntimeError("initial state is no longer current; publication stopped")
    result = run_authorized_publication(
        plan, selected=selected,
        publisher_grant=issue_grant(plan, selected, issuer=issuer,
            operation="publish_inline_discussions", actor_id=actor_id, secret=publisher_key),
        state_grant=issue_grant(plan, selected, issuer=issuer,
            operation="persist_publication_events", actor_id=actor_id, secret=state_key),
        publisher_key=publisher_key, state_key=state_key, grant_store=grant_store,
        issuer=issuer, actor_id=actor_id, read_call=read_call,
        state_write_call=state_write_call, publisher_write_call=publisher_write_call, state_root=state_root)
    repository, backend = build_local_state(gateway, plan["project_id"], plan["mr_iid"], actor_id, root=state_root)
    history = repository.list_history(plan["project_id"], plan["mr_iid"])
    output = {"publication": result, "recovery_status": history.status,
              "storage_path": str(backend.database_path),
              "latest_snapshot_id": history.latest.snapshot_id if history.latest else None}
    print(json.dumps(output, ensure_ascii=False), flush=True)
    if history.status != "READY" or any(item["status"] not in
            {"PUBLISHED", "RECOVERED", "ALREADY_PUBLISHED"} for item in result):
        raise RuntimeError("publication incomplete; reconcile IDs and state before retry")
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("issue-state", "write-state", "issue", "publish", "execute"))
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--fingerprint", action="append", required=True)
    parser.add_argument("--publisher-key", type=Path)
    parser.add_argument("--state-key", type=Path, required=True)
    parser.add_argument("--publisher-grant", type=Path)
    parser.add_argument("--state-grant", type=Path)
    parser.add_argument("--state-file", type=Path)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--actor-id", type=int, required=True)
    parser.add_argument("--grant-store", type=Path)
    parser.add_argument("--mcp-config", type=Path)
    parser.add_argument("--confirmed-plan-digest", help="Parent operator assertion after explicit human approval; execute only")
    parser.add_argument("--confirmed-state-sha256", help="Exact canonical state digest approved by the human")
    args = parser.parse_args()
    if args.mode != "execute" and (args.state_grant is None or args.confirmed_plan_digest or args.confirmed_state_sha256):
        parser.error("existing modes require --state-grant and interactive confirmation")
    plan = json.loads(args.plan.read_text())
    validate_plan(plan)
    selected = tuple(args.fingerprint)
    if (plan["project_id"], plan["mr_iid"], args.actor_id) != (388, 6249, 83):
        raise ValueError("CLI is limited to project 388 MR 6249 actor 83")
    state_key = private_file(args.state_key)
    publisher_key = private_file(args.publisher_key) if args.publisher_key else None
    if args.mode in {"issue", "publish", "execute"} and (publisher_key is None or
            (args.mode != "execute" and args.publisher_grant is None) or publisher_key == state_key):
        raise ValueError("publication requires distinct keys and a publisher grant path")
    if args.mode in {"issue-state", "write-state", "execute"} and args.state_file is None:
        raise ValueError("initial state operation requires --state-file")
    state_value = json.loads(args.state_file.read_text()) if args.state_file else None
    if state_value is not None:
        state = validate_state(state_value)
        state_git = state.value["git_snapshot"]
        plan_git = plan["git_snapshot"]
        if (state.mr != (388, 6249) or state.snapshot_id != plan["review_state_id"] or
                state.value["review_id"] != plan["review_id"] or
                any(state_git[state_key] != plan_git[plan_key] for state_key, plan_key in
                    (("base_sha", "base_sha"), ("target_sha", "start_sha"),
                     ("head_sha", "head_sha"), ("target_branch_head_sha", "target_branch_head_sha"),
                     ("diff_version_id", "diff_version_id")))):
            raise ValueError("state file is not the approved plan's initial state")
        print("state_sha256=" + hashlib.sha256(canonical_bytes(state_value)).hexdigest())
    if args.confirmed_plan_digest or args.confirmed_state_sha256:
        if (args.confirmed_plan_digest != plan["plan_digest"] or state_value is None or
                args.confirmed_state_sha256 != hashlib.sha256(canonical_bytes(state_value)).hexdigest()):
            raise PermissionError("parent confirmation differs from validated plan or exact state digest")
    else:
        _confirm(plan, selected, args.mode)
    if args.mode == "issue-state":
        digest = hashlib.sha256(canonical_bytes(state_value)).hexdigest()
        grant = issue_grant(plan, selected, issuer=args.issuer,
                            operation="persist_review_state", actor_id=83,
                            secret=state_key, state_sha256=digest)
        write_private(args.state_grant, grant)
        print("Exact initial-state grant issued in a private file.")
        return
    if args.mode == "issue":
        publisher = issue_grant(plan, selected, issuer=args.issuer,
                                operation="publish_inline_discussions", actor_id=83,
                                secret=publisher_key)
        state = issue_grant(plan, selected, issuer=args.issuer,
                            operation="persist_publication_events", actor_id=83,
                            secret=state_key)
        write_private(args.publisher_grant, publisher)
        write_private(args.state_grant, state)
        print("Two independent grants issued in private files.")
        return
    if args.grant_store is None or args.mcp_config is None:
        raise ValueError("write operations require --grant-store and --mcp-config")
    config = json.loads(private_file(args.mcp_config))
    clients = []
    try:
        read = McpProcess(config["read"], None); clients.append(read)
        if args.mode == "write-state":
            result = run_authorized_state_write(
                plan, state_value,
                state_grant=private_file(args.state_grant).decode().strip(),
                state_key=state_key, grant_store=args.grant_store,
                issuer=args.issuer, actor_id=83, read_call=read.call,
                state_write_call=None)
            print(json.dumps({"storage_path": result.storage_path, "current": result.current}))
            return
        publisher = McpProcess(config["review_publisher"], "create_mr_inline_discussion")
        clients.append(publisher)
        if args.mode == "execute":
            execute_plan(plan, state_value, selected=selected, issuer=args.issuer,
                         actor_id=args.actor_id, state_key=state_key,
                         publisher_key=publisher_key, grant_store=args.grant_store,
                         read_call=read.call, state_write_call=None,
                         publisher_write_call=publisher.call)
            return
        result = run_authorized_publication(
            plan, selected=selected,
            publisher_grant=private_file(args.publisher_grant).decode().strip(),
            state_grant=private_file(args.state_grant).decode().strip(),
            publisher_key=publisher_key, state_key=state_key,
            grant_store=args.grant_store, issuer=args.issuer, actor_id=83,
            read_call=read.call, state_write_call=None,
            publisher_write_call=publisher.call)
        print(json.dumps(result, ensure_ascii=False))
    finally:
        for client in reversed(clients):
            client.close()


if __name__ == "__main__":
    main()
