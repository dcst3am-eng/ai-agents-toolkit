#!/usr/bin/env python3
"""Read-only structural preflight for an explicitly authorized commit.

Usage: python3 preflight.py --message /absolute/path/to/commit-message.txt [--branch BRANCH]
Do not mistake a PASS for user approval, semantic review, or a secret scan.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys

BRANCH_PATTERN = re.compile(r"^iss_([1-9][0-9]*)$")
FOOTER_PATTERN = re.compile(r"^refs #([1-9][0-9]*) BUGID: ([1-9][0-9]*)$")


def git(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", *args], check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )


def parse_message(text: str, task_id: str | None) -> list[str]:
    errors: list[str] = []
    lines = text.replace("\r\n", "\n").rstrip("\n").split("\n")
    if not lines or not lines[0].strip():
        return ["Commit subject is empty"]
    if len(lines[0]) > 100:
        errors.append("Subject exceeds 100 characters")
    if lines[0].strip() != lines[0]:
        errors.append("Subject has leading or trailing whitespace")
    if len(lines) > 1 and lines[1] != "":
        errors.append("A blank line must separate the subject from the body/footer")
    if task_id is None:
        return errors

    if len(lines) < 3 or lines[-2] != "":
        errors.append("Footer must be separated by one or more blank lines")
    match = FOOTER_PATTERN.fullmatch(lines[-1]) if lines else None
    if match is None:
        errors.append("Final line must be: refs #<task_id> BUGID: <task_id>")
    elif match.group(1) != task_id or match.group(2) != task_id:
        errors.append(f"Footer IDs must both match the task branch ID {task_id}")
    other_footers = [line for line in lines[:-1] if FOOTER_PATTERN.fullmatch(line)]
    if other_footers:
        errors.append("Duplicate task footer found")
    return errors


def run(message: Path, target_branch: str | None = None) -> int:
    errors: list[str] = []
    repo = git("rev-parse", "--show-toplevel")
    if repo.returncode != 0:
        print("FAIL: not inside a Git repository", file=sys.stderr)
        return 1

    branch_result = git("symbolic-ref", "--quiet", "HEAD")
    branch_ref = branch_result.stdout.decode("utf-8", "replace").rstrip("\n")
    branch = branch_ref.removeprefix("refs/heads/")
    task_id = None
    if branch_result.returncode != 0 or branch == branch_ref:
        errors.append("No checked-out branch (detached HEAD or branch lookup failed)")
    elif target_branch is not None:
        if branch != target_branch:
            errors.append(f"Expected branch {target_branch}, currently on {branch}")
    else:
        match = BRANCH_PATTERN.fullmatch(branch)
        if match is None:
            errors.append(f"Not on required issue branch (current: {branch})")
        else:
            task_id = match.group(1)

    if not message.is_file():
        errors.append(f"Commit message file does not exist: {message}")
    elif task_id is not None or target_branch is not None:
        try:
            errors.extend(parse_message(message.read_text(encoding="utf-8-sig"), task_id))
        except (OSError, UnicodeError) as error:
            errors.append(f"Cannot read commit message: {error}")

    staged = git("diff", "--cached", "--name-only", "-z")
    if staged.returncode != 0 or not staged.stdout:
        errors.append("No staged changes or failed to inspect index")

    conflicts = git("ls-files", "-u", "-z")
    if conflicts.returncode != 0 or conflicts.stdout:
        errors.append("Unmerged paths are present or cannot be checked")

    whitespace = git("diff", "--cached", "--check")
    if whitespace.returncode != 0:
        errors.append("Staged diff check failed (whitespace/errors): "
                      + whitespace.stdout.decode("utf-8", "replace").strip())

    if errors:
        for error in errors:
            print(f"FAIL: {error}", file=sys.stderr)
        return 1

    print(f"PASS: branch={branch} task={task_id or 'none'} staged_paths={len(staged.stdout.split(bytes([0]))) - 1}")
    print("NOTE: semantic accuracy, staged-file ownership, secrets and approval require manual review")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--message", type=Path, required=True)
    parser.add_argument("--branch", help="Exact confirmed target branch for a commit without a Redmine task")
    args = parser.parse_args()
    return run(args.message, args.branch)


if __name__ == "__main__":
    raise SystemExit(main())
