"""Assemble GitLab MR review context from bounded MCP responses."""

import json
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from .storage import StorageReadError


SECTIONS = ("summary", "versions", "commits", "diff", "discussions")
MAX_SECTION_PAGES = 100
CONTEXT_VALIDATOR = Draft202012Validator(
    json.loads((Path(__file__).resolve().parents[2] / "contracts/gitlab-review-context-v1.schema.json").read_text()),
    format_checker=FormatChecker(),
)


def read_section(pages: Iterable[dict], section: str, version_id: int, snapshot: dict) -> tuple[dict | list | None, bool]:
    """Verify one cursor chain and decode its payload once the section is complete."""
    offset = 0
    total = None
    fragments = []
    cursors = set()
    source_complete = True
    section_complete = False
    for page in pages:
        if (section_complete or not isinstance(page, dict) or page.get("schema_version") != 1 or
                page.get("section") != section or page.get("diff_version_id") != version_id or
                page.get("snapshot") != snapshot or page.get("snapshot_status") != "consistent" or
                page.get("selector") != {"discussion_id": None, "file_path": None} or
                page.get("fragment_encoding") != "json-text" or
                not isinstance(page.get("fragment"), str) or not page["fragment"] or
                type(page.get("fragment_offset")) is not int or page["fragment_offset"] != offset or
                type(page.get("fragment_total_chars")) is not int or
                type(page.get("section_complete")) is not bool or
                type(page.get("source_complete")) is not bool):
            raise StorageReadError(f"inconsistent MR context page for {section}")
        if total is None:
            total = page["fragment_total_chars"]
        fragment = page["fragment"].encode("utf-16-le", errors="surrogatepass")
        offset += len(fragment) // 2
        fragments.append(fragment)
        if total != page["fragment_total_chars"] or offset > total:
            raise StorageReadError(f"inconsistent MR context fragment length for {section}")
        source_complete = source_complete and page["source_complete"]
        section_complete = page["section_complete"]
        cursor = page.get("next_cursor")
        if section_complete:
            if cursor is not None or offset != total:
                raise StorageReadError(f"inconsistent final MR context page for {section}")
        else:
            if not isinstance(cursor, str) or not cursor or cursor in cursors or offset == total:
                raise StorageReadError(f"invalid MR context continuation for {section}")
            cursors.add(cursor)
    if not section_complete:
        return None, source_complete
    try:
        # A JavaScript cursor can split a UTF-16 surrogate pair across pages.
        payload = json.loads(b"".join(fragments).decode("utf-16-le"))
    except ValueError as exc:
        raise StorageReadError(f"invalid MR context section for {section}") from exc
    if not isinstance(payload, dict if section in {"summary", "diff"} else list):
        raise StorageReadError(f"invalid MR context payload for {section}")
    return payload, source_complete


def _section_pages(read_page: Callable[[dict], dict], arguments: dict,
                   first_page: dict | None = None) -> Iterator[dict]:
    for _ in range(MAX_SECTION_PAGES):
        page = first_page if first_page is not None else read_page(arguments)
        yield page
        if page["section_complete"]:
            return
        first_page = None
        arguments = {**arguments, "cursor": page["next_cursor"]}
    raise StorageReadError("MR context page limit reached")


def read_paged_context(read_page: Callable[[dict], dict], project_id: int, mr_iid: int) -> dict:
    """Collect all sections for one selected diff version and check their agreement."""
    started_at = datetime.now(timezone.utc).isoformat()
    identity = {"projectId": str(project_id), "mrIid": mr_iid}
    first = read_page({**identity, "section": "summary"})
    version_id, snapshot = first.get("diff_version_id"), first.get("snapshot")
    if type(version_id) is not int or version_id < 1 or not isinstance(snapshot, dict):
        raise StorageReadError("paged MR context has no valid snapshot")
    request = {**identity, "diffVersionId": version_id}
    sections = {}
    for section in SECTIONS:
        pages = _section_pages(read_page, {**request, "section": section}, first if section == "summary" else None)
        payload, source_complete = read_section(pages, section, version_id, snapshot)
        if not source_complete or payload is None:
            raise StorageReadError(f"incomplete MR context section for {section}")
        sections[section] = payload

    summary = sections.pop("summary")
    diff = sections["diff"]
    finished_at = datetime.now(timezone.utc).isoformat()
    context = {"schema_version": 1, **sections,
               **{key: summary.get(key) for key in ("project_id", "mr_iid", "source_branch", "target_branch", "diff_version")},
               "current": {"mr_head_sha": snapshot.get("source_sha"), "target_head_sha": snapshot.get("target_sha"),
                           "observed_at": finished_at},
               "retrieval": {"source": "gitlab-reviewer-mcp", "started_at": started_at, "finished_at": finished_at}}
    if not CONTEXT_VALIDATOR.is_valid(context):
        raise StorageReadError("invalid paged MR context")
    version = context["diff_version"]
    if ((context["project_id"], context["mr_iid"]) != (project_id, mr_iid) or version["id"] != version_id or
            version != context["versions"][0] or version["head_sha"] != snapshot["source_sha"] or
            summary.get("current") != snapshot or
            not diff["complete"] or diff["expected_files"] != diff["returned_files"] or
            diff["returned_files"] != len(diff["files"]) or summary != context_summary(context)):
        raise StorageReadError("paged MR context disagrees with its summary or selected snapshot")
    return context


def context_summary(context: dict) -> dict:
    diff = context["diff"]
    return {
        "project_id": context["project_id"], "mr_iid": context["mr_iid"],
        "source_branch": context["source_branch"], "target_branch": context["target_branch"],
        "diff_version": context["diff_version"],
        "current": {"source_sha": context["current"]["mr_head_sha"],
                    "target_sha": context["current"]["target_head_sha"]},
        "counts": {"versions": len(context["versions"]), "commits": len(context["commits"]),
                   "discussions": len(context["discussions"]), "diff_files": len(diff["files"])},
        "diff": {key: diff[key] for key in ("complete", "reasons", "expected_files", "returned_files")},
    }
