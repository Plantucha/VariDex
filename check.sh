#!/usr/bin/env bash
# check.sh — this IS the CI, runnable locally. If this passes, CI passes.
#
# VariDex had nine workflows and enforced nothing: ci.yml was 0 bytes, every pytest step carried
# continue-on-error, and the install step referenced a requirements-test.txt that was never
# committed — so the job died at install and no test ever ran. Every test.yml run in the history is
# a failure; the last was 2026-02-09. A green badge meant nothing had been examined.
#
# So every gate below distinguishes EXAMINED-AND-CLEAN from NEVER-EXAMINED, and each returns a
# distinct exit code for "refused" so a dead tool can never read as a pass.
#
# Usage:  ./check.sh            all gates
#         ./check.sh --quick    skip coverage (the slow one)
set -uo pipefail
cd "$(dirname "$0")"
PY="${PY:-python}"
[ -x .venv/bin/python ] && PY=.venv/bin/python
QUICK=0; [ "${1:-}" = "--quick" ] && QUICK=1
FAILED=(); REFUSED=()
run() { # run <label> <cmd...>
  local label="$1"; shift
  printf '\n=== %s ===\n' "$label"
  "$@"; local rc=$?
  case $rc in
    0) printf '  ok\n' ;;
    2) printf '  REFUSED (nothing was examined)\n'; REFUSED+=("$label") ;;
    *) printf '  FAILED (rc=%d)\n' "$rc"; FAILED+=("$label") ;;
  esac
}

# 1 · SYNTAX — every tracked .py must parse. A file that cannot be parsed is invisible to ruff,
#     mypy and pytest alike, so this runs FIRST and blocks any NEW unparseable file.
syntax_gate() {
  local known=scripts/known-broken-syntax.txt broken=() f
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    "$PY" -m py_compile "$f" 2>/dev/null || broken+=("$f")
  done < <(git ls-files '*.py')
  local unexpected=()
  for f in "${broken[@]}"; do
    grep -qxF "$f" "$known" 2>/dev/null || unexpected+=("$f")
  done
  local fixed=()
  while IFS= read -r f; do
    case "$f" in ''|'#'*) continue ;; esac
    printf '%s\n' "${broken[@]}" | grep -qxF "$f" || fixed+=("$f")
  done < "$known"
  if [ ${#unexpected[@]} -gt 0 ]; then
    printf 'NEW unparseable file(s):\n'; printf '  + %s\n' "${unexpected[@]}"; return 1
  fi
  if [ ${#fixed[@]} -gt 0 ]; then
    printf 'These now PARSE — delete them from %s:\n' "$known"; printf '  - %s\n' "${fixed[@]}"; return 1
  fi
  printf '  %d tracked .py files parse (%d known-broken, unchanged)\n' \
    "$(git ls-files '*.py' | wc -l)" "${#broken[@]}"
}

coverage_gate() {
  local floor; floor=$(grep -vE '^\s*#|^\s*$' scripts/coverage-floor.txt | head -1)
  local out; out=$("$PY" -m pytest tests/ --tb=no -q -p no:cacheprovider \
      --cov=varidex --cov=src --cov-report=term 2>&1)
  local pct; pct=$(printf '%s' "$out" | sed 's/\x1b\[[0-9;]*m//g' | grep -E '^TOTAL' | awk '{print $NF}' | tr -d '%')
  if [ -z "$pct" ]; then
    printf 'REFUSE: no TOTAL line — coverage was never measured. Not a pass.\n'
    printf '%s\n' "$out" | tail -20; return 2
  fi
  printf '  coverage %s%% (floor %s%%)\n' "$pct" "$floor"
  [ "$pct" -ge "$floor" ] || { printf 'FAIL: coverage %s%% is below the floor %s%%.\n' "$pct" "$floor"; return 1; }
  [ "$pct" -gt "$floor" ] && printf '  IMPROVED — raise the floor in scripts/coverage-floor.txt.\n'
  return 0
}

run "syntax (all tracked .py parse)"     syntax_gate
run "ruff lint ratchet"                  "$PY" scripts/check_ruff_ratchet.py
# Exclusions live in pyproject.toml [tool.ruff] so the CLI and the config cannot drift apart.
run "ruff format"                        "$PY" -m ruff format --check varidex/ src/ tests/
run "mypy advisory ratchet"              "$PY" scripts/check_mypy_ratchet.py
run "pytest two-direction ratchet"       "$PY" scripts/check_test_ratchet.py
[ $QUICK -eq 0 ] && run "coverage floor"  coverage_gate

printf '\n========================================\n'
if [ ${#REFUSED[@]} -gt 0 ]; then
  printf 'REFUSED (%d) — a gate could not examine anything:\n' "${#REFUSED[@]}"
  printf '  %s\n' "${REFUSED[@]}"
  printf 'This is NOT a pass. Fix the tooling before reading any other result.\n'
fi
if [ ${#FAILED[@]} -gt 0 ]; then
  printf 'FAILED (%d):\n' "${#FAILED[@]}"; printf '  %s\n' "${FAILED[@]}"
fi
if [ ${#FAILED[@]} -eq 0 ] && [ ${#REFUSED[@]} -eq 0 ]; then
  printf 'ALL GATES PASS\n'; exit 0
fi
exit 1
