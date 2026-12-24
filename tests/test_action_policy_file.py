"""`action-run --policy-file` and the matching `policy_file` input of the Action."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from avera.cli import build_parser, run_action

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "bms-successful-change"
EXAMPLE = ROOT / "examples" / "automotive-require-named-checks.json"
ENTRYPOINT = ROOT / "action-entrypoint.sh"


def test_policy_file_decides_the_gate_and_the_decision(tmp_path, capsys):
    out, outputs = tmp_path / "out", tmp_path / "gh"
    code = run_action(FIXTURE, out, policy_file=EXAMPLE, github_output=outputs)
    assert code == 2
    assert "gate_status=review" in outputs.read_text(encoding="utf-8").splitlines()
    decision = json.loads((out / "avera-decision.json").read_text(encoding="utf-8"))
    assert decision["release_recommendation"] == "manual_review_required"
    assert "Policy: automotive.require-named-checks.example" in capsys.readouterr().out


def test_policy_file_takes_precedence_over_a_builtin_policy(tmp_path):
    assert run_action(FIXTURE, tmp_path / "a", policy_name="automotive") == 0
    assert run_action(FIXTURE, tmp_path / "b", policy_name="automotive", policy_file=EXAMPLE) == 2


def test_gate_reasons_are_printed(tmp_path, capsys):
    run_action(FIXTURE, tmp_path / "out", policy_file=EXAMPLE)
    assert "names check BMS-HIL-FASTCHARGE-07: no result" in capsys.readouterr().err


@pytest.mark.parametrize("content", [None, "not json", '{"policy_id": "x"}'])
def test_unusable_policy_file_stops_before_any_artifact(tmp_path, capsys, content):
    policy, out = tmp_path / "policy.json", tmp_path / "out"
    if content is not None:
        policy.write_text(content, encoding="utf-8")
    assert run_action(FIXTURE, out, policy_file=policy) == 2
    assert "cannot use policy" in capsys.readouterr().err
    assert not out.exists()


def test_cli_accepts_policy_file():
    args = build_parser().parse_args(["action-run", "--project", "p", "--policy-file", "my policy.json"])
    assert args.policy_file == Path("my policy.json")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX shell entrypoint")
class TestEntrypoint:
    def _run(self, tmp_path, **inputs):
        stub = tmp_path / "bin" / "python"
        stub.parent.mkdir()
        stub.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done\n', encoding="utf-8")
        stub.chmod(0o755)
        env = {"PATH": f"{stub.parent}:{os.environ['PATH']}", "GITHUB_WORKSPACE": str(tmp_path)}
        env.update({f"INPUT_{key.upper()}": value for key, value in inputs.items()})
        return subprocess.run(["sh", str(ENTRYPOINT)], env=env, capture_output=True, text=True)

    def test_passes_a_path_with_spaces_as_one_argument(self, tmp_path):
        args = self._run(tmp_path, project_path="pack", policy_file="my policy.json").stdout.splitlines()
        assert args[args.index("--policy-file") + 1] == "my policy.json"

    def test_omits_the_flag_when_the_input_is_empty(self, tmp_path):
        result = self._run(tmp_path, project_path="pack", policy="automotive", policy_file="")
        assert result.returncode == 0
        assert "--policy-file" not in result.stdout.splitlines()
        assert "automotive" in result.stdout.splitlines()

    def test_zero_config_mode_rejects_a_policy_file(self, tmp_path):
        result = self._run(tmp_path, baseline="a.xml", current="b.xml", policy_file="p.json")
        assert result.returncode == 2
        assert "policy_file" in result.stderr
        assert result.stdout == ""


def test_action_metadata_declares_the_input():
    assert "\n  policy_file:\n" in (ROOT / "action.yml").read_text(encoding="utf-8")
