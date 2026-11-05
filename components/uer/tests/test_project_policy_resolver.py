"""Local project policy alongside immutable MR code snapshots."""

import hashlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[3]
RESOLVER = ROOT / "components/uer/scripts/adapter_policy.py"
SPEC = importlib.util.spec_from_file_location("project_adapter_policy", RESOLVER)
assert SPEC and SPEC.loader
policy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(policy)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], text=True, capture_output=True, check=True).stdout.strip()


class ProjectPolicyResolverTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="uer project policy ")
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name)
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "uer@example.test")
        git(self.repo, "config", "user.name", "UER Test")
        self.write("app/api/handler.py", "value = 1\n")
        self.base = self.commit("base")
        self.write("app/api/handler.py", "value = 2\n")
        self.head = self.commit("head")

    def write(self, name: str, data: str) -> Path:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")
        return path

    def commit(self, message: str) -> str:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", message)
        return git(self.repo, "rev-parse", "HEAD")

    def adapter(self, extra: str = "") -> Path:
        return self.write(".review/adapter.yaml", "schema_version: 1\nproject: {id: local, name: Local}\nmodules:\n  - {id: api, roots: [app/api]}\n" + extra)

    def resolve(self) -> dict:
        return policy.resolve(self.repo, self.base, self.base, self.head, project_policy=True)

    def manifest(self, result: dict, anchor: str | None = None) -> dict:
        snapshot = result["policy_snapshot"]
        self.assertIsNone(snapshot["sha"])
        self.assertEqual(snapshot["source"], "project_directory")
        self.assertEqual(snapshot["anchor_sha"], anchor or self.base)
        manifest = snapshot["project_policy"]
        self.assertEqual(manifest["root"], str(self.repo))
        self.assertEqual(manifest["source"], "project_directory")
        files = manifest["files"]
        self.assertEqual([item["path"] for item in files], sorted({item["path"] for item in files}))
        canonical = json.dumps(files, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.assertEqual(manifest["digest"], hashlib.sha256(canonical).hexdigest())
        return {item["path"]: item["sha256"] for item in files}

    def test_untracked_local_adapter_and_instructions_apply_to_committed_code(self) -> None:
        self.adapter()
        self.write("AGENTS.md", "Root policy\n")
        self.write("app/api/AGENTS.override.md", "API override\n")
        self.write("app/api/AGENTS.md", "Shadowed API policy\n")
        self.write("app/dirty.py", "outside reviewed snapshot\n")
        self.write("app/api/handler.py", "dirty code\n")
        result = self.resolve()
        self.assertEqual(result["policy_status"], "valid")
        self.assertEqual(result["code_snapshot"], {"base_sha": self.base, "head_sha": self.head, "source": self.head})
        self.assertEqual(list(result["paths"]), ["app/api/handler.py"])
        selected = result["paths"]["app/api/handler.py"]
        self.assertEqual(selected["modules"], ["api"])
        self.assertEqual([item["path"] for item in selected["instructions"]], ["AGENTS.md", "app/api/AGENTS.override.md"])
        self.assertTrue(all(item["source"] == "project_directory:" + item["path"] for item in selected["instructions"]))
        files = self.manifest(result)
        self.assertIsNone(files["AGENTS.override.md"])
        self.assertIsNone(files["app/AGENTS.md"])
        self.assertIn("app/api/AGENTS.override.md", files)
        self.assertNotIn("app/api/AGENTS.md", files)
        self.assertNotIn("app/api/handler.py", files)
        self.assertTrue(result["coverage"]["pass_allowed"])

    def test_local_docs_and_scoped_skill_are_frozen_and_readable(self) -> None:
        self.adapter("documentation:\n  - {id: DOC, path: docs/api.md}\nextensions:\n  skills:\n    - {id: API, path: .agents/skills/api/SKILL.md, scope: {modules: [api]}}\n")
        self.write("docs/api.md", "API contract\n")
        self.write(".agents/skills/api/SKILL.md", "API reviewer instructions\n")
        result = self.resolve()
        self.assertEqual(result["policy_status"], "valid", result["diagnostics"])
        files = self.manifest(result)
        for name in ("docs/api.md", ".agents/skills/api/SKILL.md"):
            self.assertEqual(files[name], hashlib.sha256((self.repo / name).read_bytes()).hexdigest())
            self.assertEqual(policy.read_worktree(self.repo, name, files[name])["status"], "ready")
        self.assertEqual(result["paths"]["app/api/handler.py"]["skills"], ["API"])
        self.assertEqual(result["policy"]["documentation"]["DOC"]["source"], "project_directory:docs/api.md")

    def test_missing_local_adapter_is_generic_without_target_fallback(self) -> None:
        self.adapter()
        target = self.commit("target policy")
        (self.repo / ".review/adapter.yaml").unlink()
        result = policy.resolve(self.repo, self.base, target, self.head, project_policy=True)
        self.assertEqual((result["execution_mode"], result["policy_status"]), ("generic", "missing"))
        self.assertIsNone(self.manifest(result, target)[".review/adapter.yaml"])

    def test_invalid_local_adapter_does_not_fall_back_to_target(self) -> None:
        self.adapter()
        target = self.commit("target policy")
        self.write(".review/adapter.yaml", "schema_version: 999\n")
        result = policy.resolve(self.repo, self.base, target, self.head, project_policy=True)
        self.assertEqual(result["policy_status"], "incompatible")
        self.assertFalse(result["coverage"]["pass_allowed"])

    def test_explicit_target_mode_ignores_local_policy_and_keeps_legacy_shape(self) -> None:
        self.adapter()
        self.write("AGENTS.md", "Local only\n")
        result = policy.resolve(self.repo, self.base, self.base, self.head)
        self.assertEqual(result["policy_status"], "missing")
        self.assertEqual(result["policy_snapshot"], {"sha": self.base, "source": self.base})
        self.assertEqual(result["paths"]["app/api/handler.py"]["instructions"], [])

    def test_local_policy_rejects_symlink_reference(self) -> None:
        self.adapter()
        self.write("AGENTS.md", "Root policy\n")
        (self.repo / "AGENTS.override.md").symlink_to("AGENTS.md")
        result = self.resolve()
        self.assertFalse(result["coverage"]["pass_allowed"])
        self.assertIn("instruction_unavailable", [item["code"] for item in result["diagnostics"]])

    def test_policy_content_drift_before_return_blocks_coverage(self) -> None:
        self.adapter()
        agents = self.write("AGENTS.md", "Initial policy\n")
        original = policy.instructions

        def change_after_read(snapshot, path):
            answer = original(snapshot, path)
            agents.write_text("Changed policy\n")
            return answer

        with mock.patch.object(policy, "instructions", change_after_read):
            result = self.resolve()
        self.assertFalse(result["coverage"]["pass_allowed"])
        self.assertEqual(result["coverage"]["project_policy"], "unconfirmed")
        self.assertIn("project_policy_changed", [item["code"] for item in result["diagnostics"]])

    def test_missing_override_appearance_before_return_blocks_coverage(self) -> None:
        self.adapter()
        self.write("AGENTS.md", "Initial policy\n")
        original = policy.instructions

        def introduce_override(snapshot, path):
            answer = original(snapshot, path)
            self.write("AGENTS.override.md", "New higher precedence policy\n")
            return answer

        with mock.patch.object(policy, "instructions", introduce_override):
            result = self.resolve()
        self.assertFalse(result["coverage"]["pass_allowed"])
        self.assertIn("project_policy_changed", [item["code"] for item in result["diagnostics"]])
        self.assertIsNone(self.manifest(result)["AGENTS.override.md"])

    def test_selected_policy_removal_before_return_blocks_coverage(self) -> None:
        self.adapter()
        agents = self.write("AGENTS.md", "Initial policy\n")
        original = policy.instructions

        def remove_after_read(snapshot, path):
            answer = original(snapshot, path)
            agents.unlink()
            return answer

        with mock.patch.object(policy, "instructions", remove_after_read):
            result = self.resolve()
        self.assertFalse(result["coverage"]["pass_allowed"])
        self.assertIn("project_policy_changed", [item["code"] for item in result["diagnostics"]])

    def test_selected_policy_replacement_by_link_before_return_blocks_coverage(self) -> None:
        self.adapter()
        agents = self.write("AGENTS.md", "Initial policy\n")
        self.write("replacement.md", "Replacement policy\n")
        original = policy.instructions

        def replace_after_read(snapshot, path):
            answer = original(snapshot, path)
            agents.unlink()
            agents.symlink_to("replacement.md")
            return answer

        with mock.patch.object(policy, "instructions", replace_after_read):
            result = self.resolve()
        self.assertFalse(result["coverage"]["pass_allowed"])
        self.assertIn("project_policy_changed", [item["code"] for item in result["diagnostics"]])

    def test_isolated_cli_readback_rejects_changed_selected_bytes(self) -> None:
        self.adapter()
        agents = self.write("AGENTS.md", "Initial policy\n")
        result = self.resolve()
        selected_hash = self.manifest(result)["AGENTS.md"]
        args = [sys.executable, "-I", str(RESOLVER), "read", "--repo", str(self.repo), "--path", "AGENTS.md", "--expected-sha256", selected_hash]
        ready = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertEqual(json.loads(ready.stdout)["content"], "Initial policy\n")
        agents.write_text("Changed policy\n")
        changed = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(changed.returncode, 0, changed.stderr)
        self.assertEqual(json.loads(changed.stdout)["status"], "unavailable")

    def test_project_mode_requires_immutable_head_and_target_anchor(self) -> None:
        with self.assertRaises(ValueError):
            policy.resolve(self.repo, self.base, None, None, project_policy=True)
        with self.assertRaises(ValueError):
            policy.resolve(self.repo, self.base, self.base, None, project_policy=True)

    def test_project_mode_requires_git_root(self) -> None:
        with self.assertRaises(ValueError):
            policy.resolve(self.repo / "app", self.base, self.base, self.head, project_policy=True)

    def test_cli_project_policy_preserves_immutable_code(self) -> None:
        self.adapter()
        process = subprocess.run([sys.executable, "-I", str(RESOLVER), "resolve", "--repo", str(self.repo), "--base-ref", self.base, "--policy-ref", self.base, "--head-ref", self.head, "--project-policy"], capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result["policy_snapshot"]["source"], "project_directory")
        self.assertEqual(result["code_snapshot"]["source"], self.head)

    def test_cli_project_policy_rejects_worktree_code_mode(self) -> None:
        process = subprocess.run([sys.executable, "-I", str(RESOLVER), "resolve", "--repo", str(self.repo), "--base-ref", self.base, "--worktree", "--project-policy"], capture_output=True, text=True)
        self.assertEqual(process.returncode, 2)
        self.assertIn("--project-policy requires --policy-ref and --head-ref", process.stderr)
