"""The engineering decision must never be more permissive than the gate."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from avera.cli import run_action, run_demo_refresh
from avera.decisions import evaluate_decision

ROOT = Path(__file__).resolve().parents[1]
SUCCESS_FIXTURE = ROOT / "fixtures" / "bms-successful-change"

SUCCESS = {
    "verdict": "successful_change",
    "risk": "low",
    "confidence": "high",
    "confidence_score": 0.95,
}


def test_gate_review_on_a_successful_change_requires_manual_review():
    decision = evaluate_decision(SUCCESS, gate={"status": "review"})
    assert decision["action"] == "review"
    assert decision["release_recommendation"] == "manual_review_required"
    assert "gate:review" in decision["rationale"]


def test_unrecognised_gate_status_does_not_allow_release():
    decision = evaluate_decision(SUCCESS, gate={"status": "maybe"})
    assert decision["release_recommendation"] == "manual_review_required"


@pytest.mark.parametrize("gate", [None, {"status": "pass"}])
def test_successful_change_is_still_allowed_when_the_gate_does_not_object(gate):
    assert evaluate_decision(SUCCESS, gate=gate)["release_recommendation"] == "release_allowed"


def _run_action(monkeypatch, tmp_path, project, *, policy_name=None, force_review=False):
    if force_review:
        import avera.cli as cli

        real = cli.evaluate_gate

        def forced(report, **kwargs):
            # Force the status through the real gate: a confidence floor above 1.0.
            return real(report, **kwargs, min_confidence_score=1.01)

        monkeypatch.setattr(cli, "evaluate_gate", forced)
    out = tmp_path / "out"
    code = run_action(project, out, policy_name=policy_name)
    return code, json.loads((out / "avera-decision.json").read_text(encoding="utf-8"))


def test_action_run_decision_records_a_passing_gate(monkeypatch, tmp_path):
    code, decision = _run_action(monkeypatch, tmp_path, SUCCESS_FIXTURE, policy_name="automotive")
    assert code == 0
    assert decision["gate_status"] == "pass"
    assert decision["release_recommendation"] == "release_allowed"


def test_action_run_decision_uses_the_default_gate_without_a_policy(monkeypatch, tmp_path):
    _, decision = _run_action(monkeypatch, tmp_path, SUCCESS_FIXTURE)
    assert decision["gate_status"] == "pass"


def test_action_run_decision_agrees_with_a_gate_that_asks_for_review(monkeypatch, tmp_path):
    code, decision = _run_action(monkeypatch, tmp_path, SUCCESS_FIXTURE, force_review=True)
    assert code == 2
    assert decision["gate_status"] == "review"
    assert decision["release_recommendation"] == "manual_review_required"


def test_demo_refresh_still_records_no_gate(tmp_path):
    project = tmp_path / "p"
    shutil.copytree(SUCCESS_FIXTURE, project)
    decision = tmp_path / "decision.json"
    assert run_demo_refresh(
        project, tmp_path / "report", tmp_path / "memory.jsonl", tmp_path / "trace.json",
        decision, tmp_path / "trend.json", tmp_path / "pack.json", 50,
    ) == 0
    assert json.loads(decision.read_text(encoding="utf-8"))["gate_status"] is None
