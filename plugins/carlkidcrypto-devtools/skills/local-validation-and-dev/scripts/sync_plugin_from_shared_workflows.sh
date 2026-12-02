#!/usr/bin/env bash
# Fetch carlkidcrypto/shared-workflows origin/main and sync plugins/carlkidcrypto-devtools
# cleanly into both local Antigravity config roots.
#
# Usage:
#   ./sync_plugin_from_shared_workflows.sh [--shared-dir PATH] [--ref REF]

set -euo pipefail

SHARED_DIR="${WORKSPACE_ROOT:-$HOME/Documents/GitHub}/shared-workflows"
GIT_REF="origin/main"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --shared-dir)
      SHARED_DIR="$2"
      shift 2
      ;;
    --ref)
      GIT_REF="$2"
      shift 2
      ;;
    -h|--help)
      printf 'Usage: %s [--shared-dir PATH] [--ref REF]\n' "$0"
      exit 0
      ;;
    *)
      printf 'Unknown argument: %s\n' "$1" >&2
      exit 2
      ;;
  esac
done

if [[ ! -d "${SHARED_DIR}/.git" ]]; then
  printf 'Error: shared-workflows repo not found at %s\n' "${SHARED_DIR}" >&2
  exit 1
fi

# Clean cloud-sync duplicate refs before fetching
find "${SHARED_DIR}/.git/refs" -name "* (*" -delete 2>/dev/null || true
git -C "${SHARED_DIR}" fetch origin main --quiet

SHA="$(git -C "${SHARED_DIR}" rev-parse "${GIT_REF}")"
TMP_SYNC="$(mktemp -d)"
trap 'rm -rf "${TMP_SYNC}"' EXIT

git -C "${SHARED_DIR}" archive "${GIT_REF}" plugins/carlkidcrypto-devtools | tar -x -C "${TMP_SYNC}"

PLUGIN_DST="${HOME}/.gemini/config/plugins/carlkidcrypto-devtools"
SKILLS_DST="${HOME}/.gemini/config/skills"
mkdir -p "${PLUGIN_DST}" "${SKILLS_DST}"

rsync -a --delete "${TMP_SYNC}/plugins/carlkidcrypto-devtools/" "${PLUGIN_DST}/"
rsync -a "${TMP_SYNC}/plugins/carlkidcrypto-devtools/skills/" "${SKILLS_DST}/"

printf 'Synced carlkidcrypto-devtools from %s (%s)\n' "${GIT_REF}" "${SHA}"
