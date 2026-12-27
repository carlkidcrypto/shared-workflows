#!/usr/bin/env bash
# Pull and recreate the Home Assistant Docker container.
set -euo pipefail

CONTAINER_NAME="${HASS_CONTAINER_NAME:-homeassistant}"
IMAGE="${HASS_IMAGE:-ghcr.io/home-assistant/home-assistant:stable}"
CONFIG_DIR="${HASS_CONFIG_DIR:-${HOME}/Documents/home_assistant}"
TIMEZONE="${TZ:-$(cat /etc/timezone 2>/dev/null || echo UTC)}"

usage() {
  cat <<'EOF'
Usage: update_hass.sh [OPTIONS]

Pull the latest Home Assistant image and recreate the container.

Options:
  -c, --config-dir PATH   Host config directory (default: $HOME/Documents/home_assistant)
  -i, --image IMAGE       Docker image (default: ghcr.io/home-assistant/home-assistant:stable)
  -n, --name NAME         Container name (default: homeassistant)
  -z, --tz TIMEZONE       IANA timezone (default: $TZ or /etc/timezone or UTC)
  -h, --help              Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -c|--config-dir)
      CONFIG_DIR="${2:?Missing value for $1}"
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

mkdir -p "${CONFIG_DIR}"

DOCKER=(docker)
if [[ ${EUID} -ne 0 ]] && ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

"${DOCKER[@]}" pull "${IMAGE}"
"${DOCKER[@]}" stop "${CONTAINER_NAME}" >/dev/null 2>&1 || true
"${DOCKER[@]}" rm "${CONTAINER_NAME}" >/dev/null 2>&1 || true

"${DOCKER[@]}" run -d \
  --name "${CONTAINER_NAME}" \
  --privileged \
  --restart=unless-stopped \
  -e "TZ=${TIMEZONE}" \
  -v "${CONFIG_DIR}:/config" \
  -v /run/dbus:/run/dbus:ro \
  --network=host \
  "${IMAGE}"
