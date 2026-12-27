#!/usr/bin/env bash
# Prune unused Docker containers, networks, images, and optionally volumes.
set -euo pipefail

PRUNE_VOLUMES=0

usage() {
  cat <<'EOF'
Usage: clean_up_docker.sh [OPTIONS]

Run `docker system prune -a -f` to reclaim disk space from unused Docker resources.

Options:
  --volumes    Also prune unused anonymous/named volumes (`--volumes`)
  -h, --help   Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --volumes)
      PRUNE_VOLUMES=1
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

DOCKER=(docker)
if [[ ${EUID} -ne 0 ]] && ! docker info >/dev/null 2>&1; then
  DOCKER=(sudo docker)
fi

PRUNE_ARGS=(-a -f)
if [[ ${PRUNE_VOLUMES} -eq 1 ]]; then
  PRUNE_ARGS+=(--volumes)
fi

"${DOCKER[@]}" system prune "${PRUNE_ARGS[@]}"
