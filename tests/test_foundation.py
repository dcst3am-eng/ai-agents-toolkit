import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "install-local.sh"
SKILL = ROOT / ".agents" / "skills" / "uer-review" / "SKILL.md"
GIT_SKILL = ROOT / ".agents" / "skills" / "git-change-management" / "SKILL.md"
AGENT = ROOT / ".codex" / "agents" / "universal-reviewer.toml"


class FoundationTests(unittest.TestCase):
    def run_installer(
        self, home: Path, installer: Path = INSTALLER
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(installer), "--target-home", str(home)],
            text=True,
            capture_output=True,
            check=False,
        )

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

    def test_installer_is_idempotent_with_spaces_in_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uer target home ") as directory:
            home = Path(directory)
            for _ in range(2):
                result = self.run_installer(home)
                self.assertEqual(result.returncode, 0, result.stderr)

            skill_link = home / ".agents" / "skills" / "uer-review"
            agent_link = home / ".codex" / "agents" / "universal-reviewer.toml"
            self.assertTrue(skill_link.is_symlink())
            self.assertEqual(skill_link.resolve(), SKILL.parent)
            git_link = home / ".agents" / "skills" / "git-change-management"
            self.assertTrue(git_link.is_symlink())
            self.assertEqual(git_link.readlink(), GIT_SKILL.parent)
            self.assertEqual(git_link.resolve(), GIT_SKILL.parent)
            self.assertTrue(agent_link.is_symlink())
            self.assertEqual(agent_link.resolve(), AGENT)
            self.assertFalse((home / ".codex" / "config.toml").exists())

    def test_git_skill_conflicts_do_not_partially_install(self) -> None:
        for kind in ("file", "directory", "broken-link", "other-link"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                home = Path(directory)
                target = home / ".agents" / "skills" / "git-change-management"
                target.parent.mkdir(parents=True)
                if kind == "file":
                    target.write_text("user-owned", encoding="utf-8")
                elif kind == "directory":
                    target.mkdir()
                    (target / "SKILL.md").write_text("user-owned", encoding="utf-8")
                else:
                    target.symlink_to(SKILL.parent if kind == "other-link" else home / "missing")
                result = self.run_installer(home)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertTrue(target.exists() or target.is_symlink())
                if kind == "file":
                    self.assertEqual(target.read_text(), "user-owned")
                elif kind == "directory":
                    self.assertEqual((target / "SKILL.md").read_text(), "user-owned")
                else:
                    self.assertEqual(target.readlink(), SKILL.parent if kind == "other-link" else home / "missing")
                self.assertFalse((home / ".agents" / "skills" / "uer-review").exists())
                self.assertFalse((home / ".codex" / "agents").exists())

    def test_conflict_preflight_does_not_replace_or_partially_install(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uer conflict ") as directory:
            home = Path(directory)
            agent_target = home / ".codex" / "agents" / "universal-reviewer.toml"
            agent_target.parent.mkdir(parents=True)
            agent_target.write_text("user-owned", encoding="utf-8")

            result = self.run_installer(home)

            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(agent_target.read_text(encoding="utf-8"), "user-owned")
            self.assertFalse((home / ".agents" / "skills" / "uer-review").exists())

    def test_source_path_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uer source space ") as directory:
            root = Path(directory)
            source_repo = root / "source repo"
            target_home = root / "target home"
            (source_repo / "scripts").mkdir(parents=True)
            (source_repo / ".agents" / "skills" / "uer-review").mkdir(parents=True)
            (source_repo / ".agents" / "skills" / "git-change-management").mkdir(parents=True)
            (source_repo / ".codex" / "agents").mkdir(parents=True)
            target_home.mkdir()
            shutil.copy2(INSTALLER, source_repo / "scripts" / INSTALLER.name)
            shutil.copy2(SKILL, source_repo / ".agents" / "skills" / "uer-review" / "SKILL.md")
            shutil.copy2(GIT_SKILL, source_repo / ".agents" / "skills" / "git-change-management" / "SKILL.md")
            shutil.copy2(AGENT, source_repo / ".codex" / "agents" / AGENT.name)

            result = self.run_installer(target_home, source_repo / "scripts" / INSTALLER.name)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                (target_home / ".agents" / "skills" / "uer-review").resolve(),
                (source_repo / ".agents" / "skills" / "uer-review").resolve(),
            )

    def test_broken_link_is_a_conflict(self) -> None:
        with tempfile.TemporaryDirectory(prefix="uer broken link ") as directory:
            home = Path(directory)
            skill_target = home / ".agents" / "skills" / "uer-review"
            skill_target.parent.mkdir(parents=True)
            skill_target.symlink_to(home / "missing")

            result = self.run_installer(home)

            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(skill_target.is_symlink())
            self.assertFalse((home / ".codex" / "agents" / "universal-reviewer.toml").exists())


if __name__ == "__main__":
    unittest.main()
