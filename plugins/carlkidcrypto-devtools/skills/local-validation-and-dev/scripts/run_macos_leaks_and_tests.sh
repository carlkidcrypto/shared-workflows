#!/usr/bin/env bash
# Run local macOS C++ Meson tests, native `leaks --atExit`, Python build + pytest,
# and optional Sphinx -W inside an isolated repository worktree (e.g., ezsnmp).
#
# Usage:
#   ./run_macos_leaks_and_tests.sh --repo <worktree_path> [--python <python_bin>] [--skip-sphinx]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=env_preflight.sh
source "${SCRIPT_DIR}/env_preflight.sh"

REPO_DIR="$(pwd)"
PYTHON_BIN=""
SKIP_SPHINX=false
LEAK_BINS=(
  test_datatypes
  test_exceptionsbase
  test_helpers
  test_thread_safety
  test_sessionbase
  test_snmpget
  test_snmpwalk
  test_snmpbulkwalk
)

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo)
      REPO_DIR="$2"
      shift 2
      ;;
    --python)
      PYTHON_BIN="$2"
      shift 2
      ;;
    --skip-sphinx)
      SKIP_SPHINX=true
      shift
      ;;
    -h|--help)
      printf 'Usage: %s --repo <worktree_path> [--python <python_bin>] [--skip-sphinx]\n' "$0"
      exit 0
      ;;
    *)
      printf 'Unknown argument: %s\n' "$1" >&2
      exit 2
      ;;
  esac
done

cd "${REPO_DIR}"

if [[ -z "${PYTHON_BIN}" ]]; then
  for candidate in \
    "${REPO_DIR}/python3.14.venv/bin/python" \
    "${REPO_DIR}/.venv/bin/python" \
    "${WORKSPACE_ROOT:-$HOME/Documents/GitHub}/ezsnmp/.venv/bin/python"; do
    if [[ -x "${candidate}" ]]; then
      PYTHON_BIN="${candidate}"
      break
    fi
  done
fi
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3)}"

SNMPD_PID=""
cleanup() {
  if [[ -n "${SNMPD_PID}" ]]; then
    kill "${SNMPD_PID}" 2>/dev/null || true
    wait "${SNMPD_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT

if [[ -f "configs/snmpd.conf" ]]; then
  SNMPD_BIN="$(command -v snmpd)"
  printf 'Starting user-space snmpd (%s) with configs/snmpd.conf...\n' "${SNMPD_BIN}"
  "${SNMPD_BIN}" -C -c configs/snmpd.conf -f -r -Le -m ALL >/tmp/local_validation_snmpd.log 2>&1 &
  SNMPD_PID=$!
  sleep 2
  if ! kill -0 "${SNMPD_PID}" 2>/dev/null; then
    printf 'Error: snmpd failed to start:\n' >&2
    cat /tmp/local_validation_snmpd.log >&2
    exit 1
  fi
fi

if [[ -f "cpp_tests/meson.build" ]]; then
  printf '=== 1. C++ Meson Build & Tests ===\n'
  rm -rf .meson_build_validate
  meson setup .meson_build_validate cpp_tests
  meson compile -C .meson_build_validate
  meson test -C .meson_build_validate --num-processes 1 --print-errorlogs

  if [[ "$(uname -s)" == "Darwin" ]] && command -v leaks >/dev/null 2>&1; then
    printf '=== 2. macOS leaks --atExit ===\n'
    for bin in "${LEAK_BINS[@]}"; do
      if [[ -x ".meson_build_validate/${bin}" ]]; then
        printf '--- leaks --atExit -- %s ---\n' "${bin}"
        leaks --atExit -- ".meson_build_validate/${bin}" >"/tmp/leaks_${bin}.log" 2>&1
        grep -E "Process [0-9]+: .* leaks for" "/tmp/leaks_${bin}.log" || tail -n 5 "/tmp/leaks_${bin}.log"
      fi
    done
  fi
fi

if [[ -f "setup.py" ]]; then
  printf '=== 3. Python Native Build & Pytest (%s) ===\n' "${PYTHON_BIN}"
  "${PYTHON_BIN}" setup.py build_ext --inplace
  "${PYTHON_BIN}" -m pytest -v
fi

if [[ "${SKIP_SPHINX}" == false && -d "sphinx_docs_build/source" ]]; then
  printf '=== 4. Doxygen & Sphinx -W ===\n'
  if [[ -f ".doxygen" ]] && command -v doxygen >/dev/null 2>&1; then
    mkdir -p doxygen_docs_build/doxygen
    doxygen .doxygen >/dev/null 2>&1
  fi
  SPHINX_BIN="$(dirname "${PYTHON_BIN}")/sphinx-build"
  PYTHONPATH="${PWD}" "${SPHINX_BIN}" -b html -W sphinx_docs_build/source sphinx_docs_build/_build/html
fi

printf 'All local validation and leak checks PASSED!\n'
