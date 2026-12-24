"""Deterministic gate policy for AVERA reports.

The gate is **deterministic** and **data-driven**. The thresholds and verdict
sets live in a :class:`GatePolicy`. The built-in :data:`DEFAULT_GATE_POLICY`
reproduces AVERA's original conservative behaviour exactly, so existing callers
that pass nothing (or the legacy ``max_allowed_risk`` / ``min_confidence_score``
keywords) are unaffected.

Domain policies (automotive, aviation, medical, railway, ai_agent, general) are
loaded from JSON files under ``policies/`` via :mod:`avera.gates.policy_loader`.
A policy only ever *parametrises* the same deterministic decision logic — it
never introduces non-deterministic behaviour.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from avera.classify.risk_levels import SAFETY_LEVEL_RANK, safety_rank

# ---------------------------------------------------------------------------
# Built-in default constants (kept for backward compatibility / direct import).
# ---------------------------------------------------------------------------

RISK_RANK = {
    "unknown": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "release_blocking": 4,
    "safety_critical": 5,
}

BLOCKING_VERDICTS = {
    "confirmed_regression",
    "worsened_preexisting_failure",
}

REVIEW_VERDICTS = {
    "environment_failure",
    "insufficient_evidence",
    "possible_regression",
    "requirements_coverage_gap",
}


# Safety labels that explicitly mean "no safety requirement". Any other label
# missing from SAFETY_LEVEL_RANK is unrecognised and fails towards review.
NON_SAFETY_LEVELS = {"none", "qm"}


# ---------------------------------------------------------------------------
# Policy data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class GatePolicy:
    """A versioned, data-driven gate policy.

    All fields parametrise the same deterministic decision logic in
    :func:`evaluate_gate`. Two policies applied to the same report are guaranteed
    to be individually deterministic.
    """

    policy_id: str
    max_allowed_risk: str
    min_confidence_score: float
    blocking_verdicts: frozenset[str]
    review_verdicts: frozenset[str]
    risk_rank: dict[str, int] = field(default_factory=lambda: dict(RISK_RANK))
    domain: str = "general"
    schema_version: str = "avera.gate_policy.v1"
    # Opt-in: safety level from which a named check without a conclusive result
    # sends the report to manual review. None disables the rule.
    review_missing_checks_from: str | None = None


# The built-in default reproduces AVERA's original hardcoded behaviour exactly.
DEFAULT_GATE_POLICY = GatePolicy(
    policy_id="general.builtin.v1",
    max_allowed_risk="medium",
    min_confidence_score=0.5,
    blocking_verdicts=frozenset(BLOCKING_VERDICTS),
    review_verdicts=frozenset(REVIEW_VERDICTS),
    risk_rank=dict(RISK_RANK),
    domain="general",
)


@dataclass(frozen=True)
class GateDecision:
    status: str
    exit_code: int
    reasons: list[str] = field(default_factory=list)
    report_summary: dict[str, Any] = field(default_factory=dict)


def evaluate_gate(
    report: dict[str, Any],
    *,
    max_allowed_risk: str | None = None,
    min_confidence_score: float | None = None,
    policy: GatePolicy | None = None,
) -> GateDecision:
    """Evaluate a generated AVERA report against a deterministic gate policy.

    Parameters
    ----------
    report:
        A generated AVERA report dict.
    max_allowed_risk, min_confidence_score:
        Legacy per-call overrides. When provided they take precedence over the
        policy. When ``None`` the policy's value is used. Omitting both reproduces
        the original default behaviour.
    policy:
        A :class:`GatePolicy`. Defaults to :data:`DEFAULT_GATE_POLICY`, which is
        byte-for-byte equivalent to the original hardcoded gate.
    """

    active = policy or DEFAULT_GATE_POLICY
    effective_max_risk = (
        max_allowed_risk if max_allowed_risk is not None else active.max_allowed_risk
    )
    effective_min_conf = (
        min_confidence_score if min_confidence_score is not None else active.min_confidence_score
    )
    risk_rank_map = active.risk_rank or RISK_RANK
    max_known_rank = max(risk_rank_map.values()) if risk_rank_map else RISK_RANK["safety_critical"]

    # --- Normalise inputs and fail CLOSED on degenerate values -------------
    # A gate must never pass on malformed evidence. Unknown risk levels, mis-cased
    # strings, non-string verdicts, and non-finite confidence are treated as the
    # most adverse interpretation, not the safest.
    verdict = _normalise_verdict(report.get("verdict"))
    risk, risk_recognised = _normalise_risk(report.get("risk"), risk_rank_map)
    confidence_score = _float(report.get("confidence_score"), default=0.0)
    confidence_finite = math.isfinite(confidence_score)

    risk_rank = risk_rank_map.get(risk, max_known_rank)  # unknown risk -> max severity
    eff_max_key = str(effective_max_risk).strip().lower()
    max_risk_rank = risk_rank_map.get(eff_max_key, RISK_RANK["medium"])

    reasons: list[str] = []
    status = "pass"

    if verdict in active.blocking_verdicts:
        status = "block"
        reasons.append(f"blocking verdict: {verdict}")

    if not risk_recognised:
        status = "block"
        reasons.append(f"unrecognised risk level {risk!r} treated as maximum severity")
    elif risk_rank > max_risk_rank:
        status = "block"
        reasons.append(f"risk {risk} exceeds allowed risk {eff_max_key}")

    if status != "block" and verdict in active.review_verdicts:
        status = "review"
        reasons.append(f"manual review verdict: {verdict}")

    if status != "block" and not confidence_finite:
        status = "review"
        reasons.append("confidence_score is not a finite number — treated as below minimum")
    elif status != "block" and confidence_score < effective_min_conf:
        status = "review"
        reasons.append(
            f"confidence_score {confidence_score:.2f} below minimum {effective_min_conf:.2f}"
        )

    if status != "block" and active.review_missing_checks_from is not None:
        missing_check_reasons = _missing_check_reasons(report, active.review_missing_checks_from)
        if missing_check_reasons:
            status = "review"
            reasons.extend(missing_check_reasons)

    if not reasons:
        reasons.append("report satisfies gate policy")

    return GateDecision(
        status=status,
        # pass=0; block=1 (proven regression — hard fail); review=2 (insufficient
        # proof — still fails the build fail-closed, but distinguishable in CI from
        # a confirmed block so pipelines can route it to a human differently).
        exit_code=0 if status == "pass" else (2 if status == "review" else 1),
        reasons=reasons,
        report_summary={
            "schema_version": report.get("schema_version"),
            "verdict": verdict,
            "risk": risk,
            "confidence": report.get("confidence"),
            "confidence_score": confidence_score if confidence_finite else None,
            "max_allowed_risk": eff_max_key,
            "min_confidence_score": effective_min_conf,
            "policy_id": active.policy_id,
        },
    )


def _missing_check_reasons(report: dict[str, Any], threshold: str) -> list[str]:
    """Explain each missing named check at or above ``threshold``.

    Fails towards review: a report without usable data, or a requirement whose
    safety level is not recognised, is never treated as satisfied.
    """

    missing = report.get("missing_named_checks")
    if not isinstance(missing, list) or not all(isinstance(item, dict) for item in missing):
        return ["report carries no usable named-check data (missing_named_checks)"]

    levels = {
        requirement.get("id"): requirement.get("safety_level")
        for requirement in report.get("affected_requirements") or []
        if isinstance(requirement, dict)
    }
    reasons: list[str] = []
    for item in missing:
        requirement_id = item.get("requirement_id")
        level = str(levels.get(requirement_id) or "").strip().lower()
        if level in NON_SAFETY_LEVELS:
            continue
        if level in SAFETY_LEVEL_RANK:
            if safety_rank(level) < safety_rank(threshold):
                continue
            label = f"safety level {level}"
        else:
            label = f"unrecognised safety level {level!r}"
        current_status = item.get("current_status")
        outcome = (
            "no result in the current run"
            if current_status is None
            else f"no conclusive result (status {current_status})"
        )
        reasons.append(f"{requirement_id} ({label}) names check {item.get('check')}: {outcome}")
    return reasons


def _normalise_verdict(raw: Any) -> str:
    """Return a safe, lower-cased verdict string. Non-string/empty -> insufficient_evidence."""
    if isinstance(raw, str) and raw.strip():
        return raw.strip().lower()
    return "insufficient_evidence"


def _normalise_risk(raw: Any, risk_rank_map: dict[str, int]) -> tuple[str, bool]:
    """Return (risk, recognised). Missing/null/empty risk -> 'unknown' (recognised=False).

    A missing, null, or non-string risk field is malformed evidence, not a benign
    "low risk" signal: it is returned as 'unknown' with recognised=False so the caller
    fails CLOSED (treats it as maximum severity) rather than passing the risk check.
    A string not present in the rank map is likewise returned lower-cased with
    recognised=False.
    """
    if not isinstance(raw, str) or not raw.strip():
        return "unknown", False
    value = raw.strip().lower()
    return value, value in risk_rank_map


def _float(value: Any, *, default: float) -> float:
    if isinstance(value, bool):  # bool is a malformed confidence score
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
