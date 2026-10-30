#!/usr/bin/env python3
"""Offline operator utility. Never run in the independent reviewer session."""

import argparse
import hashlib
import hmac
import json
import os
import stat
import sys
from pathlib import Path

COMPONENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(COMPONENT))
sys.path.insert(0, str(COMPONENT / "src"))

from uer_hybrid.policy import PolicyAuthority, VALIDATOR  # noqa: E402
from uer_state.validation import canonical_bytes  # noqa: E402


def private_bytes(path: Path) -> bytes:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
            stat.S_IMODE(info.st_mode) & 0o077):
        raise ValueError("policy and key must be private operator-owned files")
    return path.read_bytes()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    policy = json.loads(private_bytes(args.policy))
    errors = list(VALIDATOR.iter_errors(policy))
    if errors:
        raise ValueError("invalid Hybrid Policy v1: " + errors[0].message)
    key = private_bytes(args.key)
    authority = PolicyAuthority(key)
    signature = hmac.new(key, canonical_bytes(policy), hashlib.sha256).hexdigest()
    envelope = {"policy": policy, "signature": signature}
    authority.verify(envelope)
    parent = args.output.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid() or
            stat.S_IMODE(parent.st_mode) & 0o077):
        raise ValueError("output directory must be private and operator-owned")
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as output:
        output.write(canonical_bytes(envelope) + b"\n")
        output.flush()
        os.fsync(output.fileno())


if __name__ == "__main__":
    main()
