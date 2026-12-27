#!/usr/bin/env bash
# Idempotently open TCP/UDP ports in the iptables INPUT chain.
set -euo pipefail

PROTO="${PROTO:-tcp}"
DEFAULT_PORTS=(8123 19999)

usage() {
  cat <<'EOF'
Usage: add_ip_tables.sh [OPTIONS] [PORT...]

Idempotently append ACCEPT rules to the iptables INPUT chain for each port.
If no ports are passed, defaults to PORTS env var or "8123 19999"
(e.g. Home Assistant 8123, Netdata 19999; optional: LibrePhotos 3000, Minecraft 25565).

Options:
  -p, --proto PROTO   Protocol (default: tcp, or $PROTO)
  -h, --help          Show this help message

Examples:
  ./add_ip_tables.sh 8123 19999 3000
  PORTS="8123 19999 25565" ./add_ip_tables.sh
EOF
}

PORTS_ARGS=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    -p|--proto)
      PROTO="${2:?Missing protocol value for $1}"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      PORTS_ARGS+=("$1")
      shift
      ;;
  esac
done

if [[ ${#PORTS_ARGS[@]} -eq 0 ]]; then
  if [[ -n "${PORTS:-}" ]]; then
    read -r -a PORTS_ARGS <<< "${PORTS}"
  else
    PORTS_ARGS=("${DEFAULT_PORTS[@]}")
  fi
fi

IPTABLES=(iptables)
if [[ ${EUID} -ne 0 ]]; then
  IPTABLES=(sudo iptables)
fi

for port in "${PORTS_ARGS[@]}"; do
  if ! [[ "${port}" =~ ^[0-9]+$ ]] || (( port < 1 || port > 65535 )); then
    echo "Error: invalid port '${port}' (expected 1-65535)." >&2
    exit 1
  fi
  if "${IPTABLES[@]}" -C INPUT -p "${PROTO}" --dport "${port}" -j ACCEPT 2>/dev/null; then
    echo "Rule already present: INPUT ${PROTO}/${port} -> ACCEPT"
  else
    "${IPTABLES[@]}" -A INPUT -p "${PROTO}" --dport "${port}" -j ACCEPT
    echo "Added rule: INPUT ${PROTO}/${port} -> ACCEPT"
  fi
done
