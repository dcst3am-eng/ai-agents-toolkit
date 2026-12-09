"""Parent assembly: one interactive MCP connection or explicit autonomous profiles."""

from contextlib import contextmanager
from pathlib import Path

from uer_state.gitlab import IdentityPolicy
from uer_state.local import LocalStateWriter
from uer_state.assembly import build_local_state
from uer_state.mcp_gateway import GitLabMcpGateway, McpTrustedContext, ToolCall

from uer_publication.operator_runner import _only

from .policy import PolicyAuthority
from .service import HybridExecutor, McpCapabilityMissing


INTERACTIVE_WRITE_TOOLS = frozenset({"create_mr_inline_discussion",
                                    "create_mr_discussion_reply", "resolve_mr_discussion", "approve_mr_revision_checked"})
_TOOL_OPERATIONS = {"create_mr_inline_discussion": "review_publisher",
                    "create_mr_discussion_reply": "discussion_writer", "resolve_mr_discussion": "discussion_writer",
                    "approve_mr_revision_checked": "mr_approver"}


def build_hybrid_executor(*, envelope: dict, verification_key: bytes,
                          project_id: int, mr_iid: int, actor_id: int,
                          read_call: ToolCall, state_write_call: ToolCall | None = None,
                          publisher_write_call: ToolCall,
                          discussion_write_call: ToolCall | None = None,
                          approver_write_call: ToolCall | None = None,
                          dry_run: bool = False, state_root: Path | None = None) -> HybridExecutor:
    """Protected operator assembly; the legacy state_write_call is unused."""
    authority = PolicyAuthority(verification_key)
    policy = authority.verify(envelope)
    if (project_id != policy["project_id"] or mr_iid not in policy["mr_iids"] or
            type(actor_id) is not int or actor_id < 1):
        raise ValueError("host execution identity differs from signed policy scope")
    state_context = McpTrustedContext(read_call, project_id, mr_iid,
                                      allowed_operations=frozenset({"state_writer"}))
    publication_context = McpTrustedContext(read_call, project_id, mr_iid,
                                            allowed_operations=frozenset({"review_publisher"}))
    state_gateway = GitLabMcpGateway(read_call, trusted_context=state_context)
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
    repository, backend = build_local_state(state_gateway, project_id, mr_iid, actor_id, root=state_root)
    writer = LocalStateWriter(backend, state_gateway, identity)
    executor = HybridExecutor(authority, envelope, publisher_gateway,
                              repository, writer, identity)
    executor.dry_run = dry_run
    return executor


def build_executor(*, project_id: int, mr_iid: int, mcp_call: ToolCall | None = None,
                   mode: str = "interactive", prior_policy_scope: str = "none",
                   envelope: dict | None = None, write_tools: frozenset[str] = INTERACTIVE_WRITE_TOOLS,
                   state_root: Path | None = None,
                   **autonomous_options) -> HybridExecutor:
    """Normal host entrypoint: one controlled MCP, API-observed actor, no HMAC.

    prior_policy_scope is trusted host configuration, never inferred from MR
    notes. A known applicable or unresolved earlier signed scope must use the
    explicit autonomous entrypoint. Denials never change modes.
    """
    from .policy import PolicyDenied
    if mode == "autonomous":
        return build_hybrid_executor(project_id=project_id, mr_iid=mr_iid,
                                     envelope=envelope, state_root=state_root, **autonomous_options)
    if mode != "interactive" or prior_policy_scope != "none" or envelope is not None or autonomous_options:
        raise PolicyDenied("interactive mode cannot ignore signed policy configuration or unknown scope")
    if not callable(mcp_call):
        raise PolicyDenied("interactive mode requires an existing MCP tool invoker")
    if not isinstance(write_tools, frozenset) or not write_tools <= INTERACTIVE_WRITE_TOOLS:
        raise PolicyDenied("unknown interactive MCP write capability")
    context = McpTrustedContext(mcp_call, project_id, mr_iid,
        allowed_operations=frozenset({"state_writer"} | {_TOOL_OPERATIONS[tool] for tool in write_tools}),
        retry_tool_error=True)
    # Reuse identity validation against the current MCP user, never an operator
    # actor allowlist or a second identity registry.
    gateway = GitLabMcpGateway(mcp_call, trusted_context=context)
    actor_id = gateway.get_current_user().get("id")
    if type(actor_id) is not int or actor_id <= 0:
        raise PolicyDenied("actual GitLab actor is unavailable")
    identity = IdentityPolicy(state_writer_ids={actor_id}, review_publisher_ids={actor_id},
                              discussion_writer_ids={actor_id}, mr_approver_ids={actor_id},
                              project_ids={project_id})
    if context.allowed_operations:
        identity.authorize(next(iter(context.allowed_operations)), project_id, gateway)
    repository, backend = build_local_state(gateway, project_id, mr_iid, actor_id, root=state_root)
    executor = HybridExecutor(None, None, gateway, repository,
                              LocalStateWriter(backend, gateway, identity), identity, mode="interactive")
    def controlled_write(name: str, arguments: dict) -> dict:
        if name not in write_tools or executor._active_batch is None or executor.dry_run:
            raise PolicyDenied("a confirmed batch is required for controlled MCP writes")
        executor._assert_batch_binding()
        return mcp_call(name, arguments)
    executor.interactive_write_tools = write_tools
    gateway.write_call = controlled_write
    return executor


def build_interactive_executor(**options) -> HybridExecutor:
    """Explicit spelling of the default interactive host entrypoint."""
    return build_executor(mode="interactive", **options)


@contextmanager
def connected_interactive_executor(*, command: list[str], project_id: int, mr_iid: int,
                                   prior_policy_scope: str = "none",
                                   write_tools: frozenset[str] | None = None,
                                   state_root: Path | None = None,
                                   env: dict[str, str] | None = None):
    """Reuse the existing stdio transport with the host's configured MCP argv.

    Keep this context alive while displaying prepare_batch and waiting for chat
    consent. No private operator config, grant, key or additional profile is
    read or created. This does not magically import native Codex MCP tools.
    The installed component root and src must be on the host's Python path.
    """
    from .policy import PolicyDenied
    if prior_policy_scope != "none":
        raise PolicyDenied("signed policy applicability must be resolved before connecting interactively")
    from scripts.uer_operator_publication import McpProcess
    if write_tools is not None and (not isinstance(write_tools, frozenset) or not write_tools <= INTERACTIVE_WRITE_TOOLS):
        raise PolicyDenied("unknown interactive MCP write capability")
    process = McpProcess(command, write_tools, interactive=True,
                         **({"allowed_write": INTERACTIVE_WRITE_TOOLS} if write_tools is None else {}),
                         **({"env": env} if env is not None else {}))
    observed = frozenset(process.tool_names & INTERACTIVE_WRITE_TOOLS) if write_tools is None else write_tools

    def call(name: str, arguments: dict) -> dict:
        if name == "get_mr_review_context_page" and name not in process.tool_names:
            raise McpCapabilityMissing("get_review_context", name)
        if name in {"list_project_pipelines", "list_pipeline_jobs"} and name not in process.tool_names:
            raise McpCapabilityMissing("check_paritet_deployment", name)
        return process.call(name, arguments)

    try:
        yield build_executor(project_id=project_id, mr_iid=mr_iid, mcp_call=call,
                             write_tools=observed, state_root=state_root)
    finally:
        process.close()
