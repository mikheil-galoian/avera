"""`avera-waivers.json` — a person confirms that a test was removed on purpose.

A waiver covers one thing only: a test that passed in the baseline and is absent
from the current run. It never covers a failure, a skip or an empty run, it names
one exact test (no patterns), and it has no effect without a reason and a name.

``approved_by`` is what the file says, not proof of who wrote it. With a key in
``AVERA_WAIVER_KEY`` an entry counts only if it carries an HMAC-SHA256 signature
made with that key, so changing the file is not enough to confirm a removal. The
signature proves knowledge of the key, not the identity of a person.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

SCHEMA_VERSION = "avera.waivers.v0"
DEFAULT_FILE = "avera-waivers.json"
KEY_ENV = "AVERA_WAIVER_KEY"
MIN_KEY_LENGTH = 32
_FIELDS = ("test", "reason", "approved_by")
_SIGNATURE_PREFIX = "hmac-sha256:"


class WaiverError(ValueError):
    """The waivers file is missing or malformed."""


@dataclass(frozen=True)
class Waiver:
    test: str
    reason: str
    approved_by: str
    signature: str = ""

    @property
    def complete(self) -> bool:
        return bool(self.reason and self.approved_by)

    def to_dict(self) -> dict[str, str]:
        data = {name: getattr(self, name) for name in _FIELDS}
        return {**data, "signature": self.signature} if self.signature else data

    def signed(self, key: bytes) -> Waiver:
        return replace(self, signature=self._sign(key))

    def verified(self, key: bytes) -> bool:
        return hmac.compare_digest(self.signature.encode(), self._sign(key).encode())

    def _sign(self, key: bytes) -> str:
        # The schema version keeps a signature from being reused for another purpose.
        message = json.dumps([SCHEMA_VERSION, "removed_test", self.test, self.reason, self.approved_by])
        return _SIGNATURE_PREFIX + hmac.new(key, message.encode(), hashlib.sha256).hexdigest()


def signing_key() -> bytes | None:
    """The key from the environment; None when it is not set or empty."""

    key = os.environ.get(KEY_ENV, "")
    if not key:
        return None
    # Signatures are public in the repository, so a short key could be guessed offline.
    if len(key) < MIN_KEY_LENGTH:
        raise WaiverError(f"{KEY_ENV} must have at least {MIN_KEY_LENGTH} characters")
    return key.encode()


def load_waivers(path: str | Path) -> list[Waiver]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WaiverError(str(exc)) from exc

    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise WaiverError(f"schema_version must be {SCHEMA_VERSION!r}")
    if set(data) != {"schema_version", "removed_tests"} or not isinstance(data["removed_tests"], list):
        raise WaiverError("the file must hold schema_version and a removed_tests list, nothing else")

    waivers: list[Waiver] = []
    seen: set[str] = set()
    for number, item in enumerate(data["removed_tests"], start=1):
        if not isinstance(item, dict) or set(item) - {"signature"} != set(_FIELDS):
            raise WaiverError(
                f"entry {number} must have exactly these fields: {', '.join(_FIELDS)} (and optionally signature)"
            )
        if not all(isinstance(value, str) for value in item.values()):
            raise WaiverError(f"entry {number}: every field must be a string")
        test = item["test"]
        if not test.strip():
            raise WaiverError(f"entry {number}: test must not be empty")
        if test in seen:
            raise WaiverError(f"entry {number}: {test!r} is listed twice")
        seen.add(test)
        waivers.append(
            Waiver(test, _one_line(item["reason"]), _one_line(item["approved_by"]), item.get("signature", ""))
        )
    return waivers


def write_waivers(path: str | Path, waivers: Iterable[Waiver]) -> None:
    data = {"schema_version": SCHEMA_VERSION, "removed_tests": [waiver.to_dict() for waiver in waivers]}
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _one_line(text: str) -> str:
    """Free text ends up in CI logs, where a new line could pass for AVERA's output."""

    return " ".join("".join(char if char.isprintable() else " " for char in text).split())
