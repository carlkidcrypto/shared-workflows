#!/usr/bin/env bash
# Re-assemble, verify, persist (mdadm.conf + initramfs + fstab), and mount an mdadm RAID array.
set -euo pipefail

MD_DEVICE="${MD_DEVICE:-/dev/md0}"
MOUNT_POINT="${MOUNT_POINT:-/mnt}"
FS_TYPE="${FS_TYPE:-ext4}"
MOUNT_OPTS="${MOUNT_OPTS:-auto,nofail,noatime,rw,user}"
MDADM_CONF="${MDADM_CONF:-/etc/mdadm/mdadm.conf}"
SKIP_INITRAMFS="${SKIP_INITRAMFS:-0}"

usage() {
  cat <<'EOF'
Usage: spinup_raid.sh [OPTIONS]

Stop (if active), re-assemble, persist, and mount an mdadm RAID array.
Component devices must be provided via COMPONENT_DEVICES or --devices.

Options:
  -d, --md-device PATH       Target md device (default: /dev/md0, or $MD_DEVICE)
  -c, --devices "DEV..."     Space-separated component partitions (or $COMPONENT_DEVICES)
  -m, --mount-point PATH     Mount point (default: /mnt, or $MOUNT_POINT)
  -t, --fs-type TYPE         Filesystem type (default: ext4, or $FS_TYPE)
  -o, --mount-opts OPTS      fstab mount options (default: auto,nofail,noatime,rw,user)
      --skip-initramfs       Skip `update-initramfs -u`
  -h, --help                 Show this help message

Example:
  COMPONENT_DEVICES="/dev/sda1 /dev/sdb1 /dev/sdc1 /dev/sdd1" \
    MOUNT_POINT="/mnt/raid" ./spinup_raid.sh
EOF
}

COMPONENT_DEVICES_STR="${COMPONENT_DEVICES:-}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    -d|--md-device)
      MD_DEVICE="${2:?Missing value for $1}"
      shift 2
      ;;
    -c|--devices)
      COMPONENT_DEVICES_STR="${2:?Missing value for $1}"
      shift 2
      ;;
    -m|--mount-point)
      MOUNT_POINT="${2:?Missing value for $1}"
      shift 2
      ;;
    -t|--fs-type)
      FS_TYPE="${2:?Missing value for $1}"
      shift 2
      ;;
    -o|--mount-opts)
      MOUNT_OPTS="${2:?Missing value for $1}"
      shift 2
      ;;
    --skip-initramfs)
      SKIP_INITRAMFS=1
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

if [[ -z "${COMPONENT_DEVICES_STR}" ]]; then
  echo "Error: COMPONENT_DEVICES is required (pass --devices or export COMPONENT_DEVICES)." >&2
  exit 1
fi

read -r -a COMPONENT_ARRAY <<< "${COMPONENT_DEVICES_STR}"
FSTAB_LINE="${MD_DEVICE} ${MOUNT_POINT} ${FS_TYPE} ${MOUNT_OPTS} 0 0"

SUDO=()
if [[ ${EUID} -ne 0 ]]; then
  SUDO=(sudo)
fi

echo "--- 1. Stopping ${MD_DEVICE} if currently active ---"
"${SUDO[@]}" mdadm --stop "${MD_DEVICE}" 2>/dev/null || true
sleep 2

echo "--- 2. Re-assembling ${MD_DEVICE} with ${#COMPONENT_ARRAY[@]} component(s) ---"
"${SUDO[@]}" mdadm --assemble "${MD_DEVICE}" "${COMPONENT_ARRAY[@]}"

if [[ ! -b "${MD_DEVICE}" ]]; then
  echo "Assembly succeeded but ${MD_DEVICE} is not started yet; running explicitly..."
  "${SUDO[@]}" mdadm --run "${MD_DEVICE}"
fi
echo "${MD_DEVICE} is assembled and active."

echo "--- 3. Verifying array status ---"
cat /proc/mdstat

echo "--- 4. Ensuring persistence (${MDADM_CONF} and initramfs) ---"
ARRAY_LINE="$("${SUDO[@]}" mdadm --detail --scan | grep -F "ARRAY ${MD_DEVICE}" || true)"
ARRAY_UUID="$(printf '%s\n' "${ARRAY_LINE}" | sed -n 's/.*UUID=\([^[:space:]]*\).*/\1/p')"

if [[ -n "${ARRAY_UUID}" ]] && [[ -f "${MDADM_CONF}" ]] && grep -qF "${ARRAY_UUID}" "${MDADM_CONF}"; then
  echo "Array UUID ${ARRAY_UUID} already present in ${MDADM_CONF}; skipping update."
elif [[ -n "${ARRAY_LINE}" ]]; then
  printf '%s\n' "${ARRAY_LINE}" | "${SUDO[@]}" tee -a "${MDADM_CONF}" >/dev/null
  echo "Appended ${MD_DEVICE} definition to ${MDADM_CONF}."
else
  echo "WARNING: could not parse ARRAY line for ${MD_DEVICE} from mdadm --detail --scan." >&2
fi

if [[ ${SKIP_INITRAMFS} -eq 0 ]] && command -v update-initramfs >/dev/null 2>&1; then
  "${SUDO[@]}" update-initramfs -u
  echo "Updated initramfs."
fi

echo "--- 5. Ensuring ${MD_DEVICE} is present in /etc/fstab ---"
if ! grep -qF "${MD_DEVICE} ${MOUNT_POINT}" /etc/fstab; then
  printf '%s\n' "${FSTAB_LINE}" | "${SUDO[@]}" tee -a /etc/fstab >/dev/null
  echo "Appended fstab entry for ${MD_DEVICE}."
else
  echo "fstab entry for ${MD_DEVICE} ${MOUNT_POINT} already exists; skipping."
fi

echo "--- 6. Mounting ${MD_DEVICE} at ${MOUNT_POINT} ---"
if [[ ! -d "${MOUNT_POINT}" ]]; then
  "${SUDO[@]}" mkdir -p "${MOUNT_POINT}"
fi

if mountpoint -q "${MOUNT_POINT}"; then
  echo "${MOUNT_POINT} is already mounted."
else
  "${SUDO[@]}" mount "${MD_DEVICE}" "${MOUNT_POINT}"
  echo "${MD_DEVICE} mounted at ${MOUNT_POINT}."
fi

echo "--- Done: ${MD_DEVICE} is running, persisted, and mounted. ---"
