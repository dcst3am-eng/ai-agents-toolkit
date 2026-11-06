import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts" / "install-local.sh"
SKILL = ROOT / ".agents" / "skills" / "uer-review" / "SKILL.md"
GIT_SKILL = ROOT / ".agents" / "skills" / "git-change-management" / "SKILL.md"
AGENT = ROOT / ".codex" / "agents" / "universal-reviewer.toml"
REDMINE_SKILL = ROOT / ".agents/skills/redmine-task-management/SKILL.md"


class FoundationTests(unittest.TestCase):
    def test_select_redmine_installs_only_its_skill_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            conflict = home / ".agents/skills/uer-review"
            conflict.parent.mkdir(parents=True)
            conflict.write_text("user-owned")
            for _ in range(2):
                result = self.run_installer(home, selection=("--component", "redmine-task-management"))
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((home / ".agents/skills/redmine-task-management").readlink(), REDMINE_SKILL.parent)
            self.assertEqual(conflict.read_text(), "user-owned")
            self.assertFalse((home / ".agents/skills/git-change-management").exists())
            self.assertFalse((home / ".codex").exists())
            self.assertFalse((home / ".config").exists())

    def test_redmine_selection_needs_no_other_component_sources(self) -> None:
        with tempfile.TemporaryDirectory(prefix="redmine source space ") as directory:
            root = Path(directory)
            source = root / "source repo"
            (source / "scripts").mkdir(parents=True)
            skill = source / ".agents/skills/redmine-task-management"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("instruction-only fixture")
            home = root / "target home"
            home.mkdir()
            shutil.copy2(INSTALLER, source / "scripts/install-local.sh")
            result = self.run_installer(home, source / "scripts/install-local.sh", ("--component", "redmine-task-management"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((home / ".agents/skills/redmine-task-management").resolve(), skill)
            self.assertFalse((home / ".codex").exists())

    def test_redmine_conflict_blocks_all_before_any_link_is_created(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            conflict = home / ".agents/skills/redmine-task-management"
            conflict.mkdir(parents=True)
            (conflict / "SKILL.md").write_text("user-owned")
            result = self.run_installer(home, selection=("--all",))
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertEqual((conflict / "SKILL.md").read_text(), "user-owned")
            self.assertFalse((home / ".agents/skills/uer-review").exists())
            self.assertFalse((home / ".agents/skills/git-change-management").exists())
            self.assertFalse((home / ".codex").exists())

    def run_installer(
        self, home: Path, installer: Path = INSTALLER, selection: tuple[str, ...] = ()
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(installer), "--target-home", str(home), *selection],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_select_git_skill_ignores_unrelated_uer_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            conflict = home / ".agents/skills/uer-review"
            conflict.parent.mkdir(parents=True)
            conflict.write_text("user-owned")
            result = self.run_installer(home, selection=("--component", "git-change-management"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(conflict.read_text(), "user-owned")
            self.assertEqual((home / ".agents/skills/git-change-management").resolve(), GIT_SKILL.parent)
            self.assertFalse((home / ".codex").exists())

    def test_select_uer_does_not_install_git_skill(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            result = self.run_installer(home, selection=("--component", "uer"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((home / ".agents/skills/uer-review").resolve(), SKILL.parent)
            agent = home / ".codex/agents/universal-reviewer.toml"
            self.assertFalse(agent.is_symlink())
            self.assertEqual(agent.read_bytes(), AGENT.read_bytes())
            self.assertFalse((home / ".agents/skills/git-change-management").exists())

    def test_selection_is_validated_before_installation(self) -> None:
        for selection in (("--component", "unknown"), ("--component",),
                          ("--all", "--component", "uer")):
            with self.subTest(selection=selection), tempfile.TemporaryDirectory() as directory:
                home = Path(directory)
                result = self.run_installer(home, selection=selection)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(list(home.iterdir()), [])

    def test_explicit_all_and_repeated_selection_are_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            for selection in (("--all",), ("--component", "uer", "--component", "git-change-management", "--component", "uer")):
                result = self.run_installer(home, selection=selection)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(result.stdout.splitlines()), 9 if selection == ("--all",) else 3)

    def test_git_selection_needs_no_uer_sources(self) -> None:
        with tempfile.TemporaryDirectory(prefix="toolkit source space ") as directory:
            root = Path(directory)
            source = root / "source repo"
            (source / "scripts").mkdir(parents=True)
            target = root / "target home"
            target.mkdir()
            shutil.copy2(INSTALLER, source / "scripts/install-local.sh")
            shutil.copytree(GIT_SKILL.parent, source / ".agents/skills/git-change-management")
            result = self.run_installer(target, source / "scripts/install-local.sh", ("--component", "git-change-management"))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((target / ".agents/skills/git-change-management").resolve(), source / ".agents/skills/git-change-management")
            self.assertFalse((target / ".codex").exists())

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
            self.assertFalse(agent_link.is_symlink())
            self.assertTrue(agent_link.is_file())
            self.assertEqual(agent_link.read_bytes(), AGENT.read_bytes())
            self.assertEqual((home / ".agents/skills/redmine-task-management").resolve(), REDMINE_SKILL.parent)
            self.assertFalse((home / ".codex" / "config.toml").exists())
            self.assertFalse((home / ".agents/skills/engineering-workflow").exists())
            self.assertFalse((home / ".codex/agents/task-analyst.toml").exists())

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
            (source_repo / ".agents/skills/redmine-task-management").mkdir(parents=True)
            (source_repo / ".codex" / "agents").mkdir(parents=True)
            target_home.mkdir()
            shutil.copy2(INSTALLER, source_repo / "scripts" / INSTALLER.name)
            shutil.copy2(SKILL, source_repo / ".agents" / "skills" / "uer-review" / "SKILL.md")
            shutil.copy2(GIT_SKILL, source_repo / ".agents" / "skills" / "git-change-management" / "SKILL.md")
            shutil.copy2(REDMINE_SKILL, source_repo / ".agents/skills/redmine-task-management/SKILL.md")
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
