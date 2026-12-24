"""Named checks (`next_checks`) reconciled with the results of the current run.

A requirement can name the checks that verify it. The report must say when a
named check has no result, and must stop recommending one that already passed.
Verdict, risk and confidence are deliberately not affected.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from avera.classify.risk_classifier import classify_risk
from avera.cli import run_analyze
from avera.compare.baseline_comparator import compare_runs
from avera.coverage.named_checks import attach_named_check_evidence
from avera.reports.json_report import assessment_to_dict
from avera.reports.markdown import render_markdown_report

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "bms-fast-charge"
HIL = "BMS-HIL-FASTCHARGE-07"
SIL = "BMS-SIL-FASTCHARGE-01"


def _run(statuses: dict[str, str]) -> dict:
    return {
        "tests": [
            {"id": test_id, "status": status, "component": "BMS", "metrics": {"max_temp": 46.0}}
            for test_id, status in statuses.items()
        ]
    }


def _classified(current: dict[str, str], *, baseline: dict[str, str] | None = None, next_checks=HIL):
    requirement = {
        "id": "R1",
        "component": "BMS",
        "requirement": "Temperature limit",
        "metric": "max_temp",
        "operator": "<=",
        "threshold": 50.0,
        "safety_level": "high",
        "next_checks": next_checks,
    }
    comparison = compare_runs(_run(baseline or {SIL: "passed"}), _run(current))
    return assessment_to_dict(classify_risk(comparison, requirements=[requirement])), comparison


def _report(current: dict[str, str], **kwargs) -> dict:
    report, comparison = _classified(current, **kwargs)
    attach_named_check_evidence(report, comparison)
    return report


def test_named_check_without_a_result_is_reported():
    result = _report({SIL: "passed"})
    assert result["missing_named_checks"] == [
        {"requirement_id": "R1", "check": HIL, "current_status": None}
    ]


def test_check_without_a_result_is_still_recommended():
    assert _report({SIL: "passed"})["recommended_next_checks"] == [HIL]


def test_passed_check_is_neither_missing_nor_recommended():
    result = _report({SIL: "passed", HIL: "passed"}, baseline={SIL: "passed", HIL: "passed"})
    assert result["missing_named_checks"] == []
    assert result["recommended_next_checks"] == []


def test_failed_check_has_a_result_but_stays_recommended():
    result = _report({SIL: "passed", HIL: "failed"}, baseline={SIL: "passed", HIL: "passed"})
    assert result["missing_named_checks"] == []
    assert result["recommended_next_checks"] == [HIL]


@pytest.mark.parametrize("status", ["skipped", "not_run", "inconclusive", "Skipped"])
def test_check_that_did_not_conclude_counts_as_missing(status):
    result = _report({SIL: "passed", HIL: status}, baseline={SIL: "passed", HIL: "passed"})
    assert [item["check"] for item in result["missing_named_checks"]] == [HIL]
    assert result["missing_named_checks"][0]["current_status"] is not None
    assert result["recommended_next_checks"] == [HIL]


def test_baseline_result_does_not_stand_in_for_the_current_run():
    result = _report({SIL: "passed"}, baseline={SIL: "passed", HIL: "passed"})
    assert [item["check"] for item in result["missing_named_checks"]] == [HIL]


@pytest.mark.parametrize("raw", ["A-1,B-2", "A-1;B-2", "A-1|B-2", ("A-1", "B-2"), ("A-1,B-2",)])
def test_each_listed_check_is_matched_separately(raw):
    result = _report({SIL: "passed", "A-1": "passed"}, next_checks=raw)
    assert [item["check"] for item in result["missing_named_checks"]] == ["B-2"]
    assert result["recommended_next_checks"] == ["B-2"]


def test_only_the_check_fields_of_the_report_change():
    before, comparison = _classified({SIL: "passed", HIL: "passed"})
    after = json.loads(json.dumps(before))
    attach_named_check_evidence(after, comparison)
    changed = {key for key in after if after[key] != json.loads(json.dumps(before)).get(key)}
    assert changed == {"missing_named_checks", "recommended_next_checks"}


def test_markdown_report_states_the_missing_result():
    text = render_markdown_report(_report({SIL: "passed"}))
    section = text.split("## Named Checks Without Results")[1].split("\n## ")[0]
    assert f"`R1` names check `{HIL}`: no result in the current run." in section


def test_markdown_report_shows_the_status_of_an_inconclusive_check():
    text = render_markdown_report(_report({SIL: "passed", HIL: "skipped"}))
    assert f"`R1` names check `{HIL}`: no conclusive result (status `skipped`)." in text


def test_markdown_report_does_not_claim_none_for_reports_without_the_field():
    # Reports written before this field existed carry no information about it.
    assert "Named Checks Without Results" not in render_markdown_report({"verdict": "successful_change"})


def test_analyze_reports_missing_hil_result_end_to_end(tmp_path, capsys):
    project = tmp_path / "bms"
    shutil.copytree(FIXTURE, project)
    current = json.loads((project / "current_results.json").read_text(encoding="utf-8"))
    current["tests"][0].update(
        status="passed", metrics={"max_cell_temp_c": 46.4, "cooling_response_ms": 410}
    )
    (project / "current_results.json").write_text(json.dumps(current), encoding="utf-8")

    out = tmp_path / "out"
    assert run_analyze(project, out) == 0

    report = json.loads((out / "avera-report.json").read_text(encoding="utf-8"))
    assert report["verdict"] == "successful_change"
    assert [(m["requirement_id"], m["check"]) for m in report["missing_named_checks"]] == [
        ("BMS-REQ-112", HIL),
        ("BMS-REQ-118", HIL),
    ]
    assert f"No result for named checks: {HIL}" in capsys.readouterr().out
