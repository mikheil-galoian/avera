"""False stops and a false pass found by running AVERA on six open-source projects."""

from __future__ import annotations

import pytest

from avera.classify.risk_classifier import classify_risk
from avera.compare.baseline_comparator import compare_runs
from avera.gates import evaluate_gate, load_builtin_policy


def _test(test_id, status, evidence=None):
    test = {"id": test_id, "status": status}
    if evidence:
        test["evidence"] = evidence
    return test


def _classify(baseline, current, **kwargs):
    return classify_risk(compare_runs({"tests": baseline}, {"tests": current}), **kwargs)


def _gate(result):
    report = {
        "verdict": result.verdict,
        "risk": result.risk,
        "confidence": result.confidence,
        "confidence_score": result.confidence_score,
    }
    return evaluate_gate(report, policy=load_builtin_policy("general")).status


KEEP = _test("keep", "passed")


# --- a test skipped before and after says nothing new -------------------------

@pytest.mark.parametrize("status", ["skipped", "skip", "xfail", "xfailed", "deselected", "Skipped"])
def test_test_skipped_in_both_runs_does_not_stop_the_change(status):
    result = _classify([KEEP, _test("s", status)], [KEEP, _test("s", status)])
    assert result.verdict == "expected_change"
    assert _gate(result) == "pass"


def test_skipped_in_both_runs_is_its_own_classification():
    comparison = compare_runs({"tests": [_test("s", "skipped")]}, {"tests": [_test("s", "xfail")]})
    assert comparison.tests[0].classification == "unchanged_skip"


@pytest.mark.parametrize("status", ["not_run", "pending", "inconclusive", "unknown", "n/a"])
def test_check_that_never_concluded_is_still_inconclusive(status):
    result = _classify([KEEP, _test("s", status)], [KEEP, _test("s", status)])
    assert result.verdict == "insufficient_evidence"


def test_newly_skipped_test_still_needs_review():
    result = _classify([KEEP, _test("s", "passed")], [KEEP, _test("s", "skipped")])
    assert result.verdict == "insufficient_evidence"


def test_skip_reason_that_mentions_a_timeout_is_not_an_environment_failure():
    skipped = _test("s", "skipped", "skipped: needs a server, connection timeout")
    assert _classify([KEEP, skipped], [KEEP, skipped]).verdict == "expected_change"


# --- an environment failure needs a test that did not pass --------------------

def test_passing_test_named_timeout_is_not_an_environment_failure():
    tests = [KEEP, _test("tests.test_socket.test_timeout_setter", "passed")]
    assert _classify(tests, tests).verdict == "expected_change"


def test_new_passing_test_that_mentions_a_timeout_is_not_an_environment_failure():
    new = _test("test_timeout", "passed", "captured log: connection timed out, retrying")
    assert _classify([KEEP], [KEEP, new]).verdict == "expected_change"


def test_failure_of_a_test_named_timeout_is_a_regression():
    name = "tests.test_socket.test_timeout_setter"
    result = _classify(
        [KEEP, _test(name, "passed")], [KEEP, _test(name, "failed", "AssertionError: 5 != 6")]
    )
    assert result.verdict == "confirmed_regression"


def test_failure_caused_by_a_timeout_is_still_an_environment_failure():
    name = "tests.test_socket.test_timeout_setter"
    result = _classify(
        [KEEP, _test(name, "passed")], [KEEP, _test(name, "failed", "runner timed out after 60 s")]
    )
    assert result.verdict == "environment_failure"


# --- a run in which nothing passed proves nothing -----------------------------

@pytest.mark.parametrize("status", ["failed", "error", "skipped"])
def test_run_without_a_single_pass_is_not_a_pass(status):
    broken = [_test("tests.test_basic", status)]
    result = _classify(broken, broken)
    assert result.verdict == "insufficient_evidence"
    assert "No test passed in the current run." in result.evidence_summary
    assert "signal_no_passing_test" in result.rules_triggered
    assert _gate(result) == "review"


def test_known_failure_next_to_passing_tests_is_unchanged():
    tests = [KEEP, _test("old", "failed")]
    assert _classify(tests, tests).verdict == "expected_change"


