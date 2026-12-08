"""GitLab MCP page-fragment completeness before planning."""

import copy
import json
import unittest

from test_gitlab_review_context import context
from uer_incremental import verify_paged_context
from uer_state import GitLabMcpGateway
from uer_state.storage import StorageReadError


def units(text):
    return len(text.encode("utf-16-le")) // 2


def pages(source):
    version = source["diff_version"]
    summary = {
        "project_id": source["project_id"], "mr_iid": source["mr_iid"],
        "source_branch": source["source_branch"], "target_branch": source["target_branch"],
        "diff_version": version,
        "current": {"source_sha": source["current"]["mr_head_sha"],
                    "target_sha": source["current"]["target_head_sha"]},
        "counts": {"versions": len(source["versions"]), "commits": len(source["commits"]),
                   "discussions": len(source["discussions"]), "diff_files": len(source["diff"]["files"])},
        "diff": {key: source["diff"][key] for key in ("complete", "reasons", "expected_files", "returned_files")},
    }
    result = {}
    for section in ("summary", "versions", "commits", "diff", "discussions"):
        fragment = json.dumps(summary if section == "summary" else source[section], ensure_ascii=False, separators=(",", ":"))
        result[section] = [{"schema_version": 1, "section": section,
                            "selector": {"discussion_id": None, "file_path": None},
                            "diff_version_id": version["id"],
                            "snapshot": {"source_sha": source["current"]["mr_head_sha"],
                                         "target_sha": source["current"]["target_head_sha"]},
                            "snapshot_status": "consistent", "source_complete": True,
                            "source_reasons": [], "section_complete": True,
                            "fragment_encoding": "json-text", "fragment_offset": 0,
                            "fragment_total_chars": units(fragment), "fragment": fragment,
                            "next_cursor": None}]
    return result


class IncrementalPagingTests(unittest.TestCase):
    def test_invalid_full_context_is_diagnostic_metadata(self):
        self.assertEqual(verify_paged_context({}, {}).snapshot_status, "inconsistent")

    def test_complete_sections_match_full_context(self):
        result = verify_paged_context(context(), pages(context()))
        self.assertEqual(result.snapshot_status, "consistent")
        self.assertTrue(result.source_complete)
        self.assertTrue(all(result.sections_complete.values()))

    def test_utf16_fragment_offsets_are_checked(self):
        source = context()
        source["discussions"][0]["notes"][0]["body"] = "Check 😀 reply"
        groups = pages(source)
        first = groups["discussions"][0]
        content = first["fragment"]
        pivot = content.index("reply")
        second = copy.deepcopy(first)
        first["fragment"] = content[:pivot]
        first["section_complete"] = False
        first["next_cursor"] = "opaque"
        second["fragment"] = content[pivot:]
        second["fragment_offset"] = units(first["fragment"])
        groups["discussions"] = [first, second]
        self.assertEqual(verify_paged_context(source, groups).snapshot_status, "consistent")
        second["fragment_offset"] -= 1
        self.assertEqual(verify_paged_context(source, groups).snapshot_status, "inconsistent")

    def test_missing_section_is_not_complete(self):
        source = context()
        groups = pages(source)
        del groups["discussions"]
        self.assertFalse(verify_paged_context(source, groups).sections_complete["discussions"])

    def test_fragment_boundary_can_split_a_utf16_surrogate_pair(self):
        source = context()
        source["discussions"][0]["notes"][0]["body"] = "Check 😀 reply"
        groups = pages(source)
        first = groups["discussions"][0]
        encoded = first["fragment"].encode("utf-16-le")
        split = encoded.index("😀".encode("utf-16-le")) + 2
        second = copy.deepcopy(first)
        first.update(fragment=encoded[:split].decode("utf-16-le", errors="surrogatepass"),
                     section_complete=False, next_cursor="opaque")
        second.update(fragment=encoded[split:].decode("utf-16-le", errors="surrogatepass"),
                      fragment_offset=split // 2)
        groups["discussions"] = [first, second]
        self.assertTrue(verify_paged_context(source, groups).sections_complete["discussions"])

    def test_snapshot_drift_is_inconsistent(self):
        source = context()
        groups = pages(source)
        groups["commits"][0]["snapshot"]["target_sha"] = "f" * 40
        self.assertEqual(verify_paged_context(source, groups).snapshot_status, "inconsistent")

    def test_section_payload_disagreement_is_inconsistent(self):
        source = context()
        groups = pages(source)
        groups["versions"][0]["fragment"] = "[]"
        groups["versions"][0]["fragment_total_chars"] = 2
        self.assertEqual(verify_paged_context(source, groups).snapshot_status, "inconsistent")


class PagedGatewayTests(unittest.TestCase):
    @staticmethod
    def gateway(source):
        sections = pages(source)

        def read(tool, arguments):
            if tool == "get_mr_review_context":
                return {"isError": True, "content": [{"type": "text", "text":
                    "Error: MR review context exceeds the MCP response limit; no partial context returned"}]}
            if tool != "get_mr_review_context_page":
                raise AssertionError(tool)
            return {"content": [{"type": "text", "text": json.dumps(sections[arguments["section"]][0])}]}

        return GitLabMcpGateway(read)

    def test_selected_diff_must_agree_with_latest_version_metadata(self):
        source = context()
        source["versions"][0]["base_sha"] = "f" * 40
        with self.assertRaises(StorageReadError):
            self.gateway(source).get_review_context(source["project_id"], source["mr_iid"])

    def test_selected_diff_head_must_match_current_source_head(self):
        source = context()
        source["current"]["mr_head_sha"] = "f" * 40
        with self.assertRaises(StorageReadError):
            self.gateway(source).get_review_context(source["project_id"], source["mr_iid"])


if __name__ == "__main__":
    unittest.main()
