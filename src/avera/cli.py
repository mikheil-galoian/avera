"""Command-line entrypoints for the local AVERA prototype."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from avera.adapters import adapt_junit_xml, adapt_log_csv, adapt_requirements_csv, adapt_simulation_csv
from avera.adapters.requirements import write_adapted_requirements
from avera.gates import (
    DEFAULT_GATE_POLICY,
    GatePolicy,
    evaluate_gate,
    list_builtin_policies,
    load_builtin_policy,
    load_policy,
)
from avera.graph import build_evidence_graph
from avera.classify.risk_classifier import (
    classify_risk,
    parent_test,
    tests_with_changed_parameters,
    vanished_passing_tests,
    waived_removed_tests,
)
from avera.compare.baseline_comparator import compare_runs
from avera.coverage.named_checks import attach_named_check_evidence
from avera.contracts import validate_artifact, validate_bundle
from avera.decisions import evaluate_decision
from avera.evidence import (
    build_evidence_manifest,
    record_manifest_in_audit_log,
    write_evidence_manifest,
)
from avera.ingestion.component_map import load_component_map
from avera.ingestion.requirements import load_requirements
from avera.ingestion.verification_results import load_verification_results
from avera.memory import (
    append_analysis_record,
    append_gate_record,
    load_memory_records,
    summarize_memory,
)
from avera.pack import build_workspace_pack, write_workspace_pack
from avera.query import (
    query_component,
    query_gate_status,
    query_requirement,
    query_risk,
    query_test,
)
from avera.reports.json_report import assessment_to_dict, write_json_report
from avera.reports.markdown import write_markdown_report
from avera.signals import load_signal_trace, summarize_signal_trace
from avera.traceability import build_traceability_index
from avera.trends import build_trend_index
from avera.validation import validate_report, validate_workspace
from avera.waivers import (
    DEFAULT_FILE,
    KEY_ENV,
    Waiver,
    WaiverError,
    load_waivers,
    signing_key,
    write_waivers,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="avera",
        description="Analyze automotive engineering evidence and produce risk reports.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    analyze = subparsers.add_parser(
        "analyze",
        help="Analyze a local AVERA project folder.",
    )
    analyze.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Folder containing requirements, component map, and verification artifacts.",
    )
    analyze.add_argument(
        "--out",
        type=Path,
        default=Path("reports"),
        help="Output directory for generated reports.",
    )
    analyze.add_argument(
        "--memory",
        type=Path,
        default=Path("reports/avera-memory.jsonl"),
        help="Append analysis history to this JSONL memory ledger.",
    )

    check = subparsers.add_parser(
        "check",
        help="Zero-config gate: compare two JUnit result files and decide pass/review/block.",
    )
    check.add_argument(
        "--baseline",
        type=Path,
        required=True,
        help="Baseline JUnit XML — the known-good run (e.g. main).",
    )
    check.add_argument(
        "--current",
        type=Path,
        required=True,
        help="Current JUnit XML — the run to gate (e.g. the PR).",
    )
    check.add_argument(
        "--policy",
        default="general",
        help="Built-in policy name (default: general). See list-policies.",
    )
    check.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="Emit machine-readable JSON instead of the human summary.",
    )
    check.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Append key=value gate outputs to this file (for GitHub Actions $GITHUB_OUTPUT).",
    )
    check.add_argument(
        "--report-only",
        dest="report_only",
        action="store_true",
        help="Advisory mode: print the verdict but always exit 0 (do not fail the build). "
             "Recommended for a first trial on an unfamiliar/noisy repo.",
    )
    check.add_argument(
        "--waivers",
        type=Path,
        default=None,
        help=f"JSON file that confirms tests removed on purpose (usually {DEFAULT_FILE}).",
    )
    check.add_argument(
        "--require-signed-waivers",
        action="store_true",
        help=f"Ignore waivers without a valid signature. Implied when {KEY_ENV} is set.",
    )

    sign = subparsers.add_parser(
        "sign-waivers",
        help=f"Sign entries of a waivers file with the key in {KEY_ENV}.",
    )
    sign.add_argument("--file", type=Path, default=Path(DEFAULT_FILE), help=f"Default: {DEFAULT_FILE}.")
    sign.add_argument(
        "--test",
        action="append",
        required=True,
        help="Test whose entry to sign. Repeat for several; there is no way to sign everything at once.",
    )

    waivers = subparsers.add_parser(
        "waivers",
        help="List tests that passed before and are gone, for a person to confirm their removal.",
    )
    waivers.add_argument("--baseline", type=Path, required=True, help="Baseline JUnit XML.")
    waivers.add_argument("--current", type=Path, required=True, help="Current JUnit XML.")
    waivers.add_argument(
        "--out",
        type=Path,
        default=Path(DEFAULT_FILE),
        help=f"Waivers file to create or extend (default: {DEFAULT_FILE}).",
    )

    adapt_junit = subparsers.add_parser(
        "adapt-junit",
        help="Convert JUnit / xUnit XML into an AVERA verification-results JSON artifact.",
    )
    adapt_junit.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Path to the JUnit / xUnit XML file.",
    )
    adapt_junit.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output path for the generated verification JSON.",
    )
    adapt_junit.add_argument(
        "--run-id",
        required=True,
        help="Run identifier to embed in the generated AVERA verification JSON.",
    )
    adapt_junit.add_argument(
        "--stage",
        default="verification",
        help="Stage label to embed in the generated AVERA verification JSON.",
    )

    adapt_simulation = subparsers.add_parser(
        "adapt-simulation",
        help="Convert simulation-results CSV into an AVERA verification-results JSON artifact.",
    )
    adapt_simulation.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Path to the simulation-results CSV file.",
    )
    adapt_simulation.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output path for the generated verification JSON.",
    )
    adapt_simulation.add_argument(
        "--run-id",
        required=True,
        help="Run identifier to embed in the generated AVERA verification JSON.",
    )
    adapt_simulation.add_argument(
        "--stage",
        default="simulation",
        help="Stage label to embed in the generated AVERA verification JSON.",
    )

    adapt_requirements = subparsers.add_parser(
        "adapt-requirements",
        help="Convert a richer requirements export CSV into the stable AVERA requirements.csv shape.",
    )
    adapt_requirements.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Path to the richer requirements export CSV file.",
    )
    adapt_requirements.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output path for the generated AVERA requirements.csv file.",
    )

    adapt_logs = subparsers.add_parser(
        "adapt-logs",
        help="Convert richer verification log CSV into an AVERA verification-results JSON artifact.",
    )
    adapt_logs.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Path to the verification log CSV file.",
    )
    adapt_logs.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output path for the generated verification JSON.",
    )
    adapt_logs.add_argument(
        "--run-id",
        required=True,
        help="Run identifier to embed in the generated AVERA verification JSON.",
    )
    adapt_logs.add_argument(
        "--stage",
        default="verification",
        help="Stage label to embed in the generated AVERA verification JSON.",
    )

    validate = subparsers.add_parser(
        "validate-workspace",
        help="Validate a local AVERA evidence workspace.",
    )
    validate.add_argument(
        "project",
        type=Path,
        help="Folder containing an AVERA evidence pack.",
    )

    run_fixtures = subparsers.add_parser(
        "run-fixtures",
        help="Run all local fixture evidence packs.",
    )
    run_fixtures.add_argument(
        "--fixtures",
        type=Path,
        default=Path("fixtures"),
        help="Directory containing AVERA fixture folders.",
    )
    run_fixtures.add_argument(
        "--out",
        type=Path,
        default=Path("reports/fixtures"),
        help="Output directory for fixture reports.",
    )
    run_fixtures.add_argument(
        "--memory",
        type=Path,
        default=Path("reports/avera-memory.jsonl"),
        help="Append fixture analysis history to this JSONL memory ledger.",
    )

    gate = subparsers.add_parser(
        "gate",
        help="Evaluate a generated AVERA JSON report against a release gate policy.",
    )
    gate.add_argument(
        "--report",
        type=Path,
        required=True,
        help="Path to avera-report.json.",
    )
    gate.add_argument(
        "--max-risk",
        default=None,
        choices=("unknown", "low", "medium", "high", "release_blocking", "safety_critical"),
        help=(
            "Highest risk level allowed before the gate blocks. "
            "Overrides the policy when set. Default: policy value (general = medium)."
        ),
    )
    gate.add_argument(
        "--min-confidence-score",
        type=float,
        default=None,
        help=(
            "Minimum confidence score before the gate requires review. "
            "Overrides the policy when set. Default: policy value (general = 0.5)."
        ),
    )
    gate.add_argument(
        "--policy",
        default=None,
        choices=tuple(list_builtin_policies()),
        help="Built-in domain gate policy to apply (e.g. automotive, aviation, medical).",
    )
    gate.add_argument(
        "--policy-file",
        type=Path,
        default=None,
        help="Path to a custom gate policy JSON file. Takes precedence over --policy.",
    )
    gate.add_argument(
        "--memory",
        type=Path,
        default=Path("reports/avera-memory.jsonl"),
        help="Append gate decisions to this JSONL memory ledger.",
    )

    memory = subparsers.add_parser(
        "memory",
        help="Show local AVERA engineering memory summary.",
    )
    memory.add_argument(
        "--path",
        type=Path,
        default=Path("reports/avera-memory.jsonl"),
        help="Path to the JSONL memory ledger.",
    )
    memory.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Number of newest memory records to show.",
    )

    traceability = subparsers.add_parser(
        "traceability",
        help="Build a component-first traceability index from report and memory.",
    )
    traceability.add_argument(
        "--report",
        type=Path,
        required=True,
        help="Path to avera-report.json.",
    )
    traceability.add_argument(
        "--memory",
        type=Path,
        default=Path("reports/avera-memory.jsonl"),
        help="Path to the JSONL memory ledger.",
    )
    traceability.add_argument(
        "--out",
        type=Path,
        default=Path("reports/avera-traceability-index.json"),
        help="Output path for the generated traceability index.",
    )
    traceability.add_argument(
        "--memory-limit",
        type=int,
        default=100,
        help="Number of newest memory records to include.",
    )

    decision = subparsers.add_parser(
        "decision",
        help="Build an engineering decision from report, gate, and traceability.",
    )
    decision.add_argument(
        "--report",
        type=Path,
        required=True,
        help="Path to avera-report.json.",
    )
    decision.add_argument(
        "--gate",
        type=Path,
        default=None,
        help="Optional path to a gate decision JSON file.",
    )
    decision.add_argument(
        "--traceability",
        type=Path,
        default=None,
        help="Optional path to a traceability index JSON file.",
    )
    decision.add_argument(
        "--out",
        type=Path,
        default=Path("reports/avera-decision.json"),
        help="Output path for the generated decision JSON.",
    )

    pack = subparsers.add_parser(
        "pack",
        help="Build a portable workspace pack from existing AVERA artifacts.",
    )
    pack.add_argument(
        "--workspace",
        type=Path,
        required=True,
        help="Workspace folder for the pack.",
    )
    pack.add_argument(
        "--report",
        type=Path,
        required=True,
        help="Path to avera-report.json.",
    )
    pack.add_argument(
        "--markdown",
        type=Path,
        default=None,
        help="Optional path to avera-report.md.",
    )
    pack.add_argument(
        "--graph",
        type=Path,
        default=None,
        help="Optional path to avera-evidence-graph.json.",
    )
    pack.add_argument(
        "--memory",
        type=Path,
        default=None,
        help="Optional path to avera-memory.jsonl.",
    )
    pack.add_argument(
        "--traceability",
        type=Path,
        default=None,
        help="Optional path to avera-traceability-index.json.",
    )
    pack.add_argument(
        "--decision",
        type=Path,
        default=None,
        help="Optional path to avera-decision.json.",
    )
    pack.add_argument(
        "--trend",
        type=Path,
        default=None,
        help="Optional path to avera-trend-index.json.",
    )
    pack.add_argument(
        "--out",
        type=Path,
        default=Path("reports/avera-workspace-pack.json"),
        help="Output path for the workspace pack JSON.",
    )
    pack.add_argument(
        "--manifest-out",
        type=Path,
        default=None,
        help=(
            "Output path for the evidence manifest JSON. "
            "Defaults to avera-evidence-manifest.json next to --out."
        ),
    )
    pack.add_argument(
        "--audit-log",
        type=Path,
        default=None,
        help=(
            "Path to the append-only, hash-chained audit log (JSONL). "
            "The manifest integrity root is recorded here. "
            "Defaults to avera-audit.jsonl next to --out."
        ),
    )

    query = subparsers.add_parser(
        "query",
        help="Run a local query against a traceability index.",
    )
    query.add_argument(
        "--traceability",
        type=Path,
        required=True,
        help="Path to avera-traceability-index.json.",
    )
    query.add_argument(
        "--kind",
        required=True,
        choices=("component", "requirement", "test", "risk", "gate"),
        help="Query type.",
    )
    query.add_argument(
        "--value",
        required=True,
        help="Lookup value for the query.",
    )

    trend = subparsers.add_parser(
        "trend",
        help="Build a trend index from memory and optional traceability.",
    )
    trend.add_argument(
        "--memory",
        type=Path,
        required=True,
        help="Path to avera-memory.jsonl.",
    )
    trend.add_argument(
        "--traceability",
        type=Path,
        default=None,
        help="Optional path to avera-traceability-index.json.",
    )
    trend.add_argument(
        "--out",
        type=Path,
        default=Path("reports/avera-trend-index.json"),
        help="Output path for the generated trend index.",
    )
    trend.add_argument(
        "--memory-limit",
        type=int,
        default=500,
        help="Number of newest memory records to include in trend analysis.",
    )

    contract = subparsers.add_parser(
        "validate-artifact",
        help="Validate a stable AVERA artifact contract.",
    )
    contract.add_argument(
        "--artifact",
        required=True,
        choices=("report", "graph", "decision", "trend", "workspace_pack", "evidence_manifest"),
        help="Artifact contract to validate.",
    )
    contract.add_argument(
        "--path",
        type=Path,
        required=True,
        help="Path to the artifact JSON file.",
    )
    contract.add_argument(
        "--bundle",
        action="store_true",
        help="Validate workspace pack as a bundle with nested artifacts.",
    )

    demo_refresh = subparsers.add_parser(
        "demo-refresh",
        help="Refresh the full local AVERA demo artifact chain for one scenario.",
    )
    demo_refresh.add_argument(
        "--project",
        type=Path,
        required=True,
        help="Fixture or workspace folder to analyze.",
    )
    demo_refresh.add_argument(
        "--report-out",
        type=Path,
        default=Path("reports/fixtures/bms-fast-charge"),
        help="Output directory for report, markdown, and evidence graph.",
    )
    demo_refresh.add_argument(
        "--memory",
        type=Path,
        default=Path("reports/avera-memory.jsonl"),
        help="Path to the shared memory ledger.",
    )
    demo_refresh.add_argument(
        "--traceability-out",
        type=Path,
        default=Path("reports/avera-traceability-index.json"),
        help="Output path for the traceability index.",
    )
    demo_refresh.add_argument(
        "--decision-out",
        type=Path,
        default=Path("reports/avera-decision.json"),
        help="Output path for the decision artifact.",
    )
    demo_refresh.add_argument(
        "--trend-out",
        type=Path,
        default=Path("reports/avera-trend-index.json"),
        help="Output path for the trend artifact.",
    )
    demo_refresh.add_argument(
        "--pack-out",
        type=Path,
        default=Path("reports/avera-workspace-pack.json"),
        help="Output path for the workspace pack.",
    )
    demo_refresh.add_argument(
        "--memory-limit",
        type=int,
        default=500,
        help="Number of newest memory records to include in traceability and trend.",
    )

    action_run = subparsers.add_parser(
        "action-run",
        help="Run the full evidence pipeline for CI (GitHub Action). Emits all canonical artifacts and CI outputs.",
    )
    action_run.add_argument("--project", type=Path, required=True, help="Evidence pack directory.")
    action_run.add_argument(
        "--output",
        type=Path,
        default=Path("avera-reports"),
        help="Directory for all canonical artifacts.",
    )
    action_run.add_argument(
        "--memory",
        type=Path,
        default=None,
        help="Memory ledger path. Defaults to <output>/avera-memory.jsonl.",
    )
    action_run.add_argument(
        "--policy",
        default=None,
        choices=tuple(list_builtin_policies()),
        help="Optional built-in gate policy for the gate_status output.",
    )
    action_run.add_argument(
        "--policy-file",
        type=Path,
        default=None,
        help="Path to a custom gate policy JSON file. Takes precedence over --policy.",
    )
    action_run.add_argument(
        "--fail-on-release-blocking",
        default="true",
        help="Fail (non-zero exit) when risk is release_blocking. true/false.",
    )
    action_run.add_argument(
        "--fail-on-regression",
        default="false",
        help="Fail (non-zero exit) on any confirmed_regression verdict. true/false.",
    )
    action_run.add_argument(
        "--fail-on-gate",
        default="true",
        help=(
            "Fail (non-zero exit) when the deterministic gate status is block or "
            "review. Set false for an advisory run that only reports. true/false."
        ),
    )
    action_run.add_argument(
        "--expected-verdict",
        default="",
        help="Optional. Assert AVERA produces this verdict; mismatch fails the run.",
    )
    action_run.add_argument(
        "--github-output",
        type=Path,
        default=None,
        help="Path to write key=value CI outputs. Defaults to $GITHUB_OUTPUT when set.",
    )

    return parser


def run_analyze(project: Path, out: Path, memory: Path | None = None) -> int:
    validation = validate_workspace(project)
    if not validation.ok:
        print("AVERA workspace validation failed")
        for error in validation.errors:
            print(f"- {error}")
        return 2

    change_description = _read_optional_text(project / "change_description.txt")
    requirements = load_requirements(project / "requirements.csv")
    component_map = load_component_map(project / "component_map.json")
    baseline = load_verification_results(project / "baseline_results.json")
    current = load_verification_results(project / "current_results.json")

    comparison = compare_runs(baseline=baseline, current=current)
    assessment = classify_risk(
        comparison=comparison,
        requirements=requirements,
        component_map=component_map,
    )

    out.mkdir(parents=True, exist_ok=True)
    json_path = out / "avera-report.json"
    markdown_path = out / "avera-report.md"
    graph_path = out / "avera-evidence-graph.json"

    report_payload = assessment_to_dict(assessment)
    _attach_signal_summary(project, report_payload)
    attach_named_check_evidence(report_payload, comparison)

    write_json_report(report_payload, json_path)
    write_markdown_report(report_payload, markdown_path)
    write_json_report(
        build_evidence_graph(report_payload, change_description=change_description),
        graph_path,
    )

    report_validation = validate_report(json.loads(json_path.read_text(encoding="utf-8")))
    if not report_validation.ok:
        print("AVERA report validation failed")
        for error in report_validation.errors:
            print(f"- {error}")
        return 2

    if memory is not None:
        append_analysis_record(
            memory,
            project=project,
            out=out,
            report_path=json_path,
            graph_path=graph_path,
            report=report_payload,
        )

    print("AVERA Change Impact")
    print(f"Verdict: {assessment.verdict}")
    print(f"Risk: {assessment.risk}")
    print(f"Confidence: {assessment.confidence}")
    print(f"Confidence score: {assessment.confidence_score:.2f}")
    missing_checks = sorted({item["check"] for item in report_payload["missing_named_checks"]})
    if missing_checks:
        print(f"No result for named checks: {', '.join(missing_checks)}")
    print(f"JSON report: {json_path}")
    print(f"Markdown report: {markdown_path}")
    print(f"Evidence graph: {graph_path}")

    return 0


def run_validate_workspace(project: Path) -> int:
    validation = validate_workspace(project)
    print("AVERA Workspace Validation")
    print(f"Workspace: {validation.path}")
    print(f"OK: {validation.ok}")
    if validation.errors:
        print("Errors:")
        for error in validation.errors:
            print(f"- {error}")
    if validation.warnings:
        print("Warnings:")
        for warning in validation.warnings:
            print(f"- {warning}")
    return 0 if validation.ok else 2


def run_check(
    baseline: Path,
    current: Path,
    policy_name: str,
    as_json: bool,
    github_output: Path | None = None,
    report_only: bool = False,
    waivers: Path | None = None,
    require_signed_waivers: bool = False,
) -> int:
    """Zero-config gate: two JUnit files in, a pass/review/block decision out.

    No requirements, component map, or project folder needed — the broad on-ramp
    for plain pass/fail CI. Exit code follows the gate so it drops straight into a
    CI step. With ``github_output`` set, appends key=value lines (verdict,
    gate_status, …) to that file so the GitHub Action can expose them as outputs.

    ``report_only`` is advisory mode: the verdict is still printed, but the exit
    code is always 0 so the build is not failed. Recommended for a first trial on
    an unfamiliar/noisy repo — a flaky test that flips pass→fail looks identical to
    a real regression from a single diff, so advisory mode lets a team see the
    verdict without a false block costing trust.

    ``waivers`` names a file that confirms tests removed on purpose (see
    ``avera.waivers``). An unusable file stops the check with exit code 2, also in
    advisory mode: it is a configuration error, not a verdict. With
    ``require_signed_waivers``, or when a key is set, an entry without a valid
    signature has no effect.
    """
    from avera.core import assessment_to_public_report

    try:
        entries = load_waivers(waivers) if waivers is not None else []
        key = signing_key() if waivers is not None else None
    except WaiverError as exc:
        print(f"AVERA Check: cannot use waivers {waivers}: {exc}", file=sys.stderr)
        return 2
    signatures_required = require_signed_waivers or key is not None
    unverified = [
        entry.test
        for entry in entries
        if entry.complete and signatures_required and (key is None or not entry.verified(key))
    ]
    waived = {entry.test for entry in entries if entry.complete} - set(unverified)

    base = adapt_junit_xml(baseline, run_id="baseline", stage="baseline")
    curr = adapt_junit_xml(current, run_id="current", stage="current")
    comparison = compare_runs(baseline=base, current=curr)
    assessment = classify_risk(comparison=comparison, waived_tests=waived)
    report = assessment_to_public_report(assessment)
    decision = evaluate_gate(report, policy=load_builtin_policy(policy_name))

    def _tid(item: object) -> str | None:
        return getattr(item, "test_id", None) or getattr(item, "id", None)

    introduced = [t for t in (_tid(x) for x in assessment.introduced_failures) if t]
    vanished = vanished_passing_tests(comparison.tests, waived)
    used = set(waived_removed_tests(comparison.tests, waived))
    confirmed = [entry for entry in entries if entry.test in used]
    incomplete = [entry.test for entry in entries if not entry.complete]
    unused = [entry.test for entry in entries if entry.test in waived - used]
    reparametrized = tests_with_changed_parameters(comparison.tests)

    if github_output is not None:
        lines = [
            f"verdict={assessment.verdict}",
            f"risk={assessment.risk}",
            f"confidence={assessment.confidence}",
            f"gate_status={decision.status}",
            f"introduced_count={len(introduced)}",
            f"policy={decision.report_summary['policy_id']}",
        ]
        with Path(github_output).open("a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    if as_json:
        from avera.evidence.check_envelope import build_check_envelope

        payload = {
            "verdict": assessment.verdict,
            "risk": assessment.risk,
            "confidence": assessment.confidence,
            "confidence_score": assessment.confidence_score,
            "introduced_failures": introduced,
            "gate_status": decision.status,
            "policy": decision.report_summary["policy_id"],
            "report_only": report_only,
            "missing_passing_tests": vanished,
            "changed_parameters": reparametrized,
            "waived_removed_tests": [entry.to_dict() for entry in confirmed],
            "unused_waivers": unused,
            "incomplete_waivers": incomplete,
            "unverified_waivers": unverified,
            "waivers_signatures_required": signatures_required,
        }
        payload["evidence"] = build_check_envelope(
            baseline=baseline,
            current=current,
            policy=payload["policy"],
            result=payload,
            waivers=waivers,
        )
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0 if report_only else decision.exit_code

    print("AVERA Check")
    print(f"Baseline: {baseline} ({len(base['tests'])} tests)")
    print(f"Current:  {current} ({len(curr['tests'])} tests)")
    print(f"Verdict:  {assessment.verdict}")
    print(f"Risk:     {assessment.risk}")
    print(f"Confidence: {assessment.confidence} ({assessment.confidence_score:.2f})")
    if introduced:
        print(f"Introduced failures ({len(introduced)}):")
        for test_id in introduced:
            print(f"- {test_id}")
    if not curr["tests"]:
        print("Current run has no test results.")
    if vanished:
        print(f"Passed before, missing now ({len(vanished)}):")
        for test_id in vanished:
            print(f"- {test_id}")
    if reparametrized:
        print(f"Parameters changed, no fewer cases pass ({len(reparametrized)}):")
        for name in reparametrized:
            print(f"- {name}")
    if confirmed:
        print(f"Removed on purpose, confirmed in the waivers file ({len(confirmed)}):")
        for entry in confirmed:
            print(f"- {entry.test}: {entry.reason} ({entry.approved_by})")
    if incomplete:
        print(f"Warning: waivers without a reason or a name have no effect ({len(incomplete)}):")
        for name in incomplete:
            print(f"- {name}")
    if unverified:
        why = f"{KEY_ENV} is not set" if key is None else "missing or wrong signature"
        print(f"Warning: waivers not verified have no effect, {why} ({len(unverified)}):")
        for name in unverified:
            print(f"- {name}")
    if unused:
        print(f"Warning: waivers that match no removed test, delete them ({len(unused)}):")
        for name in unused:
            print(f"- {name}")
    print(f"Gate [{decision.report_summary['policy_id']}]: {decision.status}")
    for reason in decision.reasons:
        print(f"- {reason}")
    if report_only:
        print("(advisory mode: --report-only — exit 0, the build is not failed)")
    return 0 if report_only else decision.exit_code


def run_waivers(baseline: Path, current: Path, out: Path) -> int:
    """Add every removed test to the waivers file, with an empty reason to fill in."""

    try:
        entries = load_waivers(out) if out.exists() else []
    except WaiverError as exc:
        print(f"AVERA Waivers: cannot use {out}: {exc}", file=sys.stderr)
        return 2
    comparison = compare_runs(
        baseline=adapt_junit_xml(baseline, run_id="baseline", stage="baseline"),
        current=adapt_junit_xml(current, run_id="current", stage="current"),
    )
    listed = {entry.test for entry in entries}
    missing = {parent_test(test_id) for test_id in vanished_passing_tests(comparison.tests)}
    added = sorted(missing - listed)
    if not added:
        print("No removed tests to add.")
        return 0
    write_waivers(out, [*entries, *(Waiver(test, "", "") for test in added)])
    print(f"Added to {out} ({len(added)}):")
    for test in added:
        print(f"- {test}")
    print("Fill in reason and approved_by for each one; without them an entry has no effect.")
    return 0


def run_sign_waivers(path: Path, tests: list[str]) -> int:
    """Sign the named entries. All or nothing: any problem leaves the file untouched."""

    try:
        key = signing_key()
        if key is None:
            raise WaiverError(f"{KEY_ENV} is not set")
        entries = load_waivers(path)
        by_test = {entry.test: entry for entry in entries}
        for test in tests:
            if test not in by_test:
                raise WaiverError(f"no entry for {test!r}")
            if not by_test[test].complete:
                raise WaiverError(f"the entry for {test!r} has no reason or no approved_by")
    except WaiverError as exc:
        print(f"AVERA Waivers: cannot sign {path}: {exc}", file=sys.stderr)
        return 2
    write_waivers(path, [entry.signed(key) if entry.test in tests else entry for entry in entries])
    print(f"Signed in {path}:")
    for test in dict.fromkeys(tests):
        print(f"- {test}: {by_test[test].reason} ({by_test[test].approved_by})")
    return 0


def run_adapt_junit(input_path: Path, out: Path, run_id: str, stage: str) -> int:
    payload = adapt_junit_xml(input_path, run_id=run_id, stage=stage)
    write_json_report(payload, out)

    print("AVERA JUnit Adapter")
    print(f"Input: {input_path}")
    print(f"Output: {out}")
    print(f"Run ID: {payload['runId']}")
    print(f"Stage: {payload['stage']}")
    print(f"Tests: {len(payload['tests'])}")
    return 0


def run_adapt_simulation(input_path: Path, out: Path, run_id: str, stage: str) -> int:
    payload = adapt_simulation_csv(input_path, run_id=run_id, stage=stage)
    write_json_report(payload, out)

    print("AVERA Simulation Adapter")
    print(f"Input: {input_path}")
    print(f"Output: {out}")
    print(f"Run ID: {payload['runId']}")
    print(f"Stage: {payload['stage']}")
    print(f"Tests: {len(payload['tests'])}")
    return 0


def run_adapt_requirements(input_path: Path, out: Path) -> int:
    rows = adapt_requirements_csv(input_path)
    write_adapted_requirements(out, rows)

    print("AVERA Requirements Adapter")
    print(f"Input: {input_path}")
    print(f"Output: {out}")
    print(f"Rows: {len(rows)}")
    return 0


def run_adapt_logs(input_path: Path, out: Path, run_id: str, stage: str) -> int:
    payload = adapt_log_csv(input_path, run_id=run_id, stage=stage)
    write_json_report(payload, out)

    print("AVERA Log Adapter")
    print(f"Input: {input_path}")
    print(f"Output: {out}")
    print(f"Run ID: {payload['runId']}")
    print(f"Stage: {payload['stage']}")
    print(f"Tests: {len(payload['tests'])}")
    return 0


def run_fixtures(fixtures: Path, out: Path, memory: Path | None = None) -> int:
    expected_path = fixtures / "expected_outcomes.json"
    expected = {}
    if expected_path.exists():
        expected = json.loads(expected_path.read_text(encoding="utf-8"))

    failures: list[str] = []
    for fixture in sorted(path for path in fixtures.iterdir() if path.is_dir()):
        target = out / fixture.name
        code = run_analyze(fixture, target, memory)
        if code != 0:
            failures.append(f"{fixture.name}: analyze failed with code {code}")
            continue
        try:
            report = json.loads((target / "avera-report.json").read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            failures.append(f"{fixture.name}: invalid report JSON: {exc}")
            continue
        fixture_expected = expected.get(fixture.name)
        if fixture_expected:
            for key, expected_value in fixture_expected.items():
                actual = report.get(key)
                if actual != expected_value:
                    failures.append(
                        f"{fixture.name}: {key}={actual!r}, expected {expected_value!r}"
                    )

    if failures:
        print("AVERA fixture run failed:")
        for failure in failures:
            print(f"- {failure}")
        return 1
    print("AVERA fixture matrix passed.")
    return 0


def run_gate(
    report: Path,
    max_risk: str | None = None,
    min_confidence_score: float | None = None,
    memory: Path | None = None,
    policy_name: str | None = None,
    policy_file: Path | None = None,
) -> int:
    payload = json.loads(report.read_text(encoding="utf-8"))

    policy = None
    if policy_file is not None:
        policy = load_policy(policy_file)
    elif policy_name is not None:
        policy = load_builtin_policy(policy_name)

    decision = evaluate_gate(
        payload,
        max_allowed_risk=max_risk,
        min_confidence_score=min_confidence_score,
        policy=policy,
    )

    print("AVERA Gate Decision")
    print(f"Policy: {decision.report_summary['policy_id']}")
    print(f"Status: {decision.status}")
    print(f"Verdict: {decision.report_summary['verdict']}")
    print(f"Risk: {decision.report_summary['risk']}")
    print(f"Confidence score: {decision.report_summary['confidence_score']:.2f}")
    print("Reasons:")
    for reason in decision.reasons:
        print(f"- {reason}")
    if memory is not None:
        append_gate_record(memory, report_path=report, decision=decision)
    return decision.exit_code


def run_memory(path: Path, limit: int) -> int:
    records = load_memory_records(path, limit=max(0, limit))
    summary = summarize_memory(records)

    print("AVERA Engineering Memory")
    print(f"Ledger: {path}")
    print(f"Records shown: {summary['total_records']}")
    print(f"By type: {summary['by_type']}")
    print(f"By verdict: {summary['by_verdict']}")
    print(f"By risk: {summary['by_risk']}")
    print(f"By gate status: {summary['by_gate_status']}")

    if records:
        print("Newest records:")
        for record in records:
            label = record.get("record_type", "unknown")
            verdict = record.get("verdict") or "unknown"
            risk = record.get("risk") or "unknown"
            gate_status = record.get("gate_status")
            suffix = f", gate {gate_status}" if gate_status else ""
            print(f"- {record.get('timestamp_utc')}: {label}, {verdict}, {risk}{suffix}")
    return 0


def run_traceability(report: Path, memory: Path, out: Path, memory_limit: int) -> int:
    report_payload = json.loads(report.read_text(encoding="utf-8"))
    memory_records = load_memory_records(memory, limit=max(0, memory_limit))
    index = build_traceability_index(report_payload, memory_records)
    write_json_report(index, out)

    summary = index["summary"]
    print("AVERA Traceability Index")
    print(f"Report: {report}")
    print(f"Memory: {memory}")
    print(f"Output: {out}")
    print(f"Components: {summary['component_count']}")
    print(f"Requirements: {summary['requirement_count']}")
    print(f"Tests: {summary['test_count']}")
    print(f"Failures: {summary['failure_count']}")
    print(f"Memory analysis records: {summary['memory_analysis_records']}")
    print(f"Memory gate records: {summary['memory_gate_records']}")
    return 0


def run_decision(
    report: Path,
    gate: Path | None,
    traceability: Path | None,
    out: Path,
    gate_policy: GatePolicy | None = None,
) -> int:
    report_payload = json.loads(report.read_text(encoding="utf-8"))
    gate_payload = json.loads(gate.read_text(encoding="utf-8")) if gate else None
    if gate_policy is not None:
        gate_payload = {"status": evaluate_gate(report_payload, policy=gate_policy).status}
    traceability_payload = (
        json.loads(traceability.read_text(encoding="utf-8")) if traceability else None
    )
    decision = evaluate_decision(
        report=report_payload,
        gate=gate_payload,
        traceability=traceability_payload,
    )
    write_json_report(decision, out)

    print("AVERA Decision")
    print(f"Report: {report}")
    print(f"Output: {out}")
    print(f"Action: {decision['action']}")
    print(f"Category: {decision['category']}")
    print(f"Priority: {decision['priority']}")
    print(f"Owner: {decision['owner']}")
    return 0


def run_pack(
    workspace: Path,
    report: Path,
    markdown: Path | None,
    graph: Path | None,
    memory: Path | None,
    traceability: Path | None,
    decision: Path | None,
    trend: Path | None,
    out: Path,
    manifest_out: Path | None = None,
    audit_log: Path | None = None,
) -> int:
    report_payload = json.loads(report.read_text(encoding="utf-8"))
    graph_payload = json.loads(graph.read_text(encoding="utf-8")) if graph and graph.exists() else None
    memory_records = load_memory_records(memory) if memory and memory.exists() else []
    traceability_payload = (
        json.loads(traceability.read_text(encoding="utf-8"))
        if traceability and traceability.exists()
        else None
    )
    decision_payload = (
        json.loads(decision.read_text(encoding="utf-8"))
        if decision and decision.exists()
        else None
    )
    trend_payload = (
        json.loads(trend.read_text(encoding="utf-8"))
        if trend and trend.exists()
        else None
    )

    pack = build_workspace_pack(
        workspace=workspace,
        report=report_payload,
        report_path=report,
        markdown_path=markdown,
        graph=graph_payload,
        graph_path=graph,
        memory_records=memory_records,
        memory_path=memory,
        traceability=traceability_payload,
        traceability_path=traceability,
        decision=decision_payload,
        decision_path=decision,
        trend=trend_payload,
        trend_path=trend,
    )
    write_workspace_pack(pack, out)

    # Emit the formal Evidence Manifest binding the run's artifacts (including the
    # workspace pack just written) under one content-addressed integrity root.
    manifest_path = manifest_out or (out.parent / "avera-evidence-manifest.json")
    manifest = build_evidence_manifest(
        workspace=workspace,
        artifacts={
            "report": (report_payload, report),
            "graph": (graph_payload, graph),
            "traceability": (traceability_payload, traceability),
            "decision": (decision_payload, decision),
            "trend": (trend_payload, trend),
            "workspace_pack": (pack, out),
        },
    )
    write_evidence_manifest(manifest, manifest_path)

    # Bind the manifest's integrity root into the immutable, hash-chained audit
    # log. This is the anchor a regulated sign-off later references.
    audit_log_path = audit_log or (out.parent / "avera-audit.jsonl")
    audit_record = record_manifest_in_audit_log(
        manifest, audit_log_path, manifest_path=manifest_path
    )

    print("AVERA Workspace Pack")
    print(f"Workspace: {workspace}")
    print(f"Output: {out}")
    print(f"Artifacts: {pack['manifest']['artifact_count']}")
    print(f"Missing: {pack['manifest']['missing_artifacts']}")
    print("AVERA Evidence Manifest")
    print(f"Manifest: {manifest_path}")
    print(f"Integrity root: {manifest.integrity_root}")
    print(f"Complete: {manifest.completeness['complete']}")
    print("AVERA Audit Log")
    print(f"Audit log: {audit_log_path}")
    print(f"Audit event: {audit_record.event} (seq {audit_record.seq})")
    print(f"Audit record hash: {audit_record.self_hash}")
    return 0


def run_trend(memory: Path, traceability: Path | None, out: Path, memory_limit: int) -> int:
    memory_records = load_memory_records(memory, limit=max(0, memory_limit))
    traceability_payload = (
        json.loads(traceability.read_text(encoding="utf-8"))
        if traceability and traceability.exists()
        else None
    )
    trend = build_trend_index(memory_records, traceability_payload)
    write_json_report(trend, out)

    summary = trend["summary"]
    print("AVERA Trend Index")
    print(f"Memory: {memory}")
    print(f"Output: {out}")
    print(f"Memory records: {summary['memory_record_count']}")
    print(f"Components tracked: {summary['component_count']}")
    print(f"Requirements tracked: {summary['requirement_count']}")
    print(f"Tests tracked: {summary['test_count']}")
    return 0


def run_validate_artifact(artifact: str, path: Path, bundle: bool) -> int:
    payload = json.loads(path.read_text(encoding="utf-8"))
    result = validate_bundle(payload) if bundle else validate_artifact(artifact, payload)

    print("AVERA Artifact Validation")
    print(f"Artifact: {artifact}")
    print(f"Path: {path}")
    print(f"OK: {result.ok}")
    if result.errors:
        print("Errors:")
        for error in result.errors:
            print(f"- {error}")
    if result.warnings:
        print("Warnings:")
        for warning in result.warnings:
            print(f"- {warning}")
    return 0 if result.ok else 1


def run_demo_refresh(
    project: Path,
    report_out: Path,
    memory: Path,
    traceability_out: Path,
    decision_out: Path,
    trend_out: Path,
    pack_out: Path,
    memory_limit: int,
    gate_policy: GatePolicy | None = None,
) -> int:
    analyze_code = run_analyze(project, report_out, memory)
    if analyze_code != 0:
        return analyze_code

    report_path = report_out / "avera-report.json"
    markdown_path = report_out / "avera-report.md"
    graph_path = report_out / "avera-evidence-graph.json"

    traceability_code = run_traceability(report_path, memory, traceability_out, memory_limit)
    if traceability_code != 0:
        return traceability_code

    if gate_policy is None:
        decision_code = run_decision(report_path, None, traceability_out, decision_out)
    else:
        decision_code = run_decision(
            report_path, None, traceability_out, decision_out, gate_policy=gate_policy
        )
    if decision_code != 0:
        return decision_code

    trend_code = run_trend(memory, traceability_out, trend_out, memory_limit)
    if trend_code != 0:
        return trend_code

    pack_code = run_pack(
        project,
        report_path,
        markdown_path,
        graph_path,
        memory,
        traceability_out,
        decision_out,
        trend_out,
        pack_out,
    )
    if pack_code != 0:
        return pack_code

    manifest_out = pack_out.parent / "avera-evidence-manifest.json"
    audit_log_out = pack_out.parent / "avera-audit.jsonl"

    print("AVERA Demo Refresh")
    print(f"Project: {project}")
    print(f"Report dir: {report_out}")
    print(f"Traceability: {traceability_out}")
    print(f"Decision: {decision_out}")
    print(f"Trend: {trend_out}")
    print(f"Workspace pack: {pack_out}")
    print(f"Evidence manifest: {manifest_out}")
    print(f"Audit log: {audit_log_out}")
    return 0


def _truthy(value: object) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def canonical_artifact_paths(output: Path, memory: Path | None = None) -> dict[str, Path]:
    """Return the canonical artifact path map for an output directory."""

    output = Path(output)
    return {
        "report": output / "avera-report.json",
        "markdown": output / "avera-report.md",
        "graph": output / "avera-evidence-graph.json",
        "traceability": output / "avera-traceability-index.json",
        "decision": output / "avera-decision.json",
        "trend": output / "avera-trend-index.json",
        "workspace_pack": output / "avera-workspace-pack.json",
        "manifest": output / "avera-evidence-manifest.json",
        "audit_log": output / "avera-audit.jsonl",
        "memory": memory or (output / "avera-memory.jsonl"),
    }


def produce_canonical_artifacts(
    project: Path,
    output: Path,
    *,
    memory: Path | None = None,
    memory_limit: int = 500,
    gate_policy: GatePolicy | None = None,
) -> tuple[int, dict[str, Path]]:
    """Run the full evidence pipeline into ``output``; return (exit_code, paths).

    Single source of truth for the canonical artifact set, reused by the GitHub
    Action (`run_action`) and the REST API. No fail-on-* semantics here — the
    caller decides how to interpret the produced report. Pass the ``gate_policy``
    the caller gates with, so the decision artifact records the same gate status.
    """
    paths = canonical_artifact_paths(output, memory)
    code = run_demo_refresh(
        project,
        Path(output),
        paths["memory"],
        paths["traceability"],
        paths["decision"],
        paths["trend"],
        paths["workspace_pack"],
        memory_limit,
        gate_policy=gate_policy,
    )
    return code, paths


def run_action(
    project: Path,
    output: Path,
    *,
    memory: Path | None = None,
    policy_name: str | None = None,
    policy_file: Path | None = None,
    fail_on_release_blocking: object = "true",
    fail_on_regression: object = "false",
    fail_on_gate: object = "true",
    expected_verdict: str = "",
    github_output: Path | None = None,
) -> int:
    """Run the full evidence pipeline for CI and emit canonical artifacts + outputs.

    Produces every canonical artifact under ``output`` and writes CI outputs
    (verdict, risk, confidence, gate_status, report_path, manifest_path,
    integrity_root, audit_log_path). Returns a non-zero exit code when a fail
    condition or an expected-verdict assertion is triggered — outputs are always
    emitted first so the CI step can surface them even on failure.
    """
    output = Path(output)
    policy = DEFAULT_GATE_POLICY
    if policy_file is not None:
        try:
            policy = load_policy(policy_file)
        except (OSError, ValueError) as exc:
            print(f"AVERA Action: cannot use policy {policy_file}: {exc}", file=sys.stderr)
            return 2
    elif policy_name:
        policy = load_builtin_policy(policy_name)
    refresh_code, paths = produce_canonical_artifacts(
        project, output, memory=memory, gate_policy=policy
    )
    report_path = paths["report"]
    manifest_path = paths["manifest"]
    audit_log_path = paths["audit_log"]
    if refresh_code != 0:
        print(f"AVERA Action: pipeline failed with exit code {refresh_code}", file=sys.stderr)
        return refresh_code

    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}

    verdict = str(report.get("verdict") or "")
    risk = str(report.get("risk") or "")
    confidence = str(report.get("confidence") or "")
    integrity_root = str(manifest.get("integrity_root") or "")

    gate_decision = evaluate_gate(report, policy=policy)
    gate_status = gate_decision.status

    outputs = {
        "verdict": verdict,
        "risk": risk,
        "confidence": confidence,
        "gate_status": gate_status,
        "report_path": str(report_path),
        "manifest_path": str(manifest_path),
        "integrity_root": integrity_root,
        "audit_log_path": str(audit_log_path),
    }

    _emit_action_outputs(outputs, github_output)

    print("AVERA Action")
    print(f"Policy: {policy.policy_id}")
    for key, value in outputs.items():
        print(f"{key}: {value}")

    # Fail conditions (outputs already emitted).
    #
    # The deterministic gate decision drives the result by default: the action can
    # never advertise gate_status=block/review while exiting 0. Set fail_on_gate=
    # false for an advisory run that only reports. The fail_on_* flags below remain
    # explicit overrides that can still force a hard failure.
    exit_code = 0
    if _truthy(fail_on_gate) and gate_status in {"block", "review"}:
        exit_code = gate_decision.exit_code
        print(
            f"AVERA Action: gate status {gate_status!r} fails the build (fail_on_gate).",
            file=sys.stderr,
        )
        for reason in gate_decision.reasons:
            print(f"- {reason}", file=sys.stderr)
    if expected_verdict and verdict != expected_verdict:
        print(
            f"AVERA Action: expected verdict {expected_verdict!r} but got {verdict!r}",
            file=sys.stderr,
        )
        exit_code = 1
    if _truthy(fail_on_regression) and verdict == "confirmed_regression":
        print("AVERA Action: failing on confirmed_regression (fail_on_regression).", file=sys.stderr)
        exit_code = 1
    if _truthy(fail_on_release_blocking) and risk == "release_blocking":
        print("AVERA Action: failing on release_blocking risk (fail_on_release_blocking).", file=sys.stderr)
        exit_code = 1
    return exit_code


def _emit_action_outputs(outputs: dict[str, str], github_output: Path | None) -> None:
    target = github_output
    if target is None:
        env_path = os.environ.get("GITHUB_OUTPUT")
        target = Path(env_path) if env_path else None
    if target is None:
        return
    lines = [f"{key}={value}" for key, value in outputs.items()]
    with Path(target).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def run_query(traceability: Path, kind: str, value: str) -> int:
    payload = json.loads(traceability.read_text(encoding="utf-8"))
    handlers = {
        "component": query_component,
        "requirement": query_requirement,
        "test": query_test,
        "risk": query_risk,
        "gate": query_gate_status,
    }
    result = handlers[kind](payload, value)

    print("AVERA Query")
    print(f"Traceability: {traceability}")
    print(f"Kind: {kind}")
    print(f"Value: {value}")
    if result is None:
        print("Match: none")
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def _read_optional_text(path: Path) -> str | None:
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8").strip()
    return text or None


def _attach_signal_summary(project: Path, report_payload: dict[str, object]) -> None:
    signal_trace_path = project / "signal_trace.csv"
    if not signal_trace_path.exists():
        return
    signal_points = load_signal_trace(signal_trace_path)
    report_payload["signal_trace_points"] = len(signal_points)
    report_payload["signal_summary"] = summarize_signal_trace(signal_points)


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "analyze":
        raise SystemExit(run_analyze(args.project, args.out, args.memory))
    if args.command == "check":
        raise SystemExit(
            run_check(
                args.baseline, args.current, args.policy, args.as_json,
                args.github_output, args.report_only, args.waivers,
                args.require_signed_waivers,
            )
        )
    if args.command == "sign-waivers":
        raise SystemExit(run_sign_waivers(args.file, args.test))
    if args.command == "waivers":
        raise SystemExit(run_waivers(args.baseline, args.current, args.out))
    if args.command == "adapt-junit":
        raise SystemExit(run_adapt_junit(args.input, args.out, args.run_id, args.stage))
    if args.command == "adapt-simulation":
        raise SystemExit(run_adapt_simulation(args.input, args.out, args.run_id, args.stage))
    if args.command == "adapt-requirements":
        raise SystemExit(run_adapt_requirements(args.input, args.out))
    if args.command == "adapt-logs":
        raise SystemExit(run_adapt_logs(args.input, args.out, args.run_id, args.stage))
    if args.command == "validate-workspace":
        raise SystemExit(run_validate_workspace(args.project))
    if args.command == "run-fixtures":
        raise SystemExit(run_fixtures(args.fixtures, args.out, args.memory))
    if args.command == "gate":
        raise SystemExit(
            run_gate(
                args.report,
                args.max_risk,
                args.min_confidence_score,
                args.memory,
                args.policy,
                args.policy_file,
            )
        )
    if args.command == "memory":
        raise SystemExit(run_memory(args.path, args.limit))
    if args.command == "traceability":
        raise SystemExit(
            run_traceability(
                args.report,
                args.memory,
                args.out,
                args.memory_limit,
            )
        )
    if args.command == "decision":
        raise SystemExit(
            run_decision(
                args.report,
                args.gate,
                args.traceability,
                args.out,
            )
        )
    if args.command == "pack":
        raise SystemExit(
            run_pack(
                args.workspace,
                args.report,
                args.markdown,
                args.graph,
                args.memory,
                args.traceability,
                args.decision,
                args.trend,
                args.out,
                args.manifest_out,
                args.audit_log,
            )
        )
    if args.command == "query":
        raise SystemExit(run_query(args.traceability, args.kind, args.value))
    if args.command == "trend":
        raise SystemExit(run_trend(args.memory, args.traceability, args.out, args.memory_limit))
    if args.command == "validate-artifact":
        raise SystemExit(run_validate_artifact(args.artifact, args.path, args.bundle))
    if args.command == "demo-refresh":
        raise SystemExit(
            run_demo_refresh(
                args.project,
                args.report_out,
                args.memory,
                args.traceability_out,
                args.decision_out,
                args.trend_out,
                args.pack_out,
                args.memory_limit,
            )
        )
    if args.command == "action-run":
        raise SystemExit(
            run_action(
                args.project,
                args.output,
                memory=args.memory,
                policy_name=args.policy,
                policy_file=args.policy_file,
                fail_on_release_blocking=args.fail_on_release_blocking,
                fail_on_regression=args.fail_on_regression,
                fail_on_gate=args.fail_on_gate,
                expected_verdict=args.expected_verdict,
                github_output=args.github_output,
            )
        )

    parser.error(f"Unknown command: {args.command}")
