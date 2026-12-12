#!/usr/bin/env bash
# Thin consumer shim delegating version bumps to carlkidcrypto/shared-workflows/scripts/bump_version.py.
# Configured per repository via release_tools/release_config.json.
set -euo pipefail

SHARED_WORKFLOWS_SHA="${SHARED_WORKFLOWS_SHA:-REPLACE_WITH_40_CHAR_SHA}"
REPO_ROOT=$(git rev-parse --show-toplevel)
PARENT_DIR=$(dirname "$REPO_ROOT")

find_engine() {
    if [[ -n "${SHARED_WORKFLOWS_DIR:-}" && -f "${SHARED_WORKFLOWS_DIR}/scripts/bump_version.py" ]]; then
        printf '%s\n' "${SHARED_WORKFLOWS_DIR}/scripts/bump_version.py"
        return 0
    fi
    if [[ -f "${PARENT_DIR}/shared-workflows/scripts/bump_version.py" ]]; then
        printf '%s\n' "${PARENT_DIR}/shared-workflows/scripts/bump_version.py"
        return 0
    fi
    return 1
}

if ENGINE=$(find_engine); then
    exec python3 "$ENGINE" --repo-root "$REPO_ROOT" "$@"
fi

TMP_ENGINE=$(mktemp "${TMPDIR:-/tmp}/bump_version.XXXXXX.py")
trap 'rm -f "$TMP_ENGINE"' EXIT
curl -fsSL \
    "https://raw.githubusercontent.com/carlkidcrypto/shared-workflows/${SHARED_WORKFLOWS_SHA}/scripts/bump_version.py" \
    -o "$TMP_ENGINE"
exec python3 "$TMP_ENGINE" --repo-root "$REPO_ROOT" "$@"
