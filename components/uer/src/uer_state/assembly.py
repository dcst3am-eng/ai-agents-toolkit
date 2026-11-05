"""Bind user-local storage to the GitLab instance observed through existing MCP."""

from pathlib import Path
from urllib.parse import quote, urlsplit

from .gitlab import GitLabStateBackend
from .local import SQLiteStateBackend
from .repository import ReviewStateRepository
from .storage import StorageReadError


def build_local_state(gateway, project_id: int, mr_iid: int, actor_id: int,
                      *, root: Path | None = None) -> tuple[ReviewStateRepository, SQLiteStateBackend]:
    details = gateway._decode(gateway.read_call("get_mr_details", {
        "projectId": str(project_id), "mrIid": mr_iid,
    }))
    url = details.get("web_url")
    references = details.get("references")
    reference = references.get("full") if isinstance(references, dict) else None
    if (details.get("project_id") != project_id or details.get("iid") != mr_iid or
            not isinstance(url, str) or not isinstance(reference, str) or
            not reference.endswith(f"!{mr_iid}")):
        raise StorageReadError("GitLab MR identity and URL are required for local storage")
    parsed = urlsplit(url)
    if (parsed.scheme not in {"https", "http"} or not parsed.hostname or
            parsed.username is not None or parsed.password is not None or
            parsed.query or parsed.fragment or
            not parsed.path.endswith(f"/-/merge_requests/{mr_iid}")):
        raise StorageReadError("invalid GitLab MR URL for local storage")
    project_path = reference.rsplit("!", 1)[0]
    if not project_path or any(part in {"", ".", ".."} for part in project_path.split("/")):
        raise StorageReadError("invalid GitLab full project reference")
    suffix = f"/{quote(project_path, safe='/-._~')}/-/merge_requests/{mr_iid}"
    if not parsed.path.endswith(suffix):
        raise StorageReadError("GitLab project reference and MR URL disagree")
    origin = f"{parsed.scheme}://{parsed.netloc}{parsed.path[:-len(suffix)]}"
    legacy = GitLabStateBackend(gateway, {actor_id})
    backend = SQLiteStateBackend(origin=origin, root=root, legacy_backend=legacy)
    return ReviewStateRepository(backend), backend
