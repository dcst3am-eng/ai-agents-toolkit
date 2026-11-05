"""Canonical note encoding and integrity checks, tolerant of body whitespace."""

import base64
import hashlib
import json
import re

from .model import ReviewState, StateError
from .validation import MAX_PAYLOAD_BYTES, canonical_bytes, validate_state


MARKER = "UER-STATE/v1"
NOTE_PREFIX = "Review state saved.\n\n<!--\n"
NOTE_SUFFIX = "\n-->"
HEADER = re.compile(r"(?:^|\n)\s*UER-STATE/v(?P<version>\d+)\s+sha256:(?P<digest>[0-9a-f]{64})\s*\n\s*(?P<payload>[A-Za-z0-9_-]+)\s*(?:\n|$)")


def encode_note(state: ReviewState) -> str:
    payload = canonical_bytes(state.value)
    digest = hashlib.sha256(payload).hexdigest()
    token = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    return f"{MARKER} sha256:{digest}\n{token}\n"


def decode_note(body: str) -> ReviewState | None:
    if "UER-STATE/v" not in body:
        return None
    normalized = body.replace("\r\n", "\n").strip()
    if normalized.startswith(NOTE_PREFIX) and normalized.endswith(NOTE_SUFFIX):
        normalized = normalized[len(NOTE_PREFIX):-len(NOTE_SUFFIX)].strip()
    match = HEADER.fullmatch(normalized)
    if not match:
        raise StateError("malformed state note")
    if match["version"] != "1":
        raise StateError("unsupported schema version")
    token = match["payload"]
    if len(token) > (MAX_PAYLOAD_BYTES * 4 // 3 + 8):
        raise StateError("state payload exceeds size limit")
    try:
        payload = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
        if hashlib.sha256(payload).hexdigest() != match["digest"]:
            raise StateError("state checksum mismatch")
        value = json.loads(payload)
    except (ValueError, UnicodeDecodeError) as exc:
        raise StateError(f"invalid state payload: {exc}") from exc
    state = validate_state(value)
    if canonical_bytes(state.value) != payload:
        raise StateError("state payload is not canonical")
    return state
