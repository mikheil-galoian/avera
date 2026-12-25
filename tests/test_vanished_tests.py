"""A test that passed in the baseline must not disappear unnoticed (issue #22)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from avera.classify.risk_classifier import classify_risk
from avera.cli import run_check
from avera.compare.baseline_comparator import compare_runs
from avera.gates import list_builtin_policies


def _run(**statuses: str) -> dict:
    return {"tests": [{"id": name, "status": status} for name, status in statuses.items()]}


def _classify(baseline: dict, current: dict):
    return classify_risk(compare_runs(baseline=baseline, current=current))


def _junit(path: Path, *names: str) -> Path:
    cases = "".join(f'<testcase classname="t" name="{name}"/>' for name in names)
    path.write_text(f'<testsuite name="s" tests="{len(names)}">{cases}</testsuite>', encoding="utf-8")
    return path


def test_vanished_passing_test_is_insufficient_evidence():
    result = _classify(_run(keep="passed", gone="passed"), _run(keep="passed"))
    assert result.verdict == "insufficient_evidence"
    assert "signal_vanished_passing_test" in result.rules_triggered
    assert "1 test(s) passed in the baseline but are missing from the current run: gone." in result.evidence_summary


def test_summary_names_ten_tests_and_counts_the_rest():
    gone = {f"t{i:02d}": "passed" for i in range(12)}
    summary = _classify(_run(keep="passed", **gone), _run(keep="passed")).evidence_summary
    line = next(item for item in summary if "missing from the current run" in item)
    assert line.startswith("12 test(s)")
    assert "t09" in line and "t10" not in line and line.endswith("and 2 more.")


@pytest.mark.parametrize("baseline", [_run(a="passed"), _run(a="failed"), _run()])
def test_empty_current_run_is_insufficient_evidence(baseline):
    result = _classify(baseline, _run())
    assert result.verdict == "insufficient_evidence"
    assert "The current run has no test results." in result.evidence_summary


@pytest.mark.parametrize("status", ["failed", "skipped"])
def test_removing_a_test_that_did_not_pass_is_unchanged(status):
    assert _classify(_run(keep="passed", gone=status), _run(keep="passed")).verdict == "expected_change"


def test_new_passing_test_is_unchanged():
    assert _classify(_run(keep="passed"), _run(keep="passed", new="passed")).verdict == "expected_change"


def test_regression_still_wins_and_still_names_the_vanished_test():
    result = _classify(_run(a="passed", gone="passed"), _run(a="failed"))
    assert result.verdict == "confirmed_regression"
    assert any("missing from the current run: gone" in line for line in result.evidence_summary)


@pytest.mark.parametrize("policy", list_builtin_policies())
@pytest.mark.parametrize("current", [("keep",), ()])
def test_check_asks_for_review_under_every_builtin_policy(tmp_path, capsys, policy, current):
    base = _junit(tmp_path / "base.xml", "keep", "gone")
    curr = _junit(tmp_path / "curr.xml", *current)
    assert run_check(base, curr, policy, as_json=False) == 2
    out = capsys.readouterr().out
    assert "Passed before, missing now" in out
    assert "- t.gone" in out


def test_check_json_lists_the_tests_outside_the_v0_envelope(tmp_path, capsys):
    base = _junit(tmp_path / "base.xml", "keep", "gone")
    curr = _junit(tmp_path / "curr.xml", "keep")
    run_check(base, curr, "general", as_json=True)
    payload = json.loads(capsys.readouterr().out)
    assert payload["missing_passing_tests"] == ["t.gone"]
    assert "missing_passing_tests" not in payload["evidence"]["result"]


def test_check_of_identical_runs_still_passes(tmp_path):
    base = _junit(tmp_path / "base.xml", "keep", "gone")
    assert run_check(base, base, "general", as_json=False) == 0
