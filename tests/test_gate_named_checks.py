"""Opt-in gate rule: missing named checks send a report to manual review."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from avera.cli import run_analyze, run_gate
from avera.gates import (
    DEFAULT_GATE_POLICY,
    evaluate_gate,
    list_builtin_policies,
    load_builtin_policy,
    load_policy,
    policy_from_dict,
)
from avera.gates.policy_loader import PolicyError

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "automotive-require-named-checks.json"
SUCCESS_FIXTURE = ROOT / "fixtures" / "bms-successful-change"


def _policy(level="high"):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["review_missing_checks_from"] = level
    return policy_from_dict(data)


def _report(safety_level="high", *, status=None, missing=True, **overrides):
    report = {
        "schema_version": "avera.assessment.v0.2",
        "verdict": "successful_change",
        "risk": "low",
        "confidence": "high",
        "confidence_score": 0.95,
        "affected_requirements": [{"id": "R1", "safety_level": safety_level}],
        "missing_named_checks": [
            {"requirement_id": "R1", "check": "HIL-07", "current_status": status}
        ]
        if missing
        else [],
    }
    report.update(overrides)
    return report


def test_missing_check_on_a_high_safety_requirement_needs_review():
    decision = evaluate_gate(_report(), policy=_policy())
    assert (decision.status, decision.exit_code) == ("review", 2)
    assert decision.reasons == [
        "R1 (safety level high) names check HIL-07: no result in the current run"
    ]


def test_reason_shows_the_status_of_an_inconclusive_check():
    decision = evaluate_gate(_report(status="skipped"), policy=_policy())
    assert decision.reasons == [
        "R1 (safety level high) names check HIL-07: no conclusive result (status skipped)"
    ]


def test_report_with_every_named_check_done_passes():
    assert evaluate_gate(_report(missing=False), policy=_policy()).status == "pass"


@pytest.mark.parametrize(
    "level", ["high", "HIGH", "asil-c", "asil-d", "dal-b", "dal-a", "sil3", "class-c", "nasa-b", "release_blocking"]
)
def test_levels_at_or_above_the_threshold_need_review(level):
    assert evaluate_gate(_report(level), policy=_policy()).status == "review"


@pytest.mark.parametrize("level", ["medium", "low", "asil-b", "dal-c", "sil2", "class-b", "none", "qm"])
def test_levels_below_the_threshold_pass(level):
    assert evaluate_gate(_report(level), policy=_policy()).status == "pass"


@pytest.mark.parametrize("level", [None, "", "critical", "ASIL D"])
def test_unrecognised_safety_level_needs_review(level):
    decision = evaluate_gate(_report(level), policy=_policy())
    assert decision.status == "review"
    assert "unrecognised safety level" in decision.reasons[0]


def test_threshold_is_configurable():
    assert evaluate_gate(_report("medium"), policy=_policy("medium")).status == "review"
    assert evaluate_gate(_report("high"), policy=_policy("asil-d")).status == "pass"


@pytest.mark.parametrize("value", ["absent", None, "HIL-07", ["HIL-07"]])
def test_report_without_usable_check_data_needs_review(value):
    report = _report()
    if value == "absent":
        del report["missing_named_checks"]
    else:
        report["missing_named_checks"] = value
    decision = evaluate_gate(report, policy=_policy())
    assert decision.status == "review"
    assert decision.reasons == ["report carries no usable named-check data (missing_named_checks)"]


def test_check_of_an_unlisted_requirement_needs_review():
    assert evaluate_gate(_report(affected_requirements=["R1"]), policy=_policy()).status == "review"


def test_blocking_report_stays_blocked():
    decision = evaluate_gate(_report(verdict="confirmed_regression", risk="high"), policy=_policy())
    assert (decision.status, decision.exit_code) == ("block", 1)


@pytest.mark.parametrize("policy", [None, *list_builtin_policies()])
def test_rule_is_off_by_default_and_in_every_builtin_policy(policy):
    active = load_builtin_policy(policy) if policy else DEFAULT_GATE_POLICY
    assert active.review_missing_checks_from is None
    assert evaluate_gate(_report(), policy=active).status == "pass"


@pytest.mark.parametrize("value", ["hihg", "", 3, True, ["high"]])
def test_policy_with_an_invalid_threshold_is_rejected(value):
    with pytest.raises(PolicyError, match="review_missing_checks_from"):
        _policy(value)


def test_example_policy_is_builtin_automotive_plus_the_rule():
    example, builtin = load_policy(EXAMPLE), load_builtin_policy("automotive")
    assert example.review_missing_checks_from == "high"
    assert dataclasses.replace(
        example, policy_id=builtin.policy_id, review_missing_checks_from=None
    ) == builtin


def test_successful_change_fixture_end_to_end(tmp_path, capsys):
    assert run_analyze(SUCCESS_FIXTURE, tmp_path) == 0
    report = tmp_path / "avera-report.json"
    assert run_gate(report, policy_name="automotive") == 0
    capsys.readouterr()
    assert run_gate(report, policy_file=EXAMPLE) == 2
    assert "names check BMS-HIL-FASTCHARGE-07: no result in the current run" in capsys.readouterr().out
