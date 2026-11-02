"""Host-side assembly of separate MCP profiles for Hybrid state and publication."""

from uer_state import ReviewStateRepository
from uer_state.gitlab import GitLabStateBackend, GitLabStateWriter, IdentityPolicy
from uer_state.mcp_gateway import GitLabMcpGateway, McpTrustedContext, ToolCall

from uer_publication.operator_runner import _only

from .policy import PolicyAuthority
from .service import HybridExecutor


def build_hybrid_executor(*, envelope: dict, verification_key: bytes,
                          project_id: int, mr_iid: int, actor_id: int,
                          read_call: ToolCall, state_write_call: ToolCall,
                          publisher_write_call: ToolCall,
                          discussion_write_call: ToolCall | None = None,
                          approver_write_call: ToolCall | None = None,
                          dry_run: bool = False) -> HybridExecutor:
    """Only the protected operator process may supply keys and MCP invokers."""
    authority = PolicyAuthority(verification_key)
    policy = authority.verify(envelope)
    if (project_id != policy["project_id"] or mr_iid not in policy["mr_iids"] or
            type(actor_id) is not int or actor_id < 1):
        raise ValueError("host execution identity differs from signed policy scope")
    state_context = McpTrustedContext(read_call, project_id, mr_iid,
                                      allowed_operations=frozenset({"state_writer"}))
    publication_context = McpTrustedContext(read_call, project_id, mr_iid,
                                            allowed_operations=frozenset({"review_publisher"}))
    state_gateway = GitLabMcpGateway(read_call,
                                     write_call=_only(state_write_call, "create_mr_internal_note"),
                                     trusted_context=state_context)
    publisher_gateway = GitLabMcpGateway(read_call,
                                         write_call=_only(publisher_write_call,
                                                          "create_mr_inline_discussion"),
                                         trusted_context=publication_context)
    identity = IdentityPolicy(state_writer_ids={actor_id}, review_publisher_ids={actor_id},
                              discussion_writer_ids={actor_id},  # Attribution of prior replies; gateway still gates write capability.
                              mr_approver_ids={actor_id} if approver_write_call or dry_run else set(),
                              project_ids={project_id})
    if discussion_write_call is not None:
        discussion_context = McpTrustedContext(discussion_write_call, project_id, mr_iid,
                                                allowed_operations=frozenset({"discussion_writer"}))
        def discussion_only(name: str, arguments: dict) -> dict:
            if name not in {"create_mr_discussion_reply", "resolve_mr_discussion"}:
                raise PermissionError("discussion writer cannot call a different operation")
            return discussion_write_call(name, arguments)
        publisher_gateway = GitLabMcpGateway(read_call, write_call=discussion_only,
                                             trusted_context=discussion_context)
    if approver_write_call is not None:
        approval_context = McpTrustedContext(approver_write_call, project_id, mr_iid,
                                             allowed_operations=frozenset({"mr_approver"}))
        publisher_gateway = GitLabMcpGateway(approver_write_call,
            write_call=_only(approver_write_call, "approve_mr_revision_checked"),
            trusted_context=approval_context)
    if dry_run:
        # Construct no write invoker. The identity is evaluated on the read connection only.
        dry_context = McpTrustedContext(read_call, project_id, mr_iid,
            allowed_operations=frozenset({"mr_approver", "discussion_writer"}))
        publisher_gateway = GitLabMcpGateway(read_call, trusted_context=dry_context)
    backend = GitLabStateBackend(state_gateway, {actor_id})
    writer = GitLabStateWriter(backend, state_gateway, identity)
    executor = HybridExecutor(authority, envelope, publisher_gateway,
                              ReviewStateRepository(backend), writer, identity)
    executor.dry_run = dry_run
    return executor
