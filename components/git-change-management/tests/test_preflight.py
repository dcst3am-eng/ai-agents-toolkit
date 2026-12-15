"""stdlib-only tests for structural message validation."""

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

script = Path(__file__).resolve().parents[1] / "scripts" / "preflight.py"
spec = importlib.util.spec_from_file_location("git_preflight", script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class MessageTests(unittest.TestCase):
    valid = (
        "Реализовано формирование отчёта «Анализ»\n\n"
        "Добавлены тесты и обновлены зависимости.\n\n"
        "refs #12312312 BUGID: 12312312\n"
    )

    def test_valid(self):
        self.assertEqual(module.parse_message(self.valid, "12312312"), [])

    def test_wrong_redmine_number(self):
        self.assertIn("Footer IDs", " ".join(module.parse_message(self.valid, "8")))

    def test_missing_footer(self):
        self.assertIn("Final line", " ".join(module.parse_message("Фича\n", "12")))

    def test_duplicate_footer(self):
        value = self.valid.replace("Добавлены тесты", "refs #12312312 BUGID: 12312312\nДобавлены тесты")
        self.assertIn("Duplicate", " ".join(module.parse_message(value, "12312312")))

    def test_empty_subject(self):
        self.assertIn("empty", " ".join(module.parse_message("\nrefs #1 BUGID: 1", "1")))

    def test_missing_blank_before_footer(self):
        self.assertIn("separated", " ".join(module.parse_message(
            "Исправлено поведение\n\nОписание\nrefs #12312312 BUGID: 12312312", "12312312"
        )))

    def test_branch_pattern(self):
        self.assertTrue(module.BRANCH_PATTERN.fullmatch("iss_12312312"))
        for name in ("main", "iss_0", "iss_123abc", "feature/iss_123", "iss_123-extra"):
            self.assertIsNone(module.BRANCH_PATTERN.fullmatch(name))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="git preflight ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.env = {
            key: value for key, value in os.environ.items()
            if not key.startswith("GIT_")
        }
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.git("init", "--initial-branch=iss_123456")
        self.git("config", "user.name", "Preflight Test")
        self.git("config", "user.email", "preflight@example.invalid")
        self.git("config", "core.hooksPath", str(self.root / "no-hooks"))
        (self.repo / "baseline.txt").write_text("baseline\n", encoding="utf-8")
        self.git("add", "--", "baseline.txt")
        self.git("commit", "-m", "Temporary test baseline")
        self.message = self.root / "message.txt"
        self.message.write_text("Исправлено поведение\n\nrefs #123456 BUGID: 123456\n", encoding="utf-8")
        (self.repo / "task.txt").write_text("task\n", encoding="utf-8")
        self.git("add", "--", "task.txt")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env,
            text=True, capture_output=True, check=True,
        ).stdout

    def preflight(self, expected=1, contains="", cwd=None, args=()):
        result = subprocess.run(
            [sys.executable, "-I", str(script), "--message", str(self.message), *args],
            cwd=cwd or self.repo, env=self.env, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertIn(contains, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        return result

    def test_valid_branch_and_footer_preserve_index_and_head(self):
        before = (self.repo / ".git" / "index").read_bytes()
        head = self.git("rev-parse", "HEAD")
        self.preflight(expected=0, contains="branch=iss_123456 task=123456 staged_paths=1")
        self.assertEqual(before, (self.repo / ".git" / "index").read_bytes())
        self.assertEqual(head, self.git("rev-parse", "HEAD"))

    def test_mismatched_task_number(self):
        self.message.write_text("Изменение\n\nrefs #654321 BUGID: 654321\n", encoding="utf-8")
        self.preflight(contains="Footer IDs")

    def test_mismatched_bugid(self):
        self.message.write_text("Изменение\n\nrefs #123456 BUGID: 654321\n", encoding="utf-8")
        self.preflight(contains="Footer IDs")

    def test_non_task_branch(self):
        self.git("switch", "-c", "feature/test")
        self.preflight(contains="Not on required issue branch")

    def test_explicit_main_with_no_task_footer(self):
        self.git("switch", "-c", "main")
        self.git("tag", "main")
        self.message.write_text("Изменение\n", encoding="utf-8")
        self.preflight(contains="Not on required issue branch")
        self.preflight(expected=0, contains="branch=main task=none", args=("--branch", "main"))

    def test_explicit_branch_must_match_checkout(self):
        self.preflight(contains="Expected branch main, currently on iss_123456", args=("--branch", "main"))

    def test_explicit_branch_still_checks_message(self):
        self.git("switch", "-c", "feature/test")
        self.message.write_text("\n", encoding="utf-8")
        self.preflight(contains="Commit subject is empty", args=("--branch", "feature/test"))

    def test_detached_head(self):
        self.git("checkout", "--detach")
        self.preflight(contains="detached HEAD")
        self.preflight(contains="detached HEAD", args=("--branch", "iss_123456"))

    def test_empty_index(self):
        self.git("rm", "--cached", "--", "task.txt")
        self.preflight(contains="No staged changes")

    def test_staged_whitespace_error(self):
        (self.repo / "task.txt").write_text("task  \n", encoding="utf-8")
        self.git("add", "--", "task.txt")
        self.preflight(contains="Staged diff check failed")

    def test_missing_footer(self):
        self.message.write_text("Изменение\n", encoding="utf-8")
        self.preflight(contains="Final line must be")

    def test_missing_message(self):
        self.message.unlink()
        self.preflight(contains="does not exist")

    def test_invalid_utf8_message(self):
        self.message.write_bytes(b"\xff\xfe")
        self.preflight(contains="Cannot read commit message")

    def test_outside_repository(self):
        self.preflight(cwd=self.root, contains="not inside a Git repository")


if __name__ == "__main__":
    unittest.main()
