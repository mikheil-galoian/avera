#!/bin/sh
# Thin wrapper around `avera action-run`.
#
# GitHub provides each action input as an INPUT_<NAME> environment variable and
# sets GITHUB_WORKSPACE / GITHUB_OUTPUT. The real logic — emitting all canonical
# artifacts and CI outputs, plus fail conditions — lives in `avera action-run`
# (unit-tested in tests/test_cli_action_run.py).
set -eu

cd "${GITHUB_WORKSPACE:-$PWD}"

# Zero-config mode: two JUnit files in -> verdict + gate out. No evidence pack.
# Triggered when both `baseline` and `current` inputs are provided.
if [ -n "${INPUT_BASELINE:-}" ] && [ -n "${INPUT_CURRENT:-}" ]; then
  if [ -n "${INPUT_POLICY_FILE:-}" ]; then
    echo "AVERA Action error: policy_file needs project_path (full evidence pack); zero-config mode supports only policy." >&2
    exit 2
  fi
  CHECK_POLICY_ARG=""
  if [ -n "${INPUT_POLICY:-}" ]; then
    CHECK_POLICY_ARG="--policy ${INPUT_POLICY}"
  fi
  REPORT_ONLY_ARG=""
  case "${INPUT_REPORT_ONLY:-false}" in
    true|TRUE|1|yes) REPORT_ONLY_ARG="--report-only" ;;
  esac
  # Positional parameters keep a path with spaces as one argument.
  set --
  if [ -n "${INPUT_WAIVERS:-}" ]; then
    set -- --waivers "${INPUT_WAIVERS}"
  fi
  # A typo here must not switch the protection off unnoticed.
  case "${INPUT_REQUIRE_SIGNED_WAIVERS:-false}" in
    true) set -- "$@" --require-signed-waivers ;;
    false) ;;
    *)
      echo "AVERA Action error: require_signed_waivers must be 'true' or 'false'." >&2
      exit 2
      ;;
  esac
  # shellcheck disable=SC2086
  exec python -m avera check \
    --baseline "${INPUT_BASELINE}" \
    --current "${INPUT_CURRENT}" \
    --github-output "${GITHUB_OUTPUT:-/dev/null}" \
    ${CHECK_POLICY_ARG} ${REPORT_ONLY_ARG} "$@"
  # `avera check` exits non-zero when the gate blocks -> fails the CI step.
fi

if [ -z "${INPUT_PROJECT_PATH:-}" ]; then
  echo "AVERA Action error: provide either baseline+current (zero-config) or project_path (full evidence pack)." >&2
  exit 2
fi

if [ -n "${INPUT_WAIVERS:-}" ]; then
  echo "AVERA Action error: waivers works only in zero-config mode (baseline+current)." >&2
  exit 2
fi

POLICY_ARG=""
if [ -n "${INPUT_POLICY:-}" ]; then
  POLICY_ARG="--policy ${INPUT_POLICY}"
fi

# Positional parameters keep a path with spaces as one argument.
set --
if [ -n "${INPUT_POLICY_FILE:-}" ]; then
  set -- --policy-file "${INPUT_POLICY_FILE}"
fi

# shellcheck disable=SC2086
exec python -m avera action-run \
  --project "${INPUT_PROJECT_PATH}" \
  --output "${INPUT_OUTPUT_PATH:-avera-reports}" \
  --fail-on-release-blocking "${INPUT_FAIL_ON_RELEASE_BLOCKING:-true}" \
  --fail-on-regression "${INPUT_FAIL_ON_REGRESSION:-false}" \
  --fail-on-gate "${INPUT_FAIL_ON_GATE:-true}" \
  --expected-verdict "${INPUT_EXPECTED_VERDICT:-}" \
  ${POLICY_ARG} "$@"
