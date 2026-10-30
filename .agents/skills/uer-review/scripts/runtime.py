#!/usr/bin/env python3
"""Explicit UER venv preparation and read-only resolver runtime preflight."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


SKILL = Path(__file__).resolve().parents[1]
TOOLKIT = SKILL.parents[2]
REQUIREMENTS = TOOLKIT / "components/uer/requirements.txt"
RESOLVER = SKILL / "scripts" / "adapter_policy.py"
MARKER = ".uer-runtime.json"
PYTHON_VERSION = (3, 12)
IMPORTS = ("yaml", "jsonschema", "pathspec")


def requirements() -> tuple[str, dict[str, str]]:
    raw = REQUIREMENTS.read_bytes()
    pins: dict[str, str] = {}
    for line in raw.decode("utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)", line.strip())
        if match is None:
            raise ValueError(f"Unpinned resolver requirement: {line}")
        pins[match.group(1)] = match.group(2)
    return hashlib.sha256(raw).hexdigest(), pins


def runtime_dir(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute() or path == Path("/"):
        raise ValueError("--runtime-dir must be an absolute directory outside Git root")
    path = Path(os.path.abspath(path))
    for ancestor in (path, *path.parents):
        if (ancestor / ".git").exists():
            raise ValueError(f"Runtime directory must be outside a Git repository: {ancestor}")
    return path


def unavailable(code: str, message: str) -> dict[str, Any]:
    return {
        "execution_mode": "generic",
        "policy_status": "unavailable",
        "coverage": {
            "global_checks": "preserved",
            "project_policy": "unconfirmed",
            "required_checks": "unconfirmed",
            "unmapped_paths": [],
            "pass_allowed": False,
        },
        "diagnostics": [{"code": code, "message": message}],
    }


def read_unavailable(code: str, message: str) -> dict[str, Any]:
    return {"status": "unavailable", "diagnostics": [{"code": code, "message": message}]}


def preflight(path: Path) -> dict[str, Any]:
    marker = path / MARKER
    try:
        if not path.exists():
            return {"status": "unavailable", "code": "runtime_missing", "message": f"Runtime directory is missing: {path}"}
        if not marker.is_file():
            return {"status": "unavailable", "code": "runtime_incompatible", "message": "Runtime marker is missing"}
        expected_hash, pins = requirements()
        metadata = json.loads(marker.read_text(encoding="utf-8"))
        if metadata != {"schema_version": 1, "requirements_sha256": expected_hash, "python_version": "3.12"}:
            return {"status": "unavailable", "code": "runtime_incompatible", "message": "Runtime marker does not match the pinned contract"}
        if sys.version_info[:2] != PYTHON_VERSION or Path(sys.prefix).resolve() != path.resolve():
            return {"status": "unavailable", "code": "runtime_incompatible", "message": "Interpreter is not the expected isolated Python 3.12 venv"}
        for name, expected in pins.items():
            if importlib.metadata.version(name) != expected:
                return {"status": "unavailable", "code": "runtime_incompatible", "message": f"Installed {name} does not match pinned {expected}"}
        for name in IMPORTS:
            importlib.import_module(name)
    except (OSError, ValueError, KeyError, ImportError, importlib.metadata.PackageNotFoundError) as error:
        return {"status": "unavailable", "code": "runtime_incompatible", "message": str(error)}
    return {"status": "ready", "runtime_dir": str(path), "requirements_sha256": expected_hash}


def check_existing(path: Path) -> dict[str, Any]:
    python = path / "bin" / "python"
    if not python.is_file():
        return {"status": "unavailable", "code": "runtime_incompatible", "message": "Existing runtime has no Python interpreter"}
    result = subprocess.run(
        [str(python), "-I", str(Path(__file__).resolve()), "check", "--runtime-dir", str(path)],
        text=True, capture_output=True, check=False, timeout=30,
    )
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        return {"status": "unavailable", "code": "runtime_incompatible", "message": result.stderr.strip() or "Runtime preflight failed"}


def ensure_safe_parent(path: Path) -> None:
    current = path.parent
    while current != current.parent:
        if current.is_symlink() or (current.exists() and not current.is_dir()):
            raise ValueError(f"Conflicting parent path: {current}")
        current = current.parent
    path.parent.mkdir(parents=True, exist_ok=True)


def prepare(path: Path, python: Path) -> dict[str, Any]:
    if not python.is_absolute() or not python.is_file():
        raise ValueError("--python must be an existing absolute Python 3.12 executable")
    if path.is_symlink():
        raise ValueError(f"Runtime target is a symlink; nothing replaced: {path}")
    if path.exists():
        existing = check_existing(path)
        if existing.get("status") == "ready":
            return {"status": "already_ready", "runtime_dir": str(path)}
        raise ValueError(f"Existing runtime is not owned by this contract; nothing replaced: {path}")
    ensure_safe_parent(path)
    version = subprocess.run(
        [str(python), "-I", "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
        text=True, capture_output=True, check=False, timeout=30,
    )
    if version.returncode or version.stdout.strip() != "3.12":
        raise ValueError("Selected interpreter must be Python 3.12")
    expected_hash, _ = requirements()
    with tempfile.TemporaryDirectory(prefix=".uer-runtime-stage-", dir=path.parent) as directory:
        staged = Path(directory) / "venv"
        subprocess.run([str(python), "-m", "venv", str(staged)], check=True, timeout=120)
        subprocess.run(
            [str(staged / "bin/python"), "-I", "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "-r", str(REQUIREMENTS)],
            check=True, timeout=300, stdout=subprocess.DEVNULL,
        )
        (staged / MARKER).write_text(
            json.dumps({"schema_version": 1, "requirements_sha256": expected_hash, "python_version": "3.12"}, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        if check_existing(staged).get("status") != "ready":
            raise RuntimeError("Prepared runtime did not pass preflight")
        if path.exists() or path.is_symlink():
            raise ValueError(f"Runtime target appeared during preparation; nothing replaced: {path}")
        os.rename(staged, path)
    if check_existing(path).get("status") != "ready":
        raise RuntimeError("Moved runtime did not pass preflight; inspect target before retrying")
    return {"status": "prepared", "runtime_dir": str(path), "requirements_sha256": expected_hash}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "check", "resolve", "read"):
        command = commands.add_parser(name)
        command.add_argument("--runtime-dir", required=True)
        if name == "prepare":
            command.add_argument("--python", required=True)
        if name in {"resolve", "read"}:
            command.add_argument("resolver_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        path = runtime_dir(args.runtime_dir)
        if args.command == "prepare":
            print(json.dumps(prepare(path, Path(args.python))))
            return 0
        if args.command == "check":
            result = preflight(path)
            print(json.dumps(result))
            return 0 if result["status"] == "ready" else 2
        state = preflight(path)
        if state["status"] != "ready":
            print(json.dumps(read_unavailable(state["code"], state["message"]) if args.command == "read" else unavailable(state["code"], state["message"])))
            return 0
        resolver_args = args.resolver_args[1:] if args.resolver_args[:1] == ["--"] else args.resolver_args
        result = subprocess.run(
            [sys.executable, "-I", str(RESOLVER), args.command, *resolver_args],
            text=True, capture_output=True, check=False, timeout=60,
        )
        if result.returncode:
            failure = result.stderr.strip() or result.stdout.strip() or "Resolver failed"
            print(json.dumps(read_unavailable("resolver_failed", failure) if args.command == "read" else unavailable("resolver_failed", failure)))
            return 0
        print(result.stdout, end="")
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        if args.command in {"resolve", "read"}:
            print(json.dumps(read_unavailable("runtime_unavailable", str(error)) if args.command == "read" else unavailable("runtime_unavailable", str(error))))
            return 0
        print(f"Runtime preparation/preflight failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
