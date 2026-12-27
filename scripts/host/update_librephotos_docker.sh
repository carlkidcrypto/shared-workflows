#!/usr/bin/env bash
# Update and restart a LibrePhotos Docker Compose stack (monorepo layout).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -z "${LIBREPHOTOS_DIR:-}" ]]; then
  if [[ -f "${SCRIPT_DIR}/deploy/compose/docker-compose.yml" ]]; then
    LIBREPHOTOS_DIR="${SCRIPT_DIR}"
  else
    LIBREPHOTOS_DIR="${HOME}/Documents/repos/librephotos"
  fi
fi

COMPOSE_FILE="${LIBREPHOTOS_COMPOSE_FILE:-${LIBREPHOTOS_DIR}/deploy/compose/docker-compose.yml}"
ENV_FILE="${LIBREPHOTOS_ENV_FILE:-${LIBREPHOTOS_DIR}/deploy/compose/.env}"
PROJECT_NAME="${LIBREPHOTOS_PROJECT_NAME:-librephotos-docker}"
DO_LOGOUT=1

usage() {
  cat <<'EOF'
Usage: update_librephotos_docker.sh [OPTIONS]

Tear down, pull latest images, and restart the LibrePhotos Docker Compose stack.

Options:
  -d, --dir PATH           LibrePhotos repository root (default: script dir or $HOME/Documents/repos/librephotos)
  -f, --compose-file PATH  Compose file path (default: <dir>/deploy/compose/docker-compose.yml)
  -e, --env-file PATH      Env file path (default: <dir>/deploy/compose/.env)
  -p, --project NAME       Docker Compose project name (default: librephotos-docker)
      --no-logout          Skip `docker logout` before pulling
  -h, --help               Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -d|--dir)
      LIBREPHOTOS_DIR="${2:?Missing value for $1}"
      COMPOSE_FILE="${LIBREPHOTOS_DIR}/deploy/compose/docker-compose.yml"
      ENV_FILE="${LIBREPHOTOS_DIR}/deploy/compose/.env"
      shift 2
      ;;
    -f|--compose-file)
      COMPOSE_FILE="${2:?Missing value for $1}"
      shift 2
      ;;
    -e|--env-file)
      ENV_FILE="${2:?Missing value for $1}"
      shift 2
      ;;
    -p|--project)
      PROJECT_NAME="${2:?Missing value for $1}"
      shift 2
      ;;
    --no-logout)
      DO_LOGOUT=0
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

if [[ ! -f "${COMPOSE_FILE}" ]]; then
  echo "Error: compose file not found at ${COMPOSE_FILE}." >&2
  exit 1
fi

if [[ ! -f "${ENV_FILE}" ]]; then
  echo "Error: env file not found at ${ENV_FILE}. Copy deploy/compose/librephotos.env to deploy/compose/.env and configure it." >&2
  exit 1
fi

DOCKER=(docker)
if [[ ${EUID} -ne 0 ]] && ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

COMPOSE_ARGS=(-p "${PROJECT_NAME}" -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}")

if [[ ${DO_LOGOUT} -eq 1 ]]; then
  "${DOCKER[@]}" logout
fi
"${DOCKER[@]}" compose "${COMPOSE_ARGS[@]}" down
"${DOCKER[@]}" compose "${COMPOSE_ARGS[@]}" pull
"${DOCKER[@]}" compose "${COMPOSE_ARGS[@]}" up -d
