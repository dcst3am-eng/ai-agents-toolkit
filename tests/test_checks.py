"""Exercise check selection and failure propagation in a synthetic toolkit."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


RUNNER = Path(__file__).resolve().parents[1] / "scripts/check.py"


class CheckRunnerTests(unittest.TestCase):
    def test_groups_are_isolated_and_aggregate_propagates_failure(self):
        # Breaking selection or sharing unittest's module cache would lose a marker.
        self.assertTrue(RUNNER.is_file(), "Toolkit needs a selectable check entry point")
        with tempfile.TemporaryDirectory(prefix="toolkit checks ") as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            shutil.copy2(RUNNER, root / "scripts/check.py")
            groups = {"toolkit": "tests", "uer": "components/uer/tests",
                      "git-change-management": "components/git-change-management/tests",
                      "redmine-task-management": "components/redmine-task-management/tests",
                      "engineering-workflow": "components/engineering-workflow/tests"}
            for name, relative in groups.items():
                tests = root / relative
                tests.mkdir(parents=True)
                (tests / "test_same_name.py").write_text(
                    "import unittest\nclass Example(unittest.TestCase):\n"
                    f" def test_example(self):\n  print('executed:{name}', flush=True)\n")
            result = self.run_checks(root, "all")
            self.assertEqual(result.returncode, 0, result.stdout)
            for name in groups:
                self.assertEqual(result.stdout.count(f"executed:{name}"), 1, result.stdout)
            (root / "tests/test_same_name.py").write_text(
                "import unittest\nclass Broken(unittest.TestCase):\n"
                " def test_failure(self):\n  self.fail('expected fixture failure')\n")
            result = self.run_checks(root, "all")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("executed:git-change-management", result.stdout)
            self.assertIn("executed:redmine-task-management", result.stdout)
            self.assertIn("executed:engineering-workflow", result.stdout)
            shutil.rmtree(root / "components/uer")
            result = self.run_checks(root, "git-change-management")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertNotIn("executed:uer", result.stdout)
            result = self.run_checks(root, "redmine-task-management")
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("executed:redmine-task-management", result.stdout)
            self.assertNotIn("executed:uer", result.stdout)
            result = self.run_checks(root, "uer")
            self.assertNotEqual(result.returncode, 0)
            result = self.run_checks(root, "unknown")
            self.assertEqual(result.returncode, 2)

    def run_checks(self, root, component):
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        return subprocess.run([sys.executable, str(root / "scripts/check.py"), component],
                              cwd="/tmp", env=env, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, check=False)
