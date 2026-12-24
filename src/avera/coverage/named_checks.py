"""Reconcile the checks a requirement names with the results of the current run.

A requirement can name the checks that verify it (``next_checks``). This module
states, per affected requirement, which of them have no conclusive result, and
drops already-passed checks from the recommendations.

It is report-only: verdict, risk, confidence and gate inputs are not touched.
Matching is by exact check id, so a free-text entry never matches a test id and
is always reported as having no result.
"""

from __future__ import annotations

import re
from typing import Any

from avera.compare.baseline_comparator import (
    PASS_STATUSES,
    SKIP_STATUSES,
    ComparisonResult,
)


def attach_named_check_evidence(report: dict[str, Any], comparison: ComparisonResult) -> None:
    """Set ``missing_named_checks`` and refresh ``recommended_next_checks`` in place."""

    current = {test.test_id: test.current_status for test in comparison.tests}
    missing: list[dict[str, Any]] = []
    recommended: set[str] = set()

    for requirement in report.get("affected_requirements") or []:
        for check in _named_checks(requirement.get("next_checks") or requirement.get("next_check")):
            status = current.get(check)
            normalized = None if status is None else str(status).strip().lower()
            if normalized not in PASS_STATUSES:
                recommended.add(check)
            if normalized is None or normalized in SKIP_STATUSES:
                missing.append(
                    {
                        "requirement_id": requirement.get("id"),
                        "check": check,
                        "current_status": status,
                    }
                )

    report["missing_named_checks"] = missing
    report["recommended_next_checks"] = sorted(recommended)


def _named_checks(raw: Any) -> list[str]:
    """Split a ``next_checks`` value; the domain catalogues separate ids by comma."""

    entries = raw if isinstance(raw, list | tuple | set) else [raw or ""]
    names = (name.strip() for entry in entries for name in re.split(r"[;|,]", str(entry)))
    return sorted({name for name in names if name})
