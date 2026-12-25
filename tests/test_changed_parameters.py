"""A parametrized test whose cases were renamed is still there (issue #22)."""

from __future__ import annotations

import json

import pytest

from avera.classify.risk_classifier import classify_risk
from avera.cli import run_check
from avera.compare.baseline_comparator import compare_runs


def _classify(before: dict[str, str], after: dict[str, str]):
    def run(statuses):
        return {"tests": [{"id": k, "status": v} for k, v in {"keep": "passed", **statuses}.items()]}

    return classify_risk(compare_runs(run(before), run(after)))


def _ids(name: str, *cases: str, status: str = "passed") -> dict[str, str]:
    return {f"{name}[{case}]": status for case in cases}


def test_renamed_cases_do_not_stop_the_change():
    result = _classify(_ids("m.test_a", "1-x", "2-y"), _ids("m.test_a", "1-x", "3-y"))
    assert result.verdict == "expected_change"
    assert "signal_parameters_changed" in result.rules_triggered
    assert "signal_vanished_passing_test" not in result.rules_triggered
    assert (
        "1 parametrized test(s) changed their cases, with no fewer passing than before: m.test_a."
        in result.evidence_summary
    )


def test_added_cases_that_shift_the_numbering_do_not_stop_the_change():
    before, after = _ids("m.test_a", "args0-x", "args1-y"), _ids("m.test_a", "args0-x", "args1-n", "args2-y")
    assert _classify(before, after).verdict == "expected_change"


def test_plain_test_that_became_parametrized_does_not_stop_the_change():
    assert _classify({"m.test_a": "passed"}, _ids("m.test_a", "1", "2")).verdict == "expected_change"


def test_fewer_passing_cases_need_review_and_name_the_missing_ones():
    result = _classify(_ids("m.test_a", "1", "2", "3"), _ids("m.test_a", "1", "4"))
    assert result.verdict == "insufficient_evidence"
    assert any("missing from the current run: m.test_a[2], m.test_a[3]" in x for x in result.evidence_summary)


def test_a_skipped_new_case_does_not_replace_a_passing_one():
    after = {**_ids("m.test_a", "1"), **_ids("m.test_a", "3", status="skipped")}
    assert _classify(_ids("m.test_a", "1", "2"), after).verdict == "insufficient_evidence"


def test_a_failing_new_case_is_never_a_pass():
    after = {**_ids("m.test_a", "1"), **_ids("m.test_a", "3", status="failed")}
    assert _classify(_ids("m.test_a", "1", "2"), after).verdict == "insufficient_evidence"


@pytest.mark.parametrize("after", ["other.test_a", "m.test_b", "m.test_a_new"])
def test_cases_of_another_test_do_not_count(after):
    assert _classify(_ids("m.test_a", "1"), _ids(after, "1")).verdict == "insufficient_evidence"


def test_brackets_in_a_free_text_name_are_not_parameters():
    # Jest-style names: these are two different tests, not two cases of one.
    before, after = {"Parser rejects bad input [strict]": "passed"}, {"Parser rejects bad input [loose]": "passed"}
    assert _classify(before, after).verdict == "insufficient_evidence"


def test_case_ids_may_contain_brackets_and_newlines():
    before, after = _ids("m.test_a", "\x1b[31mx-[1]", "a\nb"), _ids("m.test_a", "\x1b[32mx-[1]", "a\nc")
    assert _classify(before, after).verdict == "expected_change"


def test_one_changed_test_does_not_hide_a_removed_one():
    before = {**_ids("m.test_a", "1"), "m.test_gone": "passed"}
    result = _classify(before, _ids("m.test_a", "2"))
    assert result.verdict == "insufficient_evidence"
    assert any(line.endswith("current run: m.test_gone.") for line in result.evidence_summary)


def test_check_reports_changed_parameters_and_passes(tmp_path, capsys):
    def junit(name, *cases):
        body = "".join(f'<testcase classname="m" name="test_a[{case}]"/>' for case in cases)
        path = tmp_path / name
        path.write_text(f'<testsuite tests="{len(cases)}">{body}</testsuite>', encoding="utf-8")
        return path

    base, curr = junit("b.xml", "1", "2"), junit("c.xml", "1", "3")
    assert run_check(base, curr, "general", as_json=False) == 0
    out = capsys.readouterr().out
    assert "Parameters changed, no fewer cases pass (1):\n- m.test_a" in out
    run_check(base, curr, "general", as_json=True)
    payload = json.loads(capsys.readouterr().out)
    assert payload["changed_parameters"] == ["m.test_a"]
    assert payload["missing_passing_tests"] == []
