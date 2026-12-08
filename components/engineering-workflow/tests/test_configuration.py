"""Configuration checks, not proof of model routing or permission isolation."""

import json
from pathlib import Path
import tomllib
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[3]
ROLES = {
    "task-analyst": "task_analyst",
    "solution-architect": "solution_architect",
    "development-agent": "development_agent",
    "test-engineer": "test_engineer",
}


class ConfigurationTests(unittest.TestCase):
    def test_native_profiles_parse_with_supported_minimal_fields(self):
        for filename, name in ROLES.items():
            with self.subTest(role=name):
                profile = tomllib.loads((ROOT / f".codex/agents/{filename}.toml").read_text())
                self.assertEqual(set(profile), {"name", "description", "developer_instructions"})
                self.assertEqual(profile["name"], name)
                for value in profile.values():
                    self.assertIsInstance(value, str)
                    self.assertTrue(value.strip())

    def test_role_names_do_not_shadow_existing_reviewer(self):
        names = [tomllib.loads(path.read_text())["name"]
                 for path in (ROOT / ".codex/agents").glob("*.toml")]
        self.assertEqual(len(names), len(set(names)))
        self.assertIn("universal_reviewer", names)
        self.assertTrue(set(ROLES.values()).issubset(names))

    def test_workflow_skill_metadata_and_instruction_only_layout(self):
        directory = ROOT / ".agents/skills/engineering-workflow"
        skill = (directory / "SKILL.md").read_text()
        boundary, metadata, body = skill.split("---", 2)
        self.assertEqual(boundary, "")
        fields = yaml.safe_load(metadata)
        self.assertEqual(set(fields), {"name", "description"})
        self.assertEqual(fields["name"], "engineering-workflow")
        self.assertTrue(fields["description"].strip())
        self.assertTrue(body.strip())
        self.assertEqual({path.name for path in directory.iterdir()}, {"SKILL.md"})

    def test_evaluation_cases_have_distinct_inputs_and_assessment_rubrics(self):
        cases = json.loads((ROOT / "components/engineering-workflow/evals/scenarios.json").read_text())
        self.assertEqual(len(cases), 12)
        self.assertEqual(len({case["id"] for case in cases}), 12)
        for case in cases:
            self.assertTrue(case["request"].strip())
            self.assertTrue(case["context"].strip())
            self.assertTrue(case["rubric"])
            self.assertTrue(all(isinstance(item, str) and item.strip() for item in case["rubric"]))
