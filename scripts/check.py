#!/usr/bin/env python3
"""Run owned test suites in separate processes; use the Docker checks image."""

import argparse
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
GROUPS = {
    "toolkit": (ROOT / "tests", ()),
    "uer": (ROOT / "components/uer/tests", (ROOT / "components/uer/src", ROOT / "components/uer")),
    "git-change-management": (ROOT / "components/git-change-management/tests", ()),
    "redmine-task-management": (ROOT / "components/redmine-task-management/tests", ()),
    "engineering-workflow": (ROOT / "components/engineering-workflow/tests", ()),
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", nargs="?", default="all", choices=("all", *GROUPS))
    args = parser.parse_args()
    selected = GROUPS if args.component == "all" else (args.component,)
    failed = False
    for name in selected:
        tests, imports = GROUPS[name]
        print(f"Checking {name}", flush=True)
        if not tests.is_dir() or not any(tests.glob("test_*.py")):
            print(f"Missing test suite: {tests}", file=sys.stderr)
            failed = True
            continue
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = os.pathsep.join((*map(str, imports), env.get("PYTHONPATH", "")))
        result = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", str(tests), "-v"],
            cwd=ROOT, env=env, check=False,
        )
        failed |= result.returncode != 0
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
