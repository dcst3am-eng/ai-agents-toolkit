"""Check relocated operator scripts independently of the caller's import path."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


COMPONENT = Path(__file__).resolve().parents[1]


class EntryPointTests(unittest.TestCase):
    def test_operator_help_from_checkout_with_spaces_and_unrelated_cwd(self):
        with tempfile.TemporaryDirectory(prefix="uer entry points ") as directory:
            checkout = Path(directory) / "checkout with spaces"
            shutil.copytree(COMPONENT / "scripts", checkout / "scripts")
            shutil.copytree(COMPONENT / "src", checkout / "src")
            shutil.copytree(COMPONENT / "contracts", checkout / "contracts")
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            for name in ("uer_hybrid_operator.py", "uer_operator_publication.py", "uer_sign_hybrid_policy.py", "uer_review_session.py"):
                with self.subTest(name=name):
                    result = subprocess.run(
                        [sys.executable, str(checkout / "scripts" / name), "--help"],
                        cwd=directory, env=env, text=True, capture_output=True, check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("usage:", result.stdout)
