"""Read-only two-commit Git tree comparisons for incremental review."""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ChangedFile:
    status: str
    old_path: str
    new_path: str
    old_lines: tuple[tuple[int, int], ...] = ()
    new_lines: tuple[tuple[int, int], ...] = ()


class GitReader:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _run(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(["git", "-c", f"safe.directory={self.root.resolve()}", "--no-pager", *args], cwd=self.root,
                              capture_output=True, check=False)

    def has_commit(self, sha: str) -> bool:
        return self._run("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0

    def is_ancestor(self, old: str, new: str) -> bool:
        return self._run("merge-base", "--is-ancestor", old, new).returncode == 0

    def blob_oid(self, sha: str, path: str) -> str | None:
        if not path or path.startswith("/") or ".." in path.split("/"):
            return None
        result = self._run("rev-parse", "--verify", f"{sha}:{path}")
        return result.stdout.decode().strip() if result.returncode == 0 else None

    def diff(self, old: str, new: str) -> tuple[ChangedFile, ...]:
        """Compare exact trees with two SHA arguments; never use MR three-dot semantics."""
        result = self._run("diff", "--no-ext-diff", "--find-renames", "--name-status", "-z", old, new, "--")
        if result.returncode:
            raise ValueError(result.stderr.decode(errors="replace").strip() or "git diff failed")
        tokens = result.stdout.decode("utf-8", errors="surrogateescape").split("\0")
        if tokens and tokens[-1] == "":
            tokens.pop()
        changes = []
        index = 0
        while index < len(tokens):
            status = tokens[index]
            index += 1
            kind = status[0]
            if kind in {"R", "C"}:
                old_path, new_path = tokens[index:index + 2]
                index += 2
            else:
                path = tokens[index]
                index += 1
                old_path = "" if kind == "A" else path
                new_path = "" if kind == "D" else path
            paths = tuple(path for path in {old_path, new_path} if path)
            patch = self._run("diff", "--no-ext-diff", "--find-renames", "--unified=0", old, new, "--", *paths)
            if patch.returncode:
                raise ValueError(patch.stderr.decode(errors="replace").strip() or "git patch diff failed")
            hunks = tuple(re.finditer(rb"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", patch.stdout, re.MULTILINE))
            old_lines = tuple((int(match.group(1)), int(match.group(2) or 1)) for match in hunks)
            new_lines = tuple((int(match.group(3)), int(match.group(4) or 1)) for match in hunks)
            changes.append(ChangedFile(kind, old_path, new_path, old_lines, new_lines))
        return tuple(changes)

    def diff_size(self, old: str, new: str) -> tuple[int, bool]:
        """Return changed text lines and whether an opaque binary delta exists."""
        result = self._run("diff", "--no-ext-diff", "--numstat", "-z", old, new, "--")
        if result.returncode:
            raise ValueError(result.stderr.decode(errors="replace").strip() or "git numstat failed")
        total = 0
        binary = False
        for token in result.stdout.split(b"\0"):
            parts = token.split(b"\t", 2)
            if len(parts) != 3:
                continue
            if parts[0] == parts[1] == b"-":
                binary = True
            elif parts[0].isdigit() and parts[1].isdigit():
                total += int(parts[0]) + int(parts[1])
        return total, binary
