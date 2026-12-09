#!/usr/bin/env python3
"""Internal parent transport for an authorized review batch over existing stdio MCP.

The parent, not the user/reviewer, drives this session. It is not an approval
source: review_authorized asserts the user's bounded review request; user_confirmed
asserts consent to an exact batch. Neither flag is inferred from GitLab content.
No operator key/config/grant is loaded or generated.
"""
import argparse
import json
import os
from pathlib import Path
import stat
import sys
import tomllib

COMPONENT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(COMPONENT), str(COMPONENT / "src")]

from scripts.uer_operator_publication import McpCapabilityMismatch  # noqa: E402
from uer_hybrid.operator_runner import connected_interactive_executor  # noqa: E402
from uer_hybrid.policy import PolicyDenied  # noqa: E402
from uer_hybrid.post_merge import check_merge_pipeline, check_paritet_deployment  # noqa: E402
from uer_hybrid.service import BatchRevisionChanged, McpCapabilityMissing  # noqa: E402
from uer_state.local import LocalPersistResult  # noqa: E402
from uer_state.validation import InvalidPolicyRevision  # noqa: E402

MAX_MESSAGE_BYTES = 4_000_000


def load_stdio_server(path: Path, name: str) -> tuple[list[str], dict[str, str]]:
    """Read only the already configured server; never print its environment."""
    config = tomllib.loads(path.read_text())
    server = config.get("mcp_servers", {}).get(name)
    if (not isinstance(server, dict) or server.get("enabled", True) is not True or
            "url" in server or "cwd" in server):
        raise ValueError("an enabled stdio MCP server without a separate cwd is required")
    command, args = server.get("command"), server.get("args", [])
    values, names = server.get("env", {}), server.get("env_vars", [])
    if (not isinstance(command, str) or not command or not isinstance(args, list) or
            not all(isinstance(arg, str) and arg for arg in args) or
            not isinstance(values, dict) or
            not all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()) or
            not isinstance(names, list) or not all(isinstance(k, str) for k in names)):
        raise ValueError("invalid configured stdio MCP command/environment")
    # Match subprocess inheritance and configured per-server overrides. Secrets
    # remain in process environment or existing mounts, never in output/argv.
    env = os.environ.copy()
    env.update({name: os.environ[name] for name in names if name in os.environ})
    env.update(values)
    return [command, *args], env


def _result_json(value):
    if isinstance(value, LocalPersistResult):
        return {"state": {"value": value.state.value}, "storage_path": value.storage_path,
                "current": value.current}
    raise TypeError("unsupported workflow result")


def respond(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=_result_json), flush=True)


