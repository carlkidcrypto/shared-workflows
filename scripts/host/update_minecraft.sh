#!/usr/bin/env bash
# Pull and recreate the itzg/minecraft-server Docker container.
set -euo pipefail

CONTAINER_NAME="${MINECRAFT_CONTAINER_NAME:-minecraft-server}"
IMAGE="${MINECRAFT_IMAGE:-itzg/minecraft-server}"
DATA_DIR="${MINECRAFT_DATA_DIR:-${HOME}/Documents/minecraft_server/data}"
HOST_PORT="${MINECRAFT_PORT:-25565}"
EULA="${MINECRAFT_EULA:-TRUE}"
TIMEZONE="${TZ:-$(cat /etc/timezone 2>/dev/null || echo UTC)}"

usage() {
  cat <<'EOF'
Usage: update_minecraft.sh [OPTIONS]

Pull the latest Minecraft server image and recreate the container.

Options:
  -d, --data-dir PATH   Host data directory (default: $HOME/Documents/minecraft_server/data)
  -i, --image IMAGE     Docker image (default: itzg/minecraft-server)
  -n, --name NAME       Container name (default: minecraft-server)
  -p, --port PORT       Host TCP port mapped to 25565 (default: 25565)
  -z, --tz TIMEZONE     IANA timezone (default: $TZ or /etc/timezone or UTC)
  -h, --help            Show this help message

Environment variables:
  MINECRAFT_EULA        Accept Minecraft EULA (default: TRUE)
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
    -p|--port)
      HOST_PORT="${2:?Missing value for $1}"
      shift 2
      ;;
    -z|--tz)
      TIMEZONE="${2:?Missing value for $1}"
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
  -e "TZ=${TIMEZONE}" \
  -e "EULA=${EULA}" \
  -v "${DATA_DIR}:/data" \
  -p "${HOST_PORT}:25565" \
  "${IMAGE}"
