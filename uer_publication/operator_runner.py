"""Operator-side publication assembly; never import this from the reviewer role.

The caller owns three MCP invokers: read, state-writer, and discussion-publisher.
Write invokers must be backed by separate MCP capability-profile connections.
"""

import hashlib
from pathlib import Path

from uer_state import ReviewStateRepository
from uer_state.gitlab import ApprovalRequired, GitLabStateBackend, GitLabStateWriter, IdentityPolicy
from uer_state.mcp_gateway import GitLabMcpGateway, McpTrustedContext, ToolCall
from uer_state.validation import canonical_bytes, validate_state

from .service import ControlledPublisher, validate_plan
from .trusted_grants import GrantedStateWriter, OneUseGrantStore, OperatorGrantVerifier


def _only(call: ToolCall, name: str) -> ToolCall:
    def invoke(tool_name: str, arguments: dict) -> dict:
        if tool_name != name:
            raise ApprovalRequired("write invoker cannot call a different operation")
        return call(tool_name, arguments)
    return invoke


def run_authorized_state_write(plan: dict, state_value: dict, *, state_grant: str,
                               state_key: bytes, grant_store: Path, issuer: str,
                               actor_id: int, read_call: ToolCall,
                               state_write_call: ToolCall) -> object:
    """Persist the exact initial state under its own one-use state grant."""
    validate_plan(plan)
    state = validate_state(state_value)
    state_git = state.value["git_snapshot"]
    plan_git = plan["git_snapshot"]
    if ((plan["project_id"], plan["mr_iid"], actor_id) != (388, 6249, 83) or
            state.mr != (388, 6249) or state.snapshot_id != plan["review_state_id"] or
            state.value["review_id"] != plan["review_id"] or
            any(state_git[state_key] != plan_git[plan_key] for state_key, plan_key in
                (("base_sha", "base_sha"), ("target_sha", "start_sha"),
                 ("head_sha", "head_sha"), ("target_branch_head_sha", "target_branch_head_sha"),
                 ("diff_version_id", "diff_version_id")))):
        raise ApprovalRequired("initial state differs from the signed pilot plan")
    selected = tuple(item["fingerprint"] for item in plan["items"] if item["action"] == "create")
    digest = hashlib.sha256(canonical_bytes(state_value)).hexdigest()
    verifier = OperatorGrantVerifier(plan, selected=selected, issuer=issuer,
                                     operation="persist_review_state", actor_id=83,
                                     secret=state_key, store=OneUseGrantStore(grant_store),
                                     state_sha256=digest)
    if not verifier.inspect(plan["plan_digest"], selected, state_grant):
        raise ApprovalRequired("initial state grant is invalid")
    context = McpTrustedContext(read_call, 388, 6249,
                                allowed_operations=frozenset({"state_writer"}))
    gateway = GitLabMcpGateway(read_call,
                               write_call=_only(state_write_call, "create_mr_internal_note"),
                               trusted_context=context)
    backend = GitLabStateBackend(gateway, {83})
    policy = IdentityPolicy(state_writer_ids={83}, project_ids={388})
    writer = GitLabStateWriter(backend, gateway, policy)
    granted = GrantedStateWriter(writer, plan, selected, verifier, state_grant)
    return granted.persist(state_value, action="persist_review_state")


def run_authorized_publication(plan: dict, *, selected: tuple[str, ...],
                               publisher_grant: str, state_grant: str,
                               publisher_key: bytes, state_key: bytes,
                               grant_store: Path, issuer: str, actor_id: int,
                               read_call: ToolCall, state_write_call: ToolCall,
                               publisher_write_call: ToolCall) -> list[dict]:
    """Publish one exact plan with two independent operator-issued grants.

    The runner's keys, grant store, and write invokers must not exist in the
    reviewer's environment. No GitLab POST occurs before both grants validate.
    """
    validate_plan(plan)
    if (plan["project_id"], plan["mr_iid"]) != (388, 6249) or actor_id != 83:
        raise ApprovalRequired("pilot runner is bound to project 388 MR 6249 actor 83")
    store = OneUseGrantStore(grant_store)
    publisher_verifier = OperatorGrantVerifier(
        plan, selected=selected, issuer=issuer, operation="publish_inline_discussions",
        actor_id=actor_id, secret=publisher_key, store=store)
    state_verifier = OperatorGrantVerifier(
        plan, selected=selected, issuer=issuer, operation="persist_publication_events",
        actor_id=actor_id, secret=state_key, store=store)
    # Preflight both signatures without consuming either grant. The actual
    # one-use claims are made by the verifier immediately before each write.
    if not publisher_verifier.inspect(plan["plan_digest"], selected, publisher_grant):
        raise ApprovalRequired("publisher grant is invalid")
    if not state_verifier.inspect(plan["plan_digest"], selected, state_grant):
        raise ApprovalRequired("state writer grant is invalid")
    state_context = McpTrustedContext(read_call, 388, 6249,
                                      allowed_operations=frozenset({"state_writer"}))
    publisher_context = McpTrustedContext(read_call, 388, 6249,
                                          allowed_operations=frozenset({"review_publisher"}))
    state_gateway = GitLabMcpGateway(read_call,
                                     write_call=_only(state_write_call, "create_mr_internal_note"),
                                     trusted_context=state_context)
    publisher_gateway = GitLabMcpGateway(read_call,
                                         write_call=_only(publisher_write_call,
                                                          "create_mr_inline_discussion"),
                                         trusted_context=publisher_context)
    policy = IdentityPolicy(state_writer_ids={actor_id}, review_publisher_ids={actor_id},
                            project_ids={388})
    backend = GitLabStateBackend(state_gateway, {actor_id})
    writer = GitLabStateWriter(backend, state_gateway, policy)
    audit_reference = "grant-" + hashlib.sha256(publisher_grant.encode("utf-8")).hexdigest()[:32]
    granted_writer = GrantedStateWriter(writer, plan, selected, state_verifier, state_grant,
                                        publisher_audit_reference=audit_reference)
    publisher = ControlledPublisher(publisher_gateway, ReviewStateRepository(backend),
                                    granted_writer, policy, publisher_verifier)
    return publisher.publish(plan, selected_fingerprints=selected,
                             approval_reference=publisher_grant,
                             action="publish_inline_discussions")
