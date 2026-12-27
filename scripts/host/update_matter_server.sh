#!/usr/bin/env bash
# Pull and recreate the Python Matter Server Docker container.
set -euo pipefail

CONTAINER_NAME="${MATTER_CONTAINER_NAME:-matter-server}"
IMAGE="${MATTER_IMAGE:-ghcr.io/home-assistant-libs/python-matter-server:stable}"
DATA_DIR="${MATTER_DATA_DIR:-${HOME}/Documents/matter_server/data}"

usage() {
  cat <<'EOF'
Usage: update_matter_server.sh [OPTIONS]

Pull the latest Python Matter Server image and recreate the container.

Options:
  -d, --data-dir PATH   Host data directory (default: $HOME/Documents/matter_server/data)
  -i, --image IMAGE     Docker image (default: ghcr.io/home-assistant-libs/python-matter-server:stable)
  -n, --name NAME       Container name (default: matter-server)
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -d|--data-dir)
      DATA_DIR="${2:?Missing value for $1}"
      shift 2
      ;;
    -i|--image)
      IMAGE="${2:?Missing value for $1}"
      shift 2
      ;;
    -n|--name)
      CONTAINER_NAME="${2:?Missing value for $1}"
      shift 2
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

mkdir -p "${DATA_DIR}"

DOCKER=(docker)
if [[ ${EUID} -ne 0 ]] && ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

"${DOCKER[@]}" pull "${IMAGE}"
"${DOCKER[@]}" stop "${CONTAINER_NAME}" >/dev/null 2>&1 || true
"${DOCKER[@]}" rm "${CONTAINER_NAME}" >/dev/null 2>&1 || true

"${DOCKER[@]}" run -d \
  --name "${CONTAINER_NAME}" \
  --restart=unless-stopped \
  --security-opt apparmor=unconfined \
  -v "${DATA_DIR}:/data" \
  -v /run/dbus:/run/dbus:ro \
  --network=host \
  "${IMAGE}"
