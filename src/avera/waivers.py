"""`avera-waivers.json` — a person confirms that a test was removed on purpose.

A waiver covers one thing only: a test that passed in the baseline and is absent
from the current run. It never covers a failure, a skip or an empty run, it names
one exact test (no patterns), and it has no effect without a reason and a name.

``approved_by`` is what the file says, not proof of who wrote it: whoever can
change the file can confirm a removal. Protect it with code owners.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

SCHEMA_VERSION = "avera.waivers.v0"
DEFAULT_FILE = "avera-waivers.json"
_FIELDS = ("test", "reason", "approved_by")


class WaiverError(ValueError):
    """The waivers file is missing or malformed."""


@dataclass(frozen=True)
class Waiver:
    test: str
    reason: str
    approved_by: str

    @property
    def complete(self) -> bool:
        return bool(self.reason and self.approved_by)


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
        if not isinstance(item, dict) or set(item) != set(_FIELDS):
            raise WaiverError(f"entry {number} must have exactly these fields: {', '.join(_FIELDS)}")
        if not all(isinstance(item[name], str) for name in _FIELDS):
            raise WaiverError(f"entry {number}: every field must be a string")
        test = item["test"]
        if not test.strip():
            raise WaiverError(f"entry {number}: test must not be empty")
        if test in seen:
            raise WaiverError(f"entry {number}: {test!r} is listed twice")
        seen.add(test)
        waivers.append(Waiver(test, _one_line(item["reason"]), _one_line(item["approved_by"])))
    return waivers


def write_waivers(path: str | Path, waivers: Iterable[Waiver]) -> None:
    data = {"schema_version": SCHEMA_VERSION, "removed_tests": [asdict(w) for w in waivers]}
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _one_line(text: str) -> str:
    """Free text ends up in CI logs, where a new line could pass for AVERA's output."""

    return " ".join("".join(char if char.isprintable() else " " for char in text).split())
