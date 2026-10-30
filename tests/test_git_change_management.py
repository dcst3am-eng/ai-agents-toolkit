"""Include the skill's own tests in the repository's default Docker check."""

import importlib.util
from pathlib import Path
import re
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / ".agents" / "skills" / "git-change-management"
spec = importlib.util.spec_from_file_location(
    "git_change_tests", SKILL / "tests" / "test_preflight.py"
)
skill_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skill_tests)


class StructureTests(unittest.TestCase):
    def test_skill_metadata_and_local_resources(self):
        text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
        metadata = yaml.safe_load(text.split("---\n", 2)[1])
        self.assertEqual(metadata["name"], SKILL.name)
        self.assertTrue(metadata["description"].strip())
        for reference in re.findall(r"\]\(([^)]+)\)", text):
            self.assertTrue((SKILL / reference).is_file(), reference)
        expected = {
            "SKILL.md", "references/staging-policy.md", "references/commit-policy.md",
            "scripts/preflight.py", "tests/test_preflight.py",
        }
        self.assertEqual(
            {str(path.relative_to(SKILL)) for path in SKILL.rglob("*") if path.is_file()},
            expected,
        )


def load_tests(loader, standard_tests, pattern):
    standard_tests.addTests(loader.loadTestsFromModule(skill_tests))
    return standard_tests
