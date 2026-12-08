"""Verify bounded GitLab MCP sections before trusting page completeness."""

from collections.abc import Mapping, Sequence

from uer_state.context_pages import CONTEXT_VALIDATOR, SECTIONS, context_summary, read_section
from uer_state.storage import StorageReadError

from .planner import ContextRead


def verify_paged_context(context: dict, groups: Mapping[str, Sequence[dict]]) -> ContextRead:
    """Match complete MCP page sections to a full context, including UTF-16 offsets."""
    complete = {section: False for section in SECTIONS}
    bad = ContextRead("inconsistent", False, complete)
    if not CONTEXT_VALIDATOR.is_valid(context):
        return bad
    source_complete = True
    snapshot = {"source_sha": context["current"]["mr_head_sha"],
                "target_sha": context["current"]["target_head_sha"]}
    try:
        for section in SECTIONS:
            payload, section_source_complete = read_section(groups.get(section, ()), section,
                                                            context["diff_version"]["id"], snapshot)
            source_complete = source_complete and section_source_complete
            if payload is None:
                continue
            expected = context_summary(context) if section == "summary" else context[section]
            if payload != expected:
                return bad
            complete[section] = True
    except StorageReadError:
        return bad
    return ContextRead("consistent", source_complete, complete)
