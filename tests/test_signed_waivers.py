"""Signed waivers: only the holder of AVERA_WAIVER_KEY can confirm a removal (issue #22)."""

from __future__ import annotations

import json

import pytest

from avera.cli import build_parser, run_check, run_sign_waivers, run_waivers
from avera.waivers import KEY_ENV

KEY = "k" * 32
OTHER = "o" * 32


@pytest.fixture(autouse=True)
def _no_key(monkeypatch):
    monkeypatch.delenv(KEY_ENV, raising=False)


@pytest.fixture
def pack(tmp_path):
    def junit(name, *tests):
        path = tmp_path / name
        path.write_text(
            "<testsuite>" + "".join(f'<testcase classname="m" name="{t}"/>' for t in tests) + "</testsuite>",
            encoding="utf-8",
        )
        return path

    waivers = tmp_path / "w.json"
    entry = {"test": "m.gone", "reason": "Причина", "approved_by": "mikheil"}
    waivers.write_text(
        json.dumps({"schema_version": "avera.waivers.v0", "removed_tests": [entry]}), encoding="utf-8"
    )
    return junit("b.xml", "keep", "gone"), junit("c.xml", "keep"), waivers


def _check(pack, capsys, signed=True):
    code = run_check(pack[0], pack[1], "general", as_json=True, waivers=pack[2], require_signed_waivers=signed)
    return code, json.loads(capsys.readouterr().out)


def _edit(path, **changes):
    data = json.loads(path.read_text(encoding="utf-8"))
    data["removed_tests"][0].update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def _sign(pack, monkeypatch, capsys, key=KEY, tests=("m.gone",)):
    monkeypatch.setenv(KEY_ENV, key)
    code = run_sign_waivers(pack[2], list(tests))
    capsys.readouterr()
    return code


def test_a_signed_entry_is_accepted(pack, monkeypatch, capsys):
    assert _sign(pack, monkeypatch, capsys) == 0
    code, payload = _check(pack, capsys)
    assert code == 0
    assert payload["waivers_signatures_required"] is True
    assert payload["unverified_waivers"] == []
    assert payload["waived_removed_tests"][0]["test"] == "m.gone"


def test_an_unsigned_entry_has_no_effect(pack, monkeypatch, capsys):
    monkeypatch.setenv(KEY_ENV, KEY)
    code, payload = _check(pack, capsys)
    assert code == 2
    assert payload["unverified_waivers"] == ["m.gone"]
    assert payload["missing_passing_tests"] == ["m.gone"]
    assert payload["unused_waivers"] == []


@pytest.mark.parametrize("change", [{"reason": "Other"}, {"approved_by": "agent"}, {"signature": "hmac-sha256:" + "0" * 64}])
def test_a_changed_entry_loses_its_signature(pack, monkeypatch, capsys, change):
    _sign(pack, monkeypatch, capsys)
    _edit(pack[2], **change)
    assert _check(pack, capsys)[0] == 2


def test_a_signature_cannot_be_moved_to_another_test(pack, monkeypatch, capsys):
    _edit(pack[2], test="m.other")
    _sign(pack, monkeypatch, capsys, tests=["m.other"])
    _edit(pack[2], test="m.gone")
    assert _check(pack, capsys)[0] == 2


def test_a_signature_made_with_another_key_is_rejected(pack, monkeypatch, capsys):
    _sign(pack, monkeypatch, capsys, key=OTHER)
    monkeypatch.setenv(KEY_ENV, KEY)
    assert _check(pack, capsys)[0] == 2


@pytest.mark.parametrize("key", [None, ""])
def test_without_the_key_nothing_is_confirmed(pack, monkeypatch, capsys, key):
    # A pull request from a fork does not see the secret.
    _sign(pack, monkeypatch, capsys)
    monkeypatch.delenv(KEY_ENV) if key is None else monkeypatch.setenv(KEY_ENV, key)
    code, payload = _check(pack, capsys)
    assert code == 2
    assert payload["unverified_waivers"] == ["m.gone"]
    run_check(*pack[:2], "general", as_json=False, waivers=pack[2], require_signed_waivers=True)
    assert f"{KEY_ENV} is not set" in capsys.readouterr().out


