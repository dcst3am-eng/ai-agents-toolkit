#!/usr/bin/env python3
"""Read-only Project Adapter discovery and policy resolution for UER.

The adapter supplies data, never commands. Git is called with fixed argument
vectors, and only the selected policy snapshot supplies normative content.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any


ADAPTER = ".review/adapter.yaml"
SCHEMA = Path(__file__).resolve().parents[1] / "contracts" / "adapter-v1.schema.json"
REF_PATTERN = re.compile(r"^[A-Za-z0-9_./-]+$")


def diagnostic(code: str, message: str, **details: Any) -> dict[str, Any]:
    return {"code": code, "message": message, **details}


def git(repo: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "-c", "core.fsmonitor=false", "-C", str(repo), *args],
        capture_output=True,
        check=False,
        timeout=30,
    )
    if result.returncode:
        raise OSError(result.stderr.decode("utf-8", "replace").strip() or "Git command failed")
    return result.stdout


def commit_sha(repo: Path, ref: str) -> str:
    if not REF_PATTERN.fullmatch(ref) or ref.startswith("-"):
        raise OSError("Invalid Git ref syntax")
    return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").decode().strip()


def safe_path(value: str, *, glob: bool = False) -> str:
    if not value or value.startswith("/") or "\\" in value or "\x00" in value:
        raise ValueError(f"Unsafe repository path: {value!r}")
    if value.startswith("!") or "://" in value or any(part == ".." for part in value.split("/")):
        raise ValueError(f"Unsafe repository path: {value!r}")
    if not glob and any(mark in value for mark in "*?[]"):
        raise ValueError(f"Glob not allowed here: {value!r}")
    normalized = str(PurePosixPath(value))
    if normalized != value and value != ".":
        raise ValueError(f"Non-canonical repository path: {value!r}")
    return value


class WorktreeReadUnavailable(OSError):
    """A local path could not be inspected without crossing a trust boundary."""


class SymlinkReference(ValueError):
    """A local policy path contains a symbolic link."""


class SecureWorktreeReader:
    """Read relative paths through one Git-root fd, without following links."""

    DIRECTORY_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    FILE_FLAGS = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)

    def __init__(self, repo: Path):
        required = ("O_DIRECTORY", "O_NOFOLLOW", "O_CLOEXEC", "O_NONBLOCK")
        if (any(not hasattr(os, name) for name in required)
                or os.open not in os.supports_dir_fd
                or os.stat not in os.supports_dir_fd
                or os.stat not in os.supports_follow_symlinks):
            raise WorktreeReadUnavailable("Secure openat/no-follow worktree APIs are unavailable")
        try:
            self.root_fd = os.open(repo, self.DIRECTORY_FLAGS)
        except OSError as error:
            raise WorktreeReadUnavailable(f"Cannot securely open Git root: {error}") from error
        try:
            if not stat.S_ISDIR(os.fstat(self.root_fd).st_mode):
                raise WorktreeReadUnavailable("Git root is not an opened directory")
        except BaseException:
            os.close(self.root_fd)
            raise

    def __enter__(self) -> SecureWorktreeReader:
        return self

    def __exit__(self, *_: object) -> None:
        os.close(self.root_fd)

    @staticmethod
    def _stat(parent_fd: int, name: str) -> os.stat_result | None:
        try:
            return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise WorktreeReadUnavailable(f"Cannot securely inspect {name}: {error}") from error

    @staticmethod
    def _open_checked(parent_fd: int, name: str, flags: int, expected: os.stat_result) -> int:
        try:
            fd = os.open(name, flags, dir_fd=parent_fd)
        except OSError as error:
            raise WorktreeReadUnavailable(f"Path changed or cannot be opened securely: {name}: {error}") from error
        try:
            actual = os.fstat(fd)
            if (actual.st_dev, actual.st_ino, stat.S_IFMT(actual.st_mode)) != (expected.st_dev, expected.st_ino, stat.S_IFMT(expected.st_mode)):
                raise WorktreeReadUnavailable(f"Path changed during secure open: {name}")
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _open_target(self, path: str) -> int | None:
        safe_path(path)
        if path == ".":
            return os.dup(self.root_fd)
        parts = PurePosixPath(path).parts
        with contextlib.ExitStack() as opened:
            parent_fd = self.root_fd
            for name in parts[:-1]:
                before = self._stat(parent_fd, name)
                if before is None or not stat.S_ISDIR(before.st_mode):
                    if before is not None and stat.S_ISLNK(before.st_mode):
                        raise SymlinkReference(f"Symlink reference is not allowed: {path}")
                    return None
                parent_fd = self._open_checked(parent_fd, name, self.DIRECTORY_FLAGS, before)
                opened.callback(os.close, parent_fd)
            name = parts[-1]
            before = self._stat(parent_fd, name)
            if before is None:
                return None
            if stat.S_ISLNK(before.st_mode):
                raise SymlinkReference(f"Symlink reference is not allowed: {path}")
            if not (stat.S_ISREG(before.st_mode) or stat.S_ISDIR(before.st_mode)):
                raise WorktreeReadUnavailable(f"Non-regular worktree path: {path}")
            flags = self.DIRECTORY_FLAGS if stat.S_ISDIR(before.st_mode) else self.FILE_FLAGS
            return self._open_checked(parent_fd, name, flags, before)

    def kind(self, path: str) -> str | None:
        fd = self._open_target(path)
        if fd is None:
            return None
        try:
            mode = os.fstat(fd).st_mode
            return "file" if stat.S_ISREG(mode) else "directory" if stat.S_ISDIR(mode) else None
        finally:
            os.close(fd)

    def has_symlink(self, path: str) -> bool:
        try:
            self.kind(path)
            return False
        except SymlinkReference:
            return True

    def read(self, path: str) -> bytes | None:
        fd = self._open_target(path)
        if fd is None:
            return None
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode):
                raise WorktreeReadUnavailable(f"Expected a regular worktree file: {path}")
            chunks: list[bytes] = []
            while chunk := os.read(fd, 65536):
                chunks.append(chunk)
            after = os.fstat(fd)
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise WorktreeReadUnavailable(f"Worktree file changed during read: {path}")
            return b"".join(chunks)
        finally:
            os.close(fd)


class Snapshot:
    def __init__(self, repo: Path, sha: str | None, worktree: SecureWorktreeReader | OSError | None = None, *, source: str | None = None):
        self.repo = repo
        self.sha = sha
        self.worktree = worktree
        self.source_label = source
        self.cached_reads: dict[str, bytes] = {}
        self.policy_reads: dict[str, bytes | None] = {}
        self.entries: dict[str, str] = {}
        if sha is not None:
            for record in git(repo, "ls-tree", "-rz", sha).split(b"\0"):
                if not record:
                    continue
                metadata, raw_path = record.split(b"\t", 1)
                mode = metadata.split(b" ", 1)[0].decode()
                self.entries[raw_path.decode("utf-8", "surrogateescape")] = mode

    @property
    def source(self) -> str:
        return self.source_label or self.sha or "worktree"

    def has_symlink(self, path: str) -> bool:
        safe_path(path)
        if self.sha is not None:
            parts = PurePosixPath(path).parts
            return any(self.entries.get("/".join(parts[:count])) == "120000" for count in range(1, len(parts) + 1))
        return self._reader().has_symlink(path)

    def _reader(self) -> SecureWorktreeReader:
        if isinstance(self.worktree, OSError):
            raise self.worktree
        if self.worktree is None:
            raise WorktreeReadUnavailable("Secure worktree reader is unavailable")
        return self.worktree

    def is_file(self, path: str) -> bool:
        safe_path(path)
        if self.sha is not None:
            return self.entries.get(path) in {"100644", "100755"}
        return self._reader().kind(path) == "file"

    def is_dir(self, path: str) -> bool:
        safe_path(path)
        if path == ".":
            return True
        if self.sha is not None:
            return any(name.startswith(path + "/") for name in self.entries)
        return self._reader().kind(path) == "directory"

    def read(self, path: str) -> bytes | None:
        safe_path(path)
        if self.sha is not None:
            if not self.is_file(path):
                return None
            return git(self.repo, "show", f"{self.sha}:{path}")
        if self.source_label == "project_directory":
            if path not in self.policy_reads:
                self.policy_reads[path] = self._reader().read(path)
            return self.policy_reads[path]
        if path not in self.cached_reads:
            raw = self._reader().read(path)
            if raw is not None:
                self.cached_reads[path] = raw
            return raw
        return self.cached_reads[path]

    def project_manifest(self) -> dict[str, Any]:
        files = [{"path": path, "sha256": hashlib.sha256(raw).hexdigest() if raw is not None else None}
                 for path, raw in sorted(self.policy_reads.items())]
        # Match uer_state.validation.canonical_bytes without importing the state
        # runtime: the standalone resolver also runs under Python's -I mode.
        canonical = json.dumps(files, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
        return {"source": "project_directory", "root": str(self.repo), "digest": hashlib.sha256(canonical).hexdigest(), "files": files}

    def verify_project_reads(self) -> None:
        original = os.fstat(self._reader().root_fd)
        # Open the named root again: the original fd alone would miss a root or
        # parent-directory replacement after discovery.
        actual_root = Path(git(self.repo, "rev-parse", "--show-toplevel").decode().strip()).resolve()
        if actual_root != self.repo:
            raise WorktreeReadUnavailable("Project policy Git root changed during resolution")
        with SecureWorktreeReader(self.repo) as fresh:
            current = os.fstat(fresh.root_fd)
            if (original.st_dev, original.st_ino) != (current.st_dev, current.st_ino):
                raise WorktreeReadUnavailable("Project policy root changed during resolution")
            for path, expected in self.policy_reads.items():
                if fresh.read(path) != expected:
                    raise WorktreeReadUnavailable(f"Project policy changed during resolution: {path}")


def yaml_document(raw: bytes) -> Any:
    import yaml

    class UniqueLoader(yaml.SafeLoader):
        pass

    def construct_mapping(loader: Any, node: Any) -> dict[Any, Any]:
        result: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = loader.construct_object(key_node)
            if key in result:
                raise ValueError(f"Duplicate YAML key: {key}")
            result[key] = loader.construct_object(value_node)
        return result

    UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)
    return yaml.load(raw, Loader=UniqueLoader)


def validate_glob(pattern: str, item_id: str, problems: list[dict[str, Any]]) -> None:
    try:
        safe_path(pattern, glob=True)
    except ValueError as error:
        problems.append(diagnostic("unsafe_path", str(error), id=item_id, pattern=pattern))
        return
    from pathspec.patterns.gitwildmatch import GitWildMatchPattern, GitWildMatchPatternError

    try:
        parsed = GitWildMatchPattern(pattern)
    except (GitWildMatchPatternError, re.error, ValueError) as error:
        problems.append(diagnostic("invalid_glob", str(error), id=item_id, pattern=pattern))
        return
    if parsed.include is not True or parsed.regex is None:
        problems.append(diagnostic("invalid_glob", "Pattern is a comment or has no matching effect", id=item_id, pattern=pattern))


def validate_adapter(snapshot: Snapshot) -> tuple[str, dict[str, Any] | None, list[dict[str, Any]]]:
    if snapshot.sha is not None and snapshot.has_symlink(ADAPTER):
        return "invalid", None, [diagnostic("adapter_symlink", "Adapter must be a regular file within the policy snapshot")]
    try:
        raw = snapshot.read(ADAPTER)
    except SymlinkReference:
        return "invalid", None, [diagnostic("adapter_symlink", "Adapter must be a regular file within the policy snapshot")]
    except (OSError, ValueError) as error:
        return "unavailable", None, [diagnostic("adapter_unavailable", str(error))]
    if raw is None:
        return "missing", None, []
    try:
        import jsonschema
        import pathspec  # noqa: F401 - ensure the runtime has matching glob support

        adapter = yaml_document(raw)
    except ImportError as error:
        return "unavailable", None, [diagnostic("resolver_dependency_unavailable", str(error))]
    except (ValueError, Exception) as error:
        return "invalid", None, [diagnostic("yaml_invalid", str(error))]
    if isinstance(adapter, dict) and isinstance(adapter.get("schema_version"), int) and adapter["schema_version"] != 1:
        return "incompatible", None, [diagnostic("version_incompatible", f"Unsupported schema_version: {adapter['schema_version']}")]
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(adapter), key=lambda error: str(error.path))
    if errors:
        return "invalid", None, [diagnostic("schema_invalid", error.message, path="/".join(map(str, error.path))) for error in errors]

    problems: list[dict[str, Any]] = []
    seen: set[str] = set()
    collections = [adapter["modules"], adapter.get("documentation", []), adapter.get("rules", []), adapter.get("verification", []), adapter.get("extensions", {}).get("skills", [])]
    for items in collections:
        for item in items:
            if item["id"] in seen:
                problems.append(diagnostic("duplicate_id", f"Duplicate ID: {item['id']}", id=item["id"]))
            seen.add(item["id"])

    modules = {item["id"] for item in adapter["modules"]}
    docs = {item["id"] for item in adapter.get("documentation", [])}
    rules = {item["id"] for item in adapter.get("rules", [])}
    for module in adapter["modules"]:
        for root in module["roots"]:
            try:
                safe_path(root)
                if snapshot.has_symlink(root):
                    problems.append(diagnostic("module_root_symlink", f"Module root contains a symlink: {root}", id=module["id"], root=root, source=snapshot.source))
            except ValueError as error:
                problems.append(diagnostic("unsafe_path", str(error), id=module["id"]))
            except OSError as error:
                problems.append(diagnostic("module_root_unavailable", str(error), id=module["id"], root=root))
    for item in adapter.get("documentation", []):
        validate_reference_path(snapshot, item["path"], item["id"], problems, file_only=True)
    for item in adapter.get("rules", []):
        for ref in item.get("references", []):
            if ref not in docs:
                problems.append(diagnostic("unknown_reference", f"Unknown document: {ref}", id=item["id"]))
        for ref in item.get("conflicts_with", []):
            if ref not in rules or ref == item["id"]:
                problems.append(diagnostic("unknown_reference", f"Unknown or self-conflicting rule: {ref}", id=item["id"]))
    for item in adapter.get("verification", []):
        for path in item["paths"]:
            validate_reference_path(snapshot, path, item["id"], problems)
    for item in adapter.get("extensions", {}).get("skills", []):
        validate_reference_path(snapshot, item["path"], item["id"], problems, file_only=True)
        if not item["path"].endswith("/SKILL.md"):
            problems.append(diagnostic("invalid_skill_path", "Skill path must end in /SKILL.md", id=item["id"]))
    for collection in (adapter.get("rules", []), adapter.get("verification", []), adapter.get("extensions", {}).get("skills", [])):
        for item in collection:
            for module_id in item["scope"]["modules"]:
                if module_id not in modules:
                    problems.append(diagnostic("unknown_reference", f"Unknown module: {module_id}", id=item["id"]))
            for pattern in item["scope"].get("paths", []):
                validate_glob(pattern, item["id"], problems)
    for pattern in adapter.get("coverage", {}).get("specialized_paths", []):
        validate_glob(pattern, "coverage", problems)
    if any(item["code"] in {"reference_unavailable", "module_root_unavailable"} for item in problems):
        return "unavailable", None, problems
    return ("invalid", None, problems) if problems else ("valid", adapter, [])


def validate_reference_path(snapshot: Snapshot, path: str, item_id: str, problems: list[dict[str, Any]], *, file_only: bool = False) -> None:
    try:
        safe_path(path)
        exists = snapshot.read(path) is not None if file_only else snapshot.is_file(path) or snapshot.is_dir(path)
        if not exists:
            problems.append(diagnostic("missing_path", f"Missing or non-regular path: {path}", id=item_id))
    except ValueError as error:
        problems.append(diagnostic("unsafe_path", str(error), id=item_id))
    except OSError as error:
        problems.append(diagnostic("reference_unavailable", str(error), id=item_id, path=path))


def changed_files(repo: Path, base_sha: str, head_sha: str | None) -> list[dict[str, str]]:
    args = ["diff", "--no-ext-diff", "--no-textconv", "--name-status", "-z", "-M", base_sha]
    if head_sha is not None:
        args.append(head_sha)
    parts = git(repo, *args).split(b"\0")
    changes: list[dict[str, str]] = []
    index = 0
    while index < len(parts) and parts[index]:
        status = parts[index].decode()
        index += 1
        old = parts[index].decode("utf-8", "surrogateescape")
        index += 1
        if status.startswith(("R", "C")):
            new = parts[index].decode("utf-8", "surrogateescape")
            index += 1
            changes.append({"status": "rename" if status.startswith("R") else "copy", "old_path": old, "new_path": new})
        elif status == "D":
            changes.append({"status": "delete", "old_path": old})
        else:
            changes.append({"status": "add" if status == "A" else "modify", "new_path": old})
    if head_sha is None:
        for raw in git(repo, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
            if raw:
                changes.append({"status": "add", "new_path": raw.decode("utf-8", "surrogateescape")})
    return changes


def instructions(snapshot: Snapshot, path: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    parents = ["."]
    parent = PurePosixPath(path).parent
    if str(parent) != ".":
        parents.extend(str(PurePosixPath(*parent.parts[:count])) for count in range(1, len(parent.parts) + 1))
    found: list[dict[str, Any]] = []
    problems: list[dict[str, Any]] = []
    for directory in parents:
        for name in ("AGENTS.override.md", "AGENTS.md"):
            candidate = name if directory == "." else f"{directory}/{name}"
            try:
                if snapshot.sha is not None and snapshot.has_symlink(candidate):
                    problems.append(diagnostic("instruction_unavailable", f"Symlink instruction cannot be trusted: {candidate}", path=path))
                    break
                raw = snapshot.read(candidate)
            except (OSError, ValueError) as error:
                problems.append(diagnostic("instruction_unavailable", str(error), path=path, instruction=candidate))
                break
            if raw is not None:
                source = f"{snapshot.source}:{candidate}" if snapshot.source == "project_directory" else snapshot.source
                found.append({"path": candidate, "source": source, "sha256": hashlib.sha256(raw).hexdigest(), "empty": not bool(raw.strip())})
                break
    return found, problems


def applies(item: dict[str, Any], modules: list[str], path: str) -> bool:
    if not set(item["scope"]["modules"]).intersection(modules):
        return False
    patterns = item["scope"].get("paths")
    if patterns is None:
        return True
    import pathspec

    return pathspec.PathSpec.from_lines("gitwildmatch", patterns).match_file(path)


def root_matches(root: str, path: str) -> bool:
    return root == "." or path == root or path.startswith(root + "/")


def resolve(repo: Path, base_ref: str, policy_ref: str | None, head_ref: str | None, *, project_policy: bool = False) -> dict[str, Any]:
    if project_policy and (policy_ref is None or head_ref is None):
        raise ValueError("--project-policy requires --policy-ref and --head-ref")
    repo = repo.resolve()
    actual_root = Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    if actual_root != repo:
        raise ValueError(f"--repo must name the Git root: {actual_root}")
    if policy_ref is None or project_policy:
        try:
            reader = SecureWorktreeReader(repo)
        except OSError as error:
            return _resolve(repo, base_ref, policy_ref, head_ref, error, project_policy=project_policy)
        with reader:
            return _resolve(repo, base_ref, policy_ref, head_ref, reader, project_policy=project_policy)
    return _resolve(repo, base_ref, policy_ref, head_ref, None)


def _resolve(repo: Path, base_ref: str, policy_ref: str | None, head_ref: str | None, worktree: SecureWorktreeReader | OSError | None, *, project_policy: bool = False) -> dict[str, Any]:
    base_sha = commit_sha(repo, base_ref)
    head_sha = commit_sha(repo, head_ref) if head_ref is not None else None
    changes = changed_files(repo, base_sha, head_sha)
    paths = sorted({path for change in changes for key, path in change.items() if key.endswith("_path")})
    for path in paths:
        safe_path(path)
    policy_sha = None
    diagnostics: list[dict[str, Any]] = []
    if policy_ref is not None:
        try:
            policy_sha = commit_sha(repo, policy_ref)
        except OSError as error:
            diagnostics.append(diagnostic("policy_snapshot_unavailable", str(error)))
    code_snapshot = Snapshot(repo, head_sha, worktree)
    if policy_ref is not None and policy_sha is None:
        status, adapter = "unavailable", None
        policy_snapshot = None
    else:
        policy_snapshot = Snapshot(repo, None if project_policy else policy_sha, worktree, source="project_directory" if project_policy else None)
        status, adapter, errors = validate_adapter(policy_snapshot)
        diagnostics.extend(errors)
    resolved: dict[str, Any] = {
        "execution_mode": "project_aware" if status == "valid" else "generic",
        "policy_status": status,
        "policy_snapshot": {"sha": None if project_policy else policy_sha, "source": policy_snapshot.source if policy_snapshot else "unavailable"},
        "code_snapshot": {"base_sha": base_sha, "head_sha": head_sha, "source": code_snapshot.source},
        "changes": changes,
        "paths": {},
        "conflicts": [],
        "diagnostics": diagnostics,
        "adapter_change": {"changed": False, "candidate_status": None},
        "policy": None,
    }
    if adapter is not None and policy_snapshot is not None:
        resolved["policy"] = {
            "project": adapter["project"],
            "coverage_requirements": {
                "specialized_paths": adapter.get("coverage", {}).get("specialized_paths", []),
                "source": f"{policy_snapshot.source}:{ADAPTER}" if "coverage" in adapter else None,
            },
            "rules": {
                item["id"]: {**item, "source": f"{policy_snapshot.source}:{ADAPTER}"}
                for item in adapter.get("rules", [])
            },
            "documentation": {
                item["id"]: {
                    **item,
                    "source": f"{policy_snapshot.source}:{item['path']}",
                    "sha256": hashlib.sha256(policy_snapshot.read(item["path"]) or b"").hexdigest(),
                }
                for item in adapter.get("documentation", [])
            },
            "verification": {item["id"]: item for item in adapter.get("verification", [])},
            "skills": {
                item["id"]: {
                    **item,
                    "source": f"{policy_snapshot.source}:{item['path']}",
                    "sha256": hashlib.sha256(policy_snapshot.read(item["path"]) or b"").hexdigest(),
                }
                for item in adapter.get("extensions", {}).get("skills", [])
            },
        }
    for path in paths:
        matching_modules: list[str] = []
        matching_rules: list[str] = []
        matching_verification: list[str] = []
        matching_skills: list[str] = []
        if adapter is not None:
            for module in adapter["modules"]:
                if any(root_matches(root, path) for root in module["roots"]):
                    matching_modules.append(module["id"])
            matching_rules = [rule["id"] for rule in adapter.get("rules", []) if applies(rule, matching_modules, path)]
            matching_verification = [item["id"] for item in adapter.get("verification", []) if applies(item, matching_modules, path)]
            matching_skills = [item["id"] for item in adapter.get("extensions", {}).get("skills", []) if applies(item, matching_modules, path)]
        selected_instructions, instruction_problems = instructions(policy_snapshot, path) if policy_snapshot else ([], [])
        for problem in instruction_problems:
            if problem not in resolved["diagnostics"]:
                resolved["diagnostics"].append(problem)
        resolved["paths"][path] = {
            "code_source": base_sha if any(change.get("old_path") == path for change in changes) and not any(change.get("new_path") == path for change in changes) else code_snapshot.source,
            "modules": matching_modules,
            "rules": matching_rules,
            "verification": matching_verification,
            "skills": matching_skills,
            "instructions": selected_instructions,
        }
    if adapter is not None:
        rule_by_id = {rule["id"]: rule for rule in adapter.get("rules", [])}
        seen_conflicts: set[tuple[str, str, str]] = set()
        for path, selection in resolved["paths"].items():
            active = set(selection["rules"])
            for rule_id in active:
                for other_id in rule_by_id[rule_id].get("conflicts_with", []):
                    if other_id not in active:
                        continue
                    first, second = sorted((rule_id, other_id))
                    key = (path, first, second)
                    if key in seen_conflicts:
                        continue
                    seen_conflicts.add(key)
                    resolved["conflicts"].append({
                        "rule_ids": [first, second],
                        "path": path,
                        "sources": [f"{policy_snapshot.source}:{ADAPTER}#{first}", f"{policy_snapshot.source}:{ADAPTER}#{second}"],
                        "scopes": [rule_by_id[first]["scope"], rule_by_id[second]["scope"]],
                        "reason": "declared_incompatible",
                        "mandatory": any(rule_by_id[item]["classification"] != "recommendation" for item in (first, second)),
                    })
    adapter_changed = any(ADAPTER in (change.get("old_path"), change.get("new_path")) for change in changes)
    if adapter_changed:
        candidate_status, _, candidate_diagnostics = validate_adapter(code_snapshot)
        resolved["adapter_change"] = {"changed": True, "candidate_status": candidate_status, "diagnostics": candidate_diagnostics, "source": code_snapshot.source}
    code_root_symlinks: list[str] = []
    if adapter is not None and head_sha is not None:
        for module in adapter["modules"]:
            for root in module["roots"]:
                if code_snapshot.has_symlink(root):
                    code_root_symlinks.append(root)
                    resolved["diagnostics"].append(diagnostic("code_module_root_symlink", f"Code Snapshot module root contains a symlink: {root}", id=module["id"], root=root, source=code_snapshot.source))
    specialized_required_paths: list[str] = []
    specialized_gaps: list[str] = []
    if adapter is not None:
        patterns = adapter.get("coverage", {}).get("specialized_paths", [])
        if patterns:
            import pathspec

            required = pathspec.PathSpec.from_lines("gitwildmatch", patterns)
            for path in paths:
                if required.match_file(path):
                    specialized_required_paths.append(path)
                    if not any(root != "." and root_matches(root, path) for module in adapter["modules"] for root in module["roots"]):
                        specialized_gaps.append(path)
    unmapped = [path for path, item in resolved["paths"].items() if adapter is not None and not item["modules"] and path != ADAPTER and not path.endswith(("AGENTS.md", "AGENTS.override.md"))]
    mandatory_conflict = any(item["mandatory"] for item in resolved["conflicts"])
    unconfirmed = status in {"invalid", "unavailable", "incompatible"} or bool(unmapped) or bool(specialized_gaps) or bool(code_root_symlinks) or mandatory_conflict or any(item["code"] == "instruction_unavailable" for item in resolved["diagnostics"])
    resolved["coverage"] = {
        "global_checks": "preserved",
        "project_policy": "not_applicable" if status == "missing" else ("confirmed" if status == "valid" and not unconfirmed else "unconfirmed"),
        "required_checks": "not_applicable" if status == "missing" else ("confirmed" if not unconfirmed else "unconfirmed"),
        "unmapped_paths": unmapped,
        "specialized_required_paths": specialized_required_paths,
        "specialized_gaps": specialized_gaps,
        "code_root_symlinks": code_root_symlinks,
        "pass_allowed": not unconfirmed,
    }
    if project_policy:
        resolved["policy_snapshot"]["anchor_sha"] = policy_sha
        if policy_snapshot is not None:
            resolved["policy_snapshot"]["project_policy"] = policy_snapshot.project_manifest()
            try:
                policy_snapshot.verify_project_reads()
            except (OSError, ValueError) as error:
                resolved["diagnostics"].append(diagnostic("project_policy_changed", str(error)))
                resolved["coverage"].update(project_policy="unconfirmed", required_checks="unconfirmed", pass_allowed=False)
    return resolved


def read_worktree(repo: Path, path: str, expected_sha256: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("--expected-sha256 must be a lowercase SHA-256 digest")
    safe_path(path)
    repo = repo.resolve()
    actual_root = Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    if actual_root != repo:
        raise ValueError(f"--repo must name the Git root: {actual_root}")
    with SecureWorktreeReader(repo) as reader:
        raw = reader.read(path)
    if raw is None:
        raise WorktreeReadUnavailable(f"Selected worktree policy file is missing: {path}")
    actual_sha256 = hashlib.sha256(raw).hexdigest()
    if actual_sha256 != expected_sha256:
        raise WorktreeReadUnavailable(f"Selected worktree policy file changed since resolution: {path}")
    return {"status": "ready", "path": path, "sha256": actual_sha256, "content": raw.decode("utf-8")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    command = subparsers.add_parser("resolve", help="Resolve a bounded Git diff against one policy snapshot")
    command.add_argument("--repo", type=Path, required=True)
    command.add_argument("--base-ref", required=True)
    mode = command.add_mutually_exclusive_group(required=True)
    mode.add_argument("--worktree", action="store_true", help="Use the local checkout for policy and code")
    mode.add_argument("--policy-ref", help="Trusted target commit for MR policy")
    command.add_argument("--head-ref", help="Reviewed head commit; required with --policy-ref")
    command.add_argument("--project-policy", action="store_true", help="Use local project policy with immutable MR code and a target revision anchor")
    read_command = subparsers.add_parser("read", help="Read one selected local policy file through the secure worktree reader")
    read_command.add_argument("--repo", type=Path, required=True)
    read_command.add_argument("--path", required=True)
    read_command.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    if args.command == "read":
        try:
            print(json.dumps(read_worktree(args.repo, args.path, args.expected_sha256), ensure_ascii=False))
        except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired) as error:
            print(json.dumps({"status": "unavailable", "diagnostics": [diagnostic("worktree_read_unavailable", str(error), path=args.path)]}))
        return 0
    if args.project_policy and (not args.policy_ref or not args.head_ref):
        parser.error("--project-policy requires --policy-ref and --head-ref")
    if args.policy_ref and not args.head_ref:
        parser.error("--head-ref is required with --policy-ref")
    if args.worktree and args.head_ref:
        parser.error("--head-ref cannot be used with --worktree")
    try:
        result = resolve(args.repo, args.base_ref, args.policy_ref, args.head_ref, project_policy=args.project_policy)
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"error": str(error), "code": "execution_unavailable"}), file=sys.stdout)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
