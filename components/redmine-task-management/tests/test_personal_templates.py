"""Exercise personal configuration through the same offline CLIs users run."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT.parents[1] / '.agents/skills/redmine-task-management'
ROUTE = """schema_version: 1
id: personal-review
operation: transition
phrases: [send to review]
scope:
  project_ids: [101]
  source_status: In progress
steps:
  - action: update_issue
    issue: current
    set:
      status: Code review
    verify: [status]
stop_after: handoff
"""


class PersonalTemplateTests(unittest.TestCase):
    def run_cli(self, script, home, *args, settings=None):
        env = os.environ.copy()
        for name in ('REDMINE_TASK_TEMPLATES_DIR', 'XDG_CONFIG_HOME'):
            env.pop(name, None)
        env['HOME'] = str(home)
        env.update(settings or {})
        return subprocess.run(
            [sys.executable, str(ROOT / 'scripts' / script), *map(str, args)],
            env=env, cwd='/tmp', text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, check=False,
        )

    def write_route(self, directory, route=ROUTE):
        directory.mkdir(parents=True)
        (directory / 'review.yaml').write_text(route, encoding='utf-8')

    def preview(self, home, *args, settings=None):
        return self.run_cli('route_preview.py', home,
            '--project-id', '101', '--source-status', 'In progress',
            '--phrase', 'send to review', *args, settings=settings)

    def test_default_home_routes_are_isolated_between_users(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first, second = root / 'first', root / 'second'
            self.write_route(first / '.config/ai-agents-toolkit/redmine-task-management/templates')
            result = self.preview(first)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn('MATCH: personal-review', result.stdout)
            result = self.preview(second)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn('no YAML templates', result.stdout)

    def test_xdg_configuration_is_shared_by_validator_and_preview(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            configuration = home / 'personal config'
            self.write_route(configuration / 'ai-agents-toolkit/redmine-task-management/templates')
            settings = {'XDG_CONFIG_HOME': str(configuration)}
            for result in (self.preview(home, settings=settings),
                           self.run_cli('validate_templates.py', home, settings=settings)):
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_environment_directory_overrides_default_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            templates = home / 'personal routes'
            self.write_route(templates)
            settings = {'REDMINE_TASK_TEMPLATES_DIR': str(templates),
                        'XDG_CONFIG_HOME': str(home / 'missing')}
            for result in (self.preview(home, settings=settings),
                           self.run_cli('validate_templates.py', home, settings=settings)):
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_explicit_directory_overrides_environment_and_expands_home(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            self.write_route(home / 'personal routes')
            settings = {'REDMINE_TASK_TEMPLATES_DIR': str(home / 'missing')}
            for result in (self.preview(home, '--templates-dir', '~/personal routes', settings=settings),
                           self.run_cli('validate_templates.py', home, '--templates-dir',
                                        '~/personal routes', settings=settings)):
                self.assertEqual(result.returncode, 0, result.stdout)

    def test_package_check_can_allow_empty_but_rejects_malformed_routes(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            missing = self.run_cli('validate_templates.py', home)
            self.assertNotEqual(missing.returncode, 0, missing.stdout)
            self.assertIn('no YAML templates', missing.stdout)
            empty = self.run_cli('validate_templates.py', home, '--allow-empty')
            self.assertEqual(empty.returncode, 0, empty.stdout)
            templates = home / 'personal routes'
            self.write_route(templates, 'steps: [invalid]\n')
            malformed = self.run_cli('validate_templates.py', home, '--templates-dir',
                                     templates, '--allow-empty')
            self.assertNotEqual(malformed.returncode, 0, malformed.stdout)

    def test_root_option_does_not_load_source_tree_templates(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            checkout = home / 'shared checkout'
            package = checkout / 'components/redmine-task-management'
            package.mkdir(parents=True)
            skill = checkout / '.agents/skills/redmine-task-management'
            skill.mkdir(parents=True)
            shutil.copy2(SKILL / 'SKILL.md', skill / 'SKILL.md')
            shutil.copytree(ROOT / 'schemas', package / 'schemas')
            shutil.copytree(SKILL / 'references', skill / 'references')
            self.write_route(package / 'templates')
            result = self.preview(home, '--root', package)
            self.assertEqual(result.returncode, 2, result.stdout)
            self.assertIn('no YAML templates', result.stdout)
            result = self.preview(home, '--root', package, '--templates-dir', package / 'templates')
            self.assertEqual(result.returncode, 0, result.stdout)


if __name__ == '__main__':
    unittest.main()
