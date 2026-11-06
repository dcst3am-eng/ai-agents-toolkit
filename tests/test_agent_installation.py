"""Exercise native-discoverable UER profile installation in temporary homes."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "scripts/install-local.sh"
V1 = b'name = "universal_reviewer"\ndescription = "Version 1"\ndeveloper_instructions = "Read only"\n'
V2 = b'name = "universal_reviewer"\ndescription = "Version 2"\ndeveloper_instructions = "Read only"\n'


class AgentInstallationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="uer install space ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source repo"
        self.home = self.root / "target home"
        self.home.mkdir()
        (self.source / "scripts").mkdir(parents=True)
        shutil.copy2(INSTALLER, self.source / "scripts/install-local.sh")
        for skill in ("uer-review", "git-change-management", "redmine-task-management", "engineering-workflow"):
            directory = self.source / ".agents/skills" / skill
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text("Synthetic skill fixture\n")
        self.profile = self.source / ".codex/agents/universal-reviewer.toml"
        self.profile.parent.mkdir(parents=True)
        self.profile.write_bytes(V1)
        for name in ("task-analyst", "solution-architect", "development-agent", "test-engineer"):
            (self.profile.parent / f"{name}.toml").write_bytes(V1)
        self.target = self.home / ".codex/agents/universal-reviewer.toml"
        self.baseline = self.target.parent / ".universal-reviewer.toml.toolkit-baseline"

    def select_home(self, name: str) -> None:
        self.home = self.root / name
        self.home.mkdir()
        self.target = self.home / ".codex/agents/universal-reviewer.toml"
        self.baseline = self.target.parent / ".universal-reviewer.toml.toolkit-baseline"

    def install(self, *selection: str, env: dict[str, str] | None = None):
        return subprocess.run(
            ["bash", str(self.source / "scripts/install-local.sh"),
             "--target-home", str(self.home), *(selection or ("--component", "uer"))],
            capture_output=True, text=True, check=False, env=env,
        )

    def assert_installed(self, expected: bytes) -> None:
        self.assertTrue(self.target.is_file())
        self.assertFalse(self.target.is_symlink(), "Native agent profile must be a regular file")
        self.assertEqual(self.target.read_bytes(), expected)
        self.assertTrue(self.baseline.is_file())
        self.assertFalse(self.baseline.is_symlink())
        self.assertEqual(self.baseline.read_bytes(), expected)
        skill = self.home / ".agents/skills/uer-review"
        self.assertTrue(skill.is_symlink())
        self.assertEqual(skill.resolve(), self.source / ".agents/skills/uer-review")

    def test_fresh_install_and_repeat_keep_a_regular_native_profile(self) -> None:
        for _ in range(2):
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_installed(V1)

    def test_previous_installer_symlink_is_migrated_without_changing_source(self) -> None:
        self.target.parent.mkdir(parents=True)
        self.target.symlink_to(self.profile)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed(V1)
        self.assertEqual(self.profile.read_bytes(), V1)

    def test_matching_manual_copy_is_adopted_and_updated(self) -> None:
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(V1)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed(V1)
        self.profile.write_bytes(V2)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed(V2)

    def test_managed_copy_updates_to_new_source_and_stays_regular(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed(V1)
        self.profile.write_bytes(V2)
        for _ in range(2):
            result = self.install()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_installed(V2)

    def test_local_profile_edits_block_all_without_installing_other_skills(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed(V1)
        custom = V1 + b"# local customization\n"
        self.target.write_bytes(custom)
        self.profile.write_bytes(V2)
        result = self.install("--all")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.target.read_bytes(), custom)
        self.assertEqual(self.baseline.read_bytes(), V1)
        self.assertEqual(self.profile.read_bytes(), V2)
        self.assertFalse((self.home / ".agents/skills/git-change-management").exists())
        self.assertFalse((self.home / ".agents/skills/redmine-task-management").exists())

    def test_foreign_profile_targets_are_preserved_before_any_skill_install(self) -> None:
        for kind in ("file", "directory", "foreign-link", "broken-link"):
            with self.subTest(kind=kind):
                self.select_home("target home " + kind)
                self.target.parent.mkdir(parents=True, exist_ok=True)
                other = self.root / "user-profile.toml"
                other.write_bytes(b"user-owned")
                if kind == "file":
                    self.target.write_bytes(b"user-owned")
                elif kind == "directory":
                    self.target.mkdir()
                    (self.target / "user-file").write_bytes(b"user-owned")
                else:
                    self.target.symlink_to(other if kind == "foreign-link" else self.root / "missing")
                result = self.install("--all")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.home / ".agents").exists())
                self.assertFalse(self.baseline.exists())
                self.assertEqual(other.read_bytes(), b"user-owned")
                if kind == "file":
                    self.assertEqual(self.target.read_bytes(), b"user-owned")
                    self.target.unlink()
                elif kind == "directory":
                    self.assertEqual((self.target / "user-file").read_bytes(), b"user-owned")
                    shutil.rmtree(self.target)
                else:
                    self.assertTrue(self.target.is_symlink())
                    self.assertEqual(self.target.readlink(), other if kind == "foreign-link" else self.root / "missing")
                    self.target.unlink()

    def test_conflicting_baseline_is_preserved_before_any_installation(self) -> None:
        for kind in ("file", "directory", "foreign-link", "broken-link"):
            with self.subTest(kind=kind):
                self.select_home("target home " + kind)
                self.target.parent.mkdir(parents=True, exist_ok=True)
                other = self.root / "user-state"
                other.write_bytes(b"user-owned")
                if kind == "file":
                    self.baseline.write_bytes(b"user-owned")
                elif kind == "directory":
                    self.baseline.mkdir()
                else:
                    self.baseline.symlink_to(other if kind == "foreign-link" else self.root / "missing")
                result = self.install()
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.target.exists() or self.target.is_symlink())
                self.assertFalse((self.home / ".agents").exists())
                self.assertEqual(other.read_bytes(), b"user-owned")
                if kind == "file":
                    self.assertEqual(self.baseline.read_bytes(), b"user-owned")
                    self.baseline.unlink()
                elif kind == "directory":
                    self.assertTrue(self.baseline.is_dir())
                    self.baseline.rmdir()
                else:
                    self.assertTrue(self.baseline.is_symlink())
                    self.baseline.unlink()

    def test_other_component_conflict_prevents_profile_upgrade(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed(V1)
        self.profile.write_bytes(V2)
        conflict = self.home / ".agents/skills/git-change-management"
        conflict.write_bytes(b"user-owned")
        result = self.install("--all")
        self.assertNotEqual(result.returncode, 0)
        self.assert_installed(V1)
        self.assertEqual(conflict.read_bytes(), b"user-owned")

    def test_failed_copy_does_not_truncate_profile_or_advance_baseline(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_installed(V1)
        self.profile.write_bytes(V2)
        commands = self.root / "commands"
        commands.mkdir()
        failing_cp = commands / "cp"
        failing_cp.write_text("#!/bin/sh\nexit 23\n")
        failing_cp.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = str(commands) + os.pathsep + env.get("PATH", "")
        result = self.install(env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assert_installed(V1)
        self.assertEqual(set(self.target.parent.iterdir()), {self.target, self.baseline})


if __name__ == "__main__":
    unittest.main()
