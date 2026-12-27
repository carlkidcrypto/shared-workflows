#!/usr/bin/env bash
# Recreate and update the Presearch node and its auto-updater container.
set -euo pipefail

NODE_CONTAINER="${PRESEARCH_NODE_CONTAINER:-presearch-node}"
UPDATER_CONTAINER="${PRESEARCH_UPDATER_CONTAINER:-presearch-auto-updater}"
NODE_IMAGE="${PRESEARCH_NODE_IMAGE:-presearch/node}"
UPDATER_IMAGE="${PRESEARCH_UPDATER_IMAGE:-presearch/auto-updater}"
STORAGE_VOLUME="${PRESEARCH_STORAGE_VOLUME:-presearch-node-storage}"
UPDATE_INTERVAL="${PRESEARCH_UPDATE_INTERVAL:-900}"
REGISTRATION_CODE="${PRESEARCH_REGISTRATION_CODE:-}"
FOLLOW_LOGS=0

usage() {
  cat <<'EOF'
Usage: presearch_node.sh [OPTIONS]

Stop, remove, pull, and recreate the Presearch node and auto-updater containers.
Requires PRESEARCH_REGISTRATION_CODE in the environment or via --registration-code.

Options:
  -c, --registration-code CODE   Presearch node registration code (or $PRESEARCH_REGISTRATION_CODE)
  -f, --follow-logs              Tail container logs after starting
  -h, --help                     Show this help message

Environment variables:
  PRESEARCH_REGISTRATION_CODE    Required node registration code
  PRESEARCH_NODE_CONTAINER       Container name (default: presearch-node)
  PRESEARCH_UPDATER_CONTAINER    Updater container name (default: presearch-auto-updater)
  PRESEARCH_NODE_IMAGE           Node image (default: presearch/node)
  PRESEARCH_UPDATER_IMAGE        Updater image (default: presearch/auto-updater)
  PRESEARCH_STORAGE_VOLUME       Docker volume name (default: presearch-node-storage)
  PRESEARCH_UPDATE_INTERVAL      Updater check interval in seconds (default: 900)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -c|--registration-code)
      REGISTRATION_CODE="${2:?Missing value for $1}"
      shift 2
      ;;
    -f|--follow-logs)
      FOLLOW_LOGS=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: unknown option '$1'" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "${REGISTRATION_CODE}" ]]; then
  echo "Error: PRESEARCH_REGISTRATION_CODE is required (pass --registration-code or export PRESEARCH_REGISTRATION_CODE)." >&2
  exit 1
fi

DOCKER=(docker)
if [[ ${EUID} -ne 0 ]] && ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

"${DOCKER[@]}" stop "${NODE_CONTAINER}" >/dev/null 2>&1 || true
"${DOCKER[@]}" rm "${NODE_CONTAINER}" >/dev/null 2>&1 || true
"${DOCKER[@]}" stop "${UPDATER_CONTAINER}" >/dev/null 2>&1 || true
"${DOCKER[@]}" rm "${UPDATER_CONTAINER}" >/dev/null 2>&1 || true

"${DOCKER[@]}" pull "${UPDATER_IMAGE}"
"${DOCKER[@]}" run -d \
  --name "${UPDATER_CONTAINER}" \
  --restart=unless-stopped \
  -v /var/run/docker.sock:/var/run/docker.sock \
  "${UPDATER_IMAGE}" \
  --cleanup --interval "${UPDATE_INTERVAL}" "${UPDATER_CONTAINER}" "${NODE_CONTAINER}"

"${DOCKER[@]}" pull "${NODE_IMAGE}"
"${DOCKER[@]}" run -dt \
  --name "${NODE_CONTAINER}" \
  --restart=unless-stopped \
  -v "${STORAGE_VOLUME}:/app/node" \
  -e "REGISTRATION_CODE=${REGISTRATION_CODE}" \
  "${NODE_IMAGE}"

if [[ ${FOLLOW_LOGS} -eq 1 ]]; then
  exec "${DOCKER[@]}" logs -f "${NODE_CONTAINER}"
fi
