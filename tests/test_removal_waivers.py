"""`avera-waivers.json`: a person confirms that a test was removed on purpose (issue #22)."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from avera.cli import build_parser, run_check, run_waivers
from avera.evidence.check_envelope import verify_check_envelope
from avera.waivers import WaiverError, load_waivers

ROOT = Path(__file__).resolve().parents[1]


def _junit(path: Path, **tests: str) -> Path:
    cases = []
    for name, status in tests.items():
        name = name.replace("__", "[").replace("_END", "]")
        cases.append(f'<testcase classname="m" name="{name}">{"" if status == "ok" else f"<{status}/>"}</testcase>')
    path.write_text(f"<testsuite>{''.join(cases)}</testsuite>", encoding="utf-8")
    return path


def _entry(test="m.gone", reason="Feature dropped", approved_by="mikheil", **extra):
    return {"test": test, "reason": reason, "approved_by": approved_by, **extra}


def _file(path: Path, *entries) -> Path:
    path.write_text(
        json.dumps({"schema_version": "avera.waivers.v0", "removed_tests": list(entries)}), encoding="utf-8"
    )
    return path


@pytest.fixture(autouse=True)
def _no_key(monkeypatch):
    monkeypatch.delenv("AVERA_WAIVER_KEY", raising=False)


@pytest.fixture
def runs(tmp_path):
    return (
        _junit(tmp_path / "base.xml", keep="ok", gone="ok"),
        _junit(tmp_path / "curr.xml", keep="ok"),
    )


def _check(runs, waivers, capsys):
    code = run_check(*runs, "general", as_json=True, waivers=waivers)
    return code, json.loads(capsys.readouterr().out)


def test_a_confirmed_removal_passes_and_stays_visible(runs, tmp_path, capsys):
    waivers = _file(tmp_path / "w.json", _entry())
    code, payload = _check(runs, waivers, capsys)
    assert (code, payload["verdict"]) == (0, "expected_change")
    assert payload["missing_passing_tests"] == []
    assert payload["waived_removed_tests"] == [_entry()]
    assert payload["unused_waivers"] == payload["incomplete_waivers"] == []

    assert run_check(*runs, "general", as_json=False, waivers=waivers) == 0
    out = capsys.readouterr().out
    assert "Removed on purpose, confirmed in the waivers file (1):\n- m.gone: Feature dropped (mikheil)" in out


def test_without_the_file_the_removal_still_needs_review(runs, capsys):
    code, payload = _check(runs, None, capsys)
    assert code == 2
    assert payload["missing_passing_tests"] == ["m.gone"]
    assert payload["waived_removed_tests"] == []


@pytest.mark.parametrize("field", ["reason", "approved_by"])
@pytest.mark.parametrize("value", ["", "  \n"])
def test_an_entry_without_reason_or_name_has_no_effect(runs, tmp_path, capsys, field, value):
    code, payload = _check(runs, _file(tmp_path / "w.json", _entry(**{field: value})), capsys)
    assert code == 2
    assert payload["incomplete_waivers"] == ["m.gone"]
    assert payload["missing_passing_tests"] == ["m.gone"]


@pytest.mark.parametrize("test", ["m.*", "m", "*", "gone", "M.GONE", "m.gone[1]"])
def test_only_the_exact_test_is_confirmed(runs, tmp_path, capsys, test):
    code, payload = _check(runs, _file(tmp_path / "w.json", _entry(test)), capsys)
    assert code == 2
    assert payload["unused_waivers"] == [test]


def test_other_missing_tests_still_need_review(tmp_path, capsys):
    base = _junit(tmp_path / "b.xml", keep="ok", gone="ok", lost="ok")
    code, payload = _check((base, _junit(tmp_path / "c.xml", keep="ok")), _file(tmp_path / "w.json", _entry()), capsys)
    assert code == 2
    assert payload["missing_passing_tests"] == ["m.lost"]


def test_one_entry_covers_all_cases_of_a_test(tmp_path, capsys):
    base = _junit(tmp_path / "b.xml", keep="ok", gone__1_END="ok", gone__2_END="ok")
    code, _ = _check((base, _junit(tmp_path / "c.xml", keep="ok")), _file(tmp_path / "w.json", _entry()), capsys)
    assert code == 0


def test_a_failure_is_never_confirmed(tmp_path, capsys):
    base = _junit(tmp_path / "b.xml", keep="ok", gone="ok")
    code, payload = _check((base, _junit(tmp_path / "c.xml", keep="ok", gone="failure")), _file(tmp_path / "w.json", _entry()), capsys)
    assert (code, payload["verdict"]) == (1, "confirmed_regression")
    assert payload["unused_waivers"] == ["m.gone"]


def test_failing_cases_of_a_confirmed_test_still_block(tmp_path, capsys):
    base = _junit(tmp_path / "b.xml", keep="ok", gone__1_END="ok", gone__2_END="ok")
    curr = _junit(tmp_path / "c.xml", keep="ok", gone__1_END="failure")
    assert _check((base, curr), _file(tmp_path / "w.json", _entry()), capsys)[0] == 1


def test_a_skipped_test_is_not_a_removed_one(tmp_path, capsys):
    base = _junit(tmp_path / "b.xml", keep="ok", gone="ok")
    curr = _junit(tmp_path / "c.xml", keep="ok", gone="skipped")
    without, _ = _check((base, curr), None, capsys)
    code, payload = _check((base, curr), _file(tmp_path / "w.json", _entry()), capsys)
    assert code == without
    assert payload["waived_removed_tests"] == []


def test_an_empty_run_is_never_confirmed(tmp_path, capsys):
    base, curr = _junit(tmp_path / "b.xml", gone="ok"), _junit(tmp_path / "c.xml")
    code, payload = _check((base, curr), _file(tmp_path / "w.json", _entry()), capsys)
    assert (code, payload["verdict"]) == (2, "insufficient_evidence")


def test_a_run_in_which_nothing_passes_is_never_confirmed(tmp_path, capsys):
    base, curr = _junit(tmp_path / "b.xml", gone="ok", s="skipped"), _junit(tmp_path / "c.xml", s="skipped")
    assert _check((base, curr), _file(tmp_path / "w.json", _entry()), capsys)[0] == 2


def test_the_evidence_names_the_waivers_file(runs, tmp_path, capsys):
    waivers = _file(tmp_path / "w.json", _entry())
    _, payload = _check(runs, waivers, capsys)
    envelope = payload["evidence"]
    assert envelope["inputs"]["waivers_sha256"] == hashlib.sha256(waivers.read_bytes()).hexdigest()
    assert verify_check_envelope(envelope)
    _, payload = _check(runs, None, capsys)
    assert set(payload["evidence"]["inputs"]) == {"baseline_sha256", "current_sha256"}


def test_a_reason_cannot_add_lines_to_the_output(runs, tmp_path, capsys):
    waivers = _file(tmp_path / "w.json", _entry(reason="ok\n::error::x\x1b[2J", approved_by="a\nGate: pass"))
    run_check(*runs, "general", as_json=False, waivers=waivers)
    assert "- m.gone: ok ::error::x [2J (a Gate: pass)\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    "content",
    [
        None,
        "not json",
        "[]",
        "{}",
        '{"schema_version": "avera.waivers.v1", "removed_tests": []}',
        '{"schema_version": "avera.waivers.v0"}',
        '{"schema_version": "avera.waivers.v0", "removed_tests": {}}',
        '{"schema_version": "avera.waivers.v0", "removed_tests": [], "allow": "all"}',
        '{"schema_version": "avera.waivers.v0", "removed_tests": ["m.gone"]}',
        json.dumps({"schema_version": "avera.waivers.v0", "removed_tests": [_entry(test=" ")]}),
        json.dumps({"schema_version": "avera.waivers.v0", "removed_tests": [_entry(reason=1)]}),
        json.dumps({"schema_version": "avera.waivers.v0", "removed_tests": [_entry(reasons="typo")]}),
        json.dumps({"schema_version": "avera.waivers.v0", "removed_tests": [_entry(), _entry()]}),
    ],
)
def test_an_unusable_file_stops_the_check(runs, tmp_path, capsys, content):
    path = tmp_path / "w.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert run_check(*runs, "general", as_json=False, waivers=path) == 2
    captured = capsys.readouterr()
    assert "cannot use waivers" in captured.err
    assert "Gate" not in captured.out


def test_an_unusable_file_stops_an_advisory_check_too(runs, tmp_path):
    assert run_check(*runs, "general", as_json=False, report_only=True, waivers=tmp_path / "no.json") == 2


def test_waivers_command_lists_removed_tests_for_a_person_to_fill_in(tmp_path, capsys):
    base = _junit(tmp_path / "b.xml", keep="ok", gone__1_END="ok", gone__2_END="ok", lost="ok")
    curr, out = _junit(tmp_path / "c.xml", keep="ok"), tmp_path / "w.json"
    assert run_waivers(base, curr, out) == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data == {
        "schema_version": "avera.waivers.v0",
        "removed_tests": [_entry("m.gone", "", ""), _entry("m.lost", "", "")],
    }
    capsys.readouterr()
    assert _check((base, curr), out, capsys)[0] == 2


def test_waivers_command_keeps_what_a_person_wrote(tmp_path):
    base = _junit(tmp_path / "b.xml", keep="ok", gone="ok", lost="ok")
    curr = _junit(tmp_path / "c.xml", keep="ok")
    out = _file(tmp_path / "w.json", _entry("m.old", "Причина"), _entry())
    assert run_waivers(base, curr, out) == 0
    text = out.read_text(encoding="utf-8")
    assert json.loads(text)["removed_tests"] == [_entry("m.old", "Причина"), _entry(), _entry("m.lost", "", "")]
    assert "Причина" in text


def test_waivers_command_does_not_overwrite_an_unusable_file(runs, tmp_path, capsys):
    out = tmp_path / "w.json"
    out.write_text("not json", encoding="utf-8")
    assert run_waivers(*runs, out) == 2
    assert out.read_text(encoding="utf-8") == "not json"


def test_waivers_command_writes_nothing_when_nothing_is_missing(runs, tmp_path):
    out = tmp_path / "w.json"
    assert run_waivers(runs[0], runs[0], out) == 0
    assert not out.exists()


def test_load_waivers_accepts_an_empty_list(tmp_path):
    assert load_waivers(_file(tmp_path / "w.json")) == []
    with pytest.raises(WaiverError):
        load_waivers(tmp_path / "missing.json")


def test_cli_accepts_the_options():
    args = build_parser().parse_args(["check", "--baseline", "b", "--current", "c", "--waivers", "my w.json"])
    assert args.waivers == Path("my w.json")
    args = build_parser().parse_args(["waivers", "--baseline", "b", "--current", "c"])
    assert args.out == Path("avera-waivers.json")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell entrypoint")
class TestEntrypoint:
    def _run(self, tmp_path, **inputs):
        stub = tmp_path / "bin" / "python"
        stub.parent.mkdir()
        stub.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done\n', encoding="utf-8")
        stub.chmod(0o755)
        env = {"PATH": f"{stub.parent}:{os.environ['PATH']}", "GITHUB_WORKSPACE": str(tmp_path)}
        env.update({f"INPUT_{key.upper()}": value for key, value in inputs.items()})
        return subprocess.run(["sh", str(ROOT / "action-entrypoint.sh")], env=env, capture_output=True, text=True, check=False)

    def test_passes_the_file_to_the_check(self, tmp_path):
        args = self._run(tmp_path, baseline="a.xml", current="b.xml", waivers="my w.json").stdout.splitlines()
        assert args[args.index("--waivers") + 1] == "my w.json"

    @pytest.mark.parametrize(("value", "expected"), [("true", True), ("false", False), ("", False)])
    def test_passes_the_signature_requirement(self, tmp_path, value, expected):
        args = self._run(tmp_path, baseline="a.xml", current="b.xml", require_signed_waivers=value).stdout
        assert ("--require-signed-waivers" in args.splitlines()) is expected

    def test_rejects_an_unclear_signature_requirement(self, tmp_path):
        result = self._run(tmp_path, baseline="a.xml", current="b.xml", require_signed_waivers="ture")
        assert result.returncode == 2
        assert result.stdout == ""

    def test_omits_the_option_when_the_input_is_empty(self, tmp_path):
        result = self._run(tmp_path, baseline="a.xml", current="b.xml", policy="space", waivers="")
        assert result.returncode == 0
        assert "--waivers" not in result.stdout.splitlines()

    def test_full_mode_rejects_the_file(self, tmp_path):
        result = self._run(tmp_path, project_path="pack", waivers="w.json")
        assert result.returncode == 2
        assert "waivers" in result.stderr
        assert result.stdout == ""


def test_action_metadata_declares_the_input():
    assert "\n  waivers:\n" in (ROOT / "action.yml").read_text(encoding="utf-8")
