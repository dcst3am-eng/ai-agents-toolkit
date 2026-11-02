"""Keep installed instructions separate from component-owned executable assets."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ComponentLayoutTests(unittest.TestCase):
    def test_discoverable_skills_contain_only_instructions_and_references(self):
        for skill in (ROOT / '.agents/skills').iterdir():
            if not skill.is_dir():
                continue
            with self.subTest(skill=skill.name):
                unexpected = {path.name for path in skill.iterdir()
                              if path.name not in {'SKILL.md', 'references', '.DS_Store'}}
                self.assertEqual(unexpected, set())

    def test_component_commands_are_locatable_through_installed_skill_links(self):
        commands = {
            'git-change-management': ('preflight.py', '--message'),
            'redmine-task-management': ('validate_templates.py', '--templates-dir'),
        }
        with tempfile.TemporaryDirectory(prefix='toolkit installed home ') as directory:
            home = Path(directory)
            for name, (script, option) in commands.items():
                with self.subTest(component=name):
                    installed = subprocess.run(
                        ['bash', str(ROOT / 'scripts/install-local.sh'), '--target-home',
                         str(home), '--component', name], capture_output=True, text=True,
                    )
                    self.assertEqual(installed.returncode, 0, installed.stderr)
                    link = home / '.agents/skills' / name
                    toolkit = link.resolve().parents[2]
                    result = subprocess.run(
                        [sys.executable, str(toolkit / 'components' / name / 'scripts' / script), '--help'],
                        cwd=home, capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(option, result.stdout)
