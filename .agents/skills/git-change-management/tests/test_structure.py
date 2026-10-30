"""Validate this skill's metadata and bundled resources without dependencies."""

from pathlib import Path
import re
import unittest


SKILL = Path(__file__).resolve().parents[1]


class StructureTests(unittest.TestCase):
    def test_skill_metadata_and_local_resources(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        metadata = dict(line.split(": ", 1) for line in text.split("---\n", 2)[1].splitlines())
        self.assertEqual(metadata["name"], SKILL.name)
        self.assertTrue(metadata["description"].strip())
        for reference in re.findall(r"\]\(([^)]+)\)", text):
            self.assertTrue((SKILL / reference).is_file(), reference)
        expected = {
            "SKILL.md", "references/staging-policy.md", "references/commit-policy.md",
            "scripts/preflight.py", "tests/test_preflight.py", "tests/test_structure.py",
        }
        self.assertEqual(
            {str(path.relative_to(SKILL)) for path in SKILL.rglob("*") if path.is_file()},
            expected,
        )
