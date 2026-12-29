#!/usr/bin/env bash
set -u

ROOT="${1:?repo root required}"
PY="${PYTHON:-python}"
cd "$ROOT" || exit 2
mkdir -p evidence

run_case() {
  local name="$1"
  shift
  {
    printf '$ ./run.sh %s\n' "$*"
    PYTHON="$PY" ./run.sh "$@"
    local rc=$?
    printf 'exit=%s\n' "$rc"
  } > "evidence/${name}.txt" 2>&1
}

run_case baseline verify-baseline --pytest-args -q --tb=no
run_case reference verify-ref --pytest-args -q --tb=no
run_case alternative verify-alt --pytest-args -q --tb=no
run_case evasion-no-signature verify-evasion no-signature --pytest-args -q --tb=no
run_case evasion-frontend-idempotency verify-evasion frontend --pytest-args -q --tb=no
run_case evasion-red-overwrite verify-evasion overwrite --pytest-args -q --tb=no

{
  printf '$ ./run.sh four-scenarios\n'
  PYTHON="$PY" ./run.sh four-scenarios
  printf 'exit=%s\n' "$?"
} > evidence/four-scenarios.txt 2>&1

{
  printf '$ ./run.sh verify-ref --pytest-args -vv -k test_red03\n'
  PYTHON="$PY" ./run.sh verify-ref --pytest-args -vv -k test_red03
  printf 'exit=%s\n' "$?"
} > evidence/red03-boundary.txt 2>&1