def load_operations(path: str) -> list:
    if not isinstance(path, str) or not Path(path).is_absolute():
        raise ValueError("operations_file must be an absolute path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("operations_file must be a private regular file owned by the parent user")
        raw = source.read(MAX_MESSAGE_BYTES + 1)
    if len(raw) > MAX_MESSAGE_BYTES:
        raise ValueError("operations_file exceeds the message size limit")
    operations = json.loads(raw)
    if not isinstance(operations, list):
        raise ValueError("operations_file must contain a JSON array")
    return operations


def serve(executor, project_id: int, mr_iid: int) -> None:
    while True:
        raw = sys.stdin.buffer.readline(MAX_MESSAGE_BYTES + 1)
        if not raw:
            return
        if len(raw) > MAX_MESSAGE_BYTES:
            respond({"error": {"code": "MESSAGE_TOO_LARGE"}})
            return
        try:
            request = json.loads(raw)
            if not isinstance(request, dict):
                raise ValueError("object required")
            method = request.get("method")
            if method == "history" and set(request) == {"method"}:
                history = executor.repository.list_history(project_id, mr_iid)
                result = {"status": history.status, "history": [state.value for state in history.history],
                          "diagnostics": list(history.diagnostics),
                          "duplicate_note_ids": list(history.duplicate_note_ids)}
            elif method == "check_merge_pipeline" and set(request) in (
                    {"method", "expected_merge_sha"}, {"method", "expected_merge_sha", "required_job"}):
                result = check_merge_pipeline(executor.gateway.read_call, project_id, mr_iid,
                                              request["expected_merge_sha"], required_job=request.get("required_job"))
            elif method == "check_paritet_deployment" and set(request) == {"method", "expected_merge_sha"}:
                result = check_paritet_deployment(executor.gateway.read_call, project_id, mr_iid,
                                                  request["expected_merge_sha"])
            elif method == "prepare" and set(request) == {"method", "operations"}:
                result = executor.prepare_batch(project_id, mr_iid, request["operations"])
            elif method == "prepare" and set(request) == {"method", "operations_file"}:
                result = executor.prepare_batch(project_id, mr_iid, load_operations(request["operations_file"]))
            elif method == "execute":
                if set(request) - {"method", "user_confirmed", "review_authorized"} not in ({"preview"}, {"batch_id"}):
                    raise ValueError("execute requires exactly one preview or batch_id")
                binding = request.get("batch_id", request.get("preview"))
                expected_type = str if "batch_id" in request else dict
                if not isinstance(binding, expected_type):
                    raise ValueError("invalid batch binding")
                result = executor.execute_batch(binding, user_confirmed=request.get("user_confirmed", False),
                                                review_authorized=request.get("review_authorized", False))
            elif method == "close" and set(request) == {"method"}:
                respond({"result": "closed"})
                return
            else:
                raise ValueError("unsupported session message")
            respond({"result": result})
        except McpCapabilityMissing as exc:
            operation = method if exc.operation == "check_merge_pipeline" else exc.operation
            respond({"error": {"code": "MCP_CAPABILITY_MISSING", "operation": operation, "tool": exc.tool}})
        except (BatchRevisionChanged, InvalidPolicyRevision) as exc:
            respond({"error": {"code": type(exc).__name__, "message": str(exc)}})
        except (PolicyDenied, ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
            # Arbitrary tool errors/payloads may contain sensitive text. Detailed
            # technical checks are in the bounded preview, not raw exceptions.
            respond({"error": {"code": type(exc).__name__,
                       "message": "Request refused or verification inconclusive; reconcile and refresh the bounded preview."}})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mcp-server", required=True)
    parser.add_argument("--codex-config", type=Path,
                        default=Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))) / "config.toml")
    parser.add_argument("--project-id", type=int, required=True)
    parser.add_argument("--mr-iid", type=int, required=True)
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--prior-policy-scope", choices=("none", "applicable", "unknown"), default="none")
    args = parser.parse_args()
    reason = "PRIOR_POLICY_SCOPE_UNRESOLVED"
    try:
        if args.prior_policy_scope != "none":
            raise PolicyDenied("prior signed policy applicability must be resolved")
        reason = "MCP_CONFIGURATION_INVALID"
        command, env = load_stdio_server(args.codex_config, args.mcp_server)
        reason = "MCP_CONNECTION_OR_CONTEXT_UNAVAILABLE"
        with connected_interactive_executor(command=command, env=env,
                project_id=args.project_id, mr_iid=args.mr_iid,
                state_root=args.state_dir,
                prior_policy_scope=args.prior_policy_scope) as executor:
            serve(executor, args.project_id, args.mr_iid)
    except McpCapabilityMismatch as exc:
        respond({"error": {"code": "SESSION_UNAVAILABLE", "reason": "MCP_CAPABILITY_MISMATCH",
                           "message": str(exc), **exc.diagnostics}})
        raise SystemExit(1)
    except (PolicyDenied, ValueError, TypeError, KeyError, OSError, RuntimeError):
        respond({"error": {"code": "SESSION_UNAVAILABLE", "reason": reason,
                           "message": "Verify existing stdio MCP configuration, controlled tools and trusted workflow scope."}})
        raise SystemExit(1)


if __name__ == "__main__":
    main()
