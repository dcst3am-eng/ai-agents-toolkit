"""Verify bounded GitLab MCP sections before trusting page completeness."""

import json
from collections.abc import Mapping, Sequence

from .planner import ContextRead, _VALIDATOR


SECTIONS = ("summary", "versions", "commits", "diff", "discussions")


def _units(value: str) -> int:
    return len(value.encode("utf-16-le", errors="surrogatepass")) // 2


def _summary(context: dict) -> dict:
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


def verify_paged_context(context: dict, groups: Mapping[str, Sequence[dict]]) -> ContextRead:
    """Match complete MCP page sections to a full context, including UTF-16 offsets."""
    complete = {section: False for section in SECTIONS}
    bad = ContextRead("inconsistent", False, complete)
    if not isinstance(context, dict) or any(_VALIDATOR.iter_errors(context)):
        return bad
    source_complete = True
    snapshot = {"source_sha": context["current"]["mr_head_sha"],
                "target_sha": context["current"]["target_head_sha"]}
    for section in SECTIONS:
        pages = groups.get(section, ())
        if not pages:
            continue
        offset = 0
        total = None
        fragments = []
        cursors = set()
        for index, page in enumerate(pages):
            if (not isinstance(page, dict) or page.get("schema_version") != 1 or
                    page.get("section") != section or page.get("diff_version_id") != context["diff_version"]["id"] or
                    page.get("snapshot") != snapshot or page.get("snapshot_status") != "consistent" or
                    page.get("selector") != {"discussion_id": None, "file_path": None} or
                    page.get("fragment_encoding") != "json-text" or
                    not isinstance(page.get("fragment"), str) or
                    type(page.get("fragment_offset")) is not int or page["fragment_offset"] != offset or
                    type(page.get("fragment_total_chars")) is not int or page["fragment_total_chars"] < 0 or
                    type(page.get("source_complete")) is not bool):
                return bad
            if total is None:
                total = page["fragment_total_chars"]
            elif total != page["fragment_total_chars"]:
                return bad
            source_complete = source_complete and page["source_complete"]
            fragment = page["fragment"]
            fragments.append(fragment)
            offset += _units(fragment)
            cursor = page.get("next_cursor")
            if index < len(pages) - 1:
                if page.get("section_complete") is not False or not isinstance(cursor, str) or not cursor or cursor in cursors:
                    return bad
                cursors.add(cursor)
            elif page.get("section_complete") is True:
                if cursor is not None or offset != total:
                    return bad
                try:
                    payload = json.loads("".join(fragments))
                except (ValueError, UnicodeError):
                    return bad
                expected = _summary(context) if section == "summary" else context[section]
                if payload != expected:
                    return bad
                complete[section] = True
            elif cursor is not None and (not isinstance(cursor, str) or not cursor):
                return bad
    return ContextRead("consistent", source_complete, complete)