def test_without_the_key_a_healthy_change_still_passes(pack, capsys):
    code = run_check(pack[0], pack[0], "general", as_json=False, waivers=pack[2], require_signed_waivers=True)
    assert code == 0


def test_a_key_alone_turns_the_requirement_on(pack, monkeypatch, capsys):
    monkeypatch.setenv(KEY_ENV, KEY)
    assert _check(pack, capsys, signed=False)[0] == 2


def test_without_key_and_requirement_the_file_works_unsigned(pack, capsys):
    code, payload = _check(pack, capsys, signed=False)
    assert code == 0
    assert payload["waivers_signatures_required"] is False


def test_a_short_key_is_refused(pack, monkeypatch, capsys):
    # Signatures are public, so a guessable key could be found offline.
    monkeypatch.setenv(KEY_ENV, "k" * 31)
    before = pack[2].read_text(encoding="utf-8")
    assert run_sign_waivers(pack[2], ["m.gone"]) == 2
    assert pack[2].read_text(encoding="utf-8") == before
    assert run_check(*pack[:2], "general", as_json=False, waivers=pack[2]) == 2
    captured = capsys.readouterr()
    assert "at least 32" in captured.err
    assert "k" * 31 not in captured.err + captured.out


def test_signing_needs_the_key(pack, capsys):
    assert run_sign_waivers(pack[2], ["m.gone"]) == 2
    assert f"{KEY_ENV} is not set" in capsys.readouterr().err


def test_only_named_entries_are_signed(pack, monkeypatch, capsys):
    data = json.loads(pack[2].read_text(encoding="utf-8"))
    data["removed_tests"].append({"test": "m.sneaky", "reason": "x", "approved_by": "mikheil"})
    pack[2].write_text(json.dumps(data), encoding="utf-8")
    assert _sign(pack, monkeypatch, capsys) == 0
    entries = json.loads(pack[2].read_text(encoding="utf-8"))["removed_tests"]
    assert ["signature" in entry for entry in entries] == [True, False]


@pytest.mark.parametrize("change", [{"reason": ""}, {"approved_by": ""}])
def test_an_incomplete_entry_cannot_be_signed(pack, monkeypatch, capsys, change):
    _edit(pack[2], **change)
    before = pack[2].read_text(encoding="utf-8")
    assert _sign(pack, monkeypatch, capsys) == 2
    assert pack[2].read_text(encoding="utf-8") == before


def test_an_unknown_test_cannot_be_signed(pack, monkeypatch, capsys):
    assert _sign(pack, monkeypatch, capsys, tests=["m.gone", "m.typo"]) == 2
    assert "signature" not in pack[2].read_text(encoding="utf-8")


def test_signing_shows_what_was_signed(pack, monkeypatch, capsys):
    monkeypatch.setenv(KEY_ENV, KEY)
    run_sign_waivers(pack[2], ["m.gone"])
    out = capsys.readouterr().out
    assert "- m.gone: Причина (mikheil)" in out
    assert KEY not in out + pack[2].read_text(encoding="utf-8")


def test_adding_new_entries_keeps_signatures(pack, monkeypatch, capsys, tmp_path):
    _sign(pack, monkeypatch, capsys)
    base = tmp_path / "b2.xml"
    base.write_text(
        '<testsuite><testcase classname="m" name="keep"/><testcase classname="m" name="lost"/></testsuite>',
        encoding="utf-8",
    )
    run_waivers(base, pack[1], pack[2])
    capsys.readouterr()
    assert _check(pack, capsys)[0] == 0


def test_a_signature_does_not_waive_a_failure(pack, monkeypatch, capsys):
    _sign(pack, monkeypatch, capsys)
    pack[1].write_text(
        '<testsuite><testcase classname="m" name="keep"/>'
        '<testcase classname="m" name="gone"><failure/></testcase></testsuite>',
        encoding="utf-8",
    )
    assert _check(pack, capsys)[0] == 1


def test_cli_options():
    parse = build_parser().parse_args
    assert parse(["check", "--baseline", "b", "--current", "c", "--require-signed-waivers"]).require_signed_waivers
    args = parse(["sign-waivers", "--test", "a", "--test", "b"])
    assert args.test == ["a", "b"]
    with pytest.raises(SystemExit):
        parse(["sign-waivers"])
