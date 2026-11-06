"""Exercise opt-in native specialist profiles using isolated source and home fixtures."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PROFILES = ("task-analyst", "solution-architect", "development-agent", "test-engineer")
LEGACY_SKILLS = ("uer-review", "git-change-management", "redmine-task-management")


class EngineeringInstallationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="engineering install space ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source repo"
        self.home = self.root / "target home"
        self.home.mkdir()
        (self.source / "scripts").mkdir(parents=True)
        shutil.copy2(ROOT / "scripts/install-local.sh", self.source / "scripts/install-local.sh")
        for name in (*LEGACY_SKILLS, "engineering-workflow"):
            directory = self.source / ".agents/skills" / name
            directory.mkdir(parents=True)
            (directory / "SKILL.md").write_text("Synthetic skill fixture\n")
        (self.source / ".codex/agents").mkdir(parents=True)
        for name in (*PROFILES, "universal-reviewer"):
            self.source_profile(name).write_bytes(self.version(name, 1))

    @staticmethod
    def version(name: str, version: int) -> bytes:
        return f'name = "{name.replace("-", "_")}"\ndescription = "Version {version}"\n'.encode()

    def source_profile(self, name: str) -> Path:
        return self.source / ".codex/agents" / f"{name}.toml"

    def target_profile(self, name: str) -> Path:
        return self.home / ".codex/agents" / f"{name}.toml"

    def baseline(self, name: str) -> Path:
        return self.home / ".codex/agents" / f".{name}.toml.toolkit-baseline"

    def install(self, *selection: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.source / "scripts/install-local.sh"), "--target-home", str(self.home), *selection],
            capture_output=True, text=True, check=False,
        )

    def engineering_install(self) -> subprocess.CompletedProcess[str]:
        return self.install("--component", "engineering-workflow")

    def assert_profiles(self, version: int) -> None:
        for name in PROFILES:
            target = self.target_profile(name)
            baseline = self.baseline(name)
            self.assertTrue(target.is_file())
            self.assertFalse(target.is_symlink())
            self.assertEqual(target.read_bytes(), self.version(name, version))
            self.assertTrue(baseline.is_file())
            self.assertFalse(baseline.is_symlink())
            self.assertEqual(baseline.read_bytes(), self.version(name, version))

    def assert_no_installation(self) -> None:
        self.assertFalse((self.home / ".agents").exists())
        for name in PROFILES:
            if name != self.conflicting_name:
                self.assertFalse(self.target_profile(name).exists())
                self.assertFalse(self.baseline(name).exists())

    def test_fresh_repeat_and_duplicate_selection_install_only_engineering(self) -> None:
        for selection in (
            ("--component", "engineering-workflow"),
            ("--component", "engineering-workflow", "--component", "engineering-workflow"),
        ):
            result = self.install(*selection)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(result.stdout.splitlines()), 5)
            self.assert_profiles(1)
        skill = self.home / ".agents/skills/engineering-workflow"
        self.assertTrue(skill.is_symlink())
        self.assertEqual(skill.readlink(), self.source / ".agents/skills/engineering-workflow")
        self.assertEqual(set(skill.parent.iterdir()), {skill})
        self.assertEqual(len(list(self.target_profile(PROFILES[0]).parent.iterdir())), 8)
        for name in (*PROFILES, "universal-reviewer"):
            self.assertEqual(self.source_profile(name).read_bytes(), self.version(name, 1))

    def test_selected_engineering_needs_no_legacy_sources(self) -> None:
        for name in LEGACY_SKILLS:
            shutil.rmtree(self.source / ".agents/skills" / name)
        self.source_profile("universal-reviewer").unlink()
        result = self.engineering_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_profiles(1)

    def test_legacy_default_needs_no_engineering_sources(self) -> None:
        shutil.rmtree(self.source / ".agents/skills/engineering-workflow")
        for name in PROFILES:
            self.source_profile(name).unlink()
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 4)
        self.assertFalse((self.home / ".agents/skills/engineering-workflow").exists())

    def test_explicit_engineering_and_uer_keep_distinct_receipts_and_deduplicate(self) -> None:
        result = self.install(
            "--component", "engineering-workflow", "--component", "uer",
            "--component", "engineering-workflow", "--component", "uer",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 7)
        self.assert_profiles(1)
        self.assertEqual(self.baseline("universal-reviewer").read_bytes(), self.version("universal-reviewer", 1))
        self.assertFalse((self.home / ".agents/skills/git-change-management").exists())
        self.assertFalse((self.home / ".agents/skills/redmine-task-management").exists())

    def test_legacy_default_stays_three_components_and_all_explicitly_adds_engineering(self) -> None:
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 4)
        self.assertFalse((self.home / ".agents/skills/engineering-workflow").exists())
        for name in PROFILES:
            self.assertFalse(self.target_profile(name).exists())
        result = self.install("--all")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 9)
        self.assert_profiles(1)
        self.assertEqual(self.baseline("universal-reviewer").read_bytes(), self.version("universal-reviewer", 1))
        for name in (*LEGACY_SKILLS, "engineering-workflow"):
            self.assertTrue((self.home / ".agents/skills" / name).is_symlink())

    def test_untouched_managed_profiles_upgrade_independently(self) -> None:
        result = self.engineering_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        for name in PROFILES:
            self.source_profile(name).write_bytes(self.version(name, 2))
        for _ in range(2):
            result = self.engineering_install()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_profiles(2)

    def test_local_edit_in_any_profile_prevents_all_upgrades(self) -> None:
        for name in PROFILES:
            with self.subTest(profile=name):
                self.home = self.root / f"home-{name}"
                self.home.mkdir()
                for profile in PROFILES:
                    self.source_profile(profile).write_bytes(self.version(profile, 1))
                result = self.engineering_install()
                self.assertEqual(result.returncode, 0, result.stderr)
                custom = self.version(name, 1) + b"# local edit\n"
                self.target_profile(name).write_bytes(custom)
                for profile in PROFILES:
                    self.source_profile(profile).write_bytes(self.version(profile, 2))
                result = self.install("--all")
                self.assertNotEqual(result.returncode, 0)
                for profile in PROFILES:
                    self.assertEqual(self.target_profile(profile).read_bytes(), custom if profile == name else self.version(profile, 1))
                    self.assertEqual(self.baseline(profile).read_bytes(), self.version(profile, 1))
                    self.assertEqual(self.source_profile(profile).read_bytes(), self.version(profile, 2))
                self.assertFalse((self.home / ".agents/skills/uer-review").exists())
                self.assertFalse(self.target_profile("universal-reviewer").exists())

    def test_conflict_at_any_profile_prevents_complete_selection(self) -> None:
        for name in PROFILES:
            for kind in ("file", "directory", "foreign-link", "broken-link"):
                with self.subTest(profile=name, kind=kind):
                    self.home = self.root / f"home-{name}-{kind}"
                    self.home.mkdir()
                    self.conflicting_name = name
                    target = self.target_profile(name)
                    target.parent.mkdir(parents=True)
                    foreign = self.root / "foreign"
                    foreign.write_bytes(b"user-owned")
                    if kind == "file":
                        target.write_bytes(b"user-owned")
                    elif kind == "directory":
                        target.mkdir()
                        (target / "user-file").write_bytes(b"user-owned")
                    else:
                        target.symlink_to(foreign if kind == "foreign-link" else self.root / "missing")
                    result = self.install("--all")
                    self.assertNotEqual(result.returncode, 0)
                    self.assert_no_installation()
                    self.assertFalse(self.target_profile("universal-reviewer").exists())
                    self.assertEqual(foreign.read_bytes(), b"user-owned")
                    if kind == "file":
                        self.assertEqual(target.read_bytes(), b"user-owned")
                    elif kind == "directory":
                        self.assertEqual((target / "user-file").read_bytes(), b"user-owned")
                    else:
                        self.assertTrue(target.is_symlink())
                        self.assertEqual(target.readlink(), foreign if kind == "foreign-link" else self.root / "missing")
                    self.assertFalse(self.baseline(name).exists())

    def test_conflicting_per_profile_receipts_block_before_installation(self) -> None:
        for name in PROFILES:
            for kind in ("file", "directory", "foreign-link", "broken-link"):
                with self.subTest(profile=name, kind=kind):
                    self.home = self.root / f"home-receipt-{name}-{kind}"
                    self.home.mkdir()
                    self.conflicting_name = name
                    baseline = self.baseline(name)
                    baseline.parent.mkdir(parents=True)
                    foreign = self.root / "foreign-receipt"
                    foreign.write_bytes(b"user-owned")
                    if kind == "file":
                        baseline.write_bytes(b"user-owned")
                    elif kind == "directory":
                        baseline.mkdir()
                    else:
                        baseline.symlink_to(foreign if kind == "foreign-link" else self.root / "missing")
                    result = self.engineering_install()
                    self.assertNotEqual(result.returncode, 0)
                    self.assert_no_installation()
                    self.assertFalse(self.target_profile(name).exists())
                    self.assertEqual(foreign.read_bytes(), b"user-owned")
                    if kind == "file":
                        self.assertEqual(baseline.read_bytes(), b"user-owned")
                    elif kind == "directory":
                        self.assertTrue(baseline.is_dir())
                    else:
                        self.assertTrue(baseline.is_symlink())

    def test_matching_profile_symlinks_migrate_without_source_corruption(self) -> None:
        self.target_profile(PROFILES[0]).parent.mkdir(parents=True)
        for name in PROFILES:
            self.target_profile(name).symlink_to(self.source_profile(name))
        result = self.engineering_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_profiles(1)
        for name in PROFILES:
            self.assertEqual(self.source_profile(name).read_bytes(), self.version(name, 1))
        self.target_profile(PROFILES[0]).write_bytes(b"local edit")
        self.assertEqual(self.source_profile(PROFILES[0]).read_bytes(), self.version(PROFILES[0], 1))

    def test_last_missing_source_blocks_all_before_any_installation(self) -> None:
        self.source_profile(PROFILES[-1]).unlink()
        result = self.install("--all")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_symlink_parent_is_rejected_without_changing_external_directory(self) -> None:
        external = self.root / "external"
        external.mkdir()
        (self.home / ".codex").symlink_to(external)
        result = self.engineering_install()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(list(external.iterdir()), [])
        self.assertFalse((self.home / ".agents").exists())


if __name__ == "__main__":
    unittest.main()
