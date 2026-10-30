import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SKILL = ROOT / ".agents/skills/uer-review/SKILL.md"
AGENT = ROOT / ".codex/agents/universal-reviewer.toml"


class SkillTests(unittest.TestCase):
    def test_skill_and_agent_parse(self) -> None:
        content = SKILL.read_text(encoding="utf-8")
        parts = content.split("---\n", 2)
        self.assertEqual(parts[0], "")
        fields = dict(line.split(": ", 1) for line in parts[1].splitlines())
        self.assertEqual(fields["name"], "uer-review")
        self.assertTrue(fields["description"].strip())
        self.assertTrue(parts[2].strip())

        agent = tomllib.loads(AGENT.read_text(encoding="utf-8"))
        self.assertEqual(agent["name"], "universal_reviewer")
        self.assertTrue(agent["description"].strip())
        self.assertIn("$uer-review", agent["developer_instructions"])
        self.assertNotIn("sandbox_mode", agent)
        self.assertNotIn("approval_policy", agent)
