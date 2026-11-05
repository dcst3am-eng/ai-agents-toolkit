"""Frozen project-directory policy identity, distinct from immutable Git code."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess

from .model import StateError


_HEX = re.compile(r"^[0-9a-f]{64}$")


def project_policy_digest(files: list[dict]) -> str:
    """Hash the canonical file manifest; the machine-local root is not identity."""
    try:
        raw = json.dumps(files, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()
    except (TypeError, ValueError, UnicodeError) as exc:
        raise StateError("project policy manifest cannot be encoded") from exc


def validate_project_policy(value: dict) -> dict:
    """Validate historical manifests without reading a possibly changed filesystem."""
    if (not isinstance(value, dict) or set(value) != {"source", "root", "digest", "files"} or
            value.get("source") != "project_directory"):
        raise StateError("invalid project policy manifest")
    root, digest, files = value["root"], value["digest"], value["files"]
    if (not isinstance(root, str) or not root.startswith("/") or str(Path(root)) != root or
            ".." in Path(root).parts or any(ord(char) < 32 for char in root)):
        raise StateError("project policy root must be a canonical absolute Git root")
    if not isinstance(digest, str) or not _HEX.fullmatch(digest):
        raise StateError("invalid project policy digest")
    if not isinstance(files, list) or not files:
        raise StateError("project policy files must be a nonempty manifest")
    paths = []
    for item in files:
        if not isinstance(item, dict) or set(item) != {"path", "sha256"}:
            raise StateError("invalid project policy file")
        path, sha = item["path"], item["sha256"]
        if (not isinstance(path, str) or not path or path == "." or path.startswith("/") or
                str(PurePosixPath(path)) != path or ".." in PurePosixPath(path).parts or
                "\\" in path or any(ord(char) < 32 for char in path)):
            raise StateError("project policy file must be canonical and repository-relative")
        if sha is not None and (not isinstance(sha, str) or not _HEX.fullmatch(sha)):
            raise StateError("invalid project policy file digest")
        paths.append(path)
    if paths != sorted(set(paths)):
        raise StateError("project policy files must be sorted and unique")
    if project_policy_digest(files) != digest:
        raise StateError("project policy digest differs from manifest")
    return value


def verify_project_policy(value: dict) -> None:
    """Fail closed on root, presence, content or symlink drift before an effect."""
    validate_project_policy(value)
    # Lazy to keep adapter_policy's resolver imports independent of state loading.
    from scripts.adapter_policy import SecureWorktreeReader

    root = Path(value["root"])
    try:
        if root.resolve(strict=True) != root:
            raise StateError("project policy root contains a symlink")
        result = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],
                                check=True, capture_output=True, text=True, timeout=10)
        if result.stdout.rstrip("\n") != str(root):
            raise StateError("project policy root differs from Git root")
        with SecureWorktreeReader(root) as reader:
            for item in value["files"]:
                raw = reader.read(item["path"])
                actual = hashlib.sha256(raw).hexdigest() if raw is not None else None
                if actual != item["sha256"]:
                    raise StateError("project policy changed; re-resolve and re-review: " + item["path"])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise StateError("project policy unavailable or changed; re-resolve and re-review: " + str(exc)) from exc
