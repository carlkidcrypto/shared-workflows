# Generalized Host & Homelab Scripts (`scripts/host/`)

Portable, `shellcheck`-clean Bash utilities for managing Docker services, `iptables` rules, and `mdadm` RAID arrays on Linux hosts. All host-specific paths, ports, device lists, and credentials are parameterized via CLI flags or environment variables—no secrets or personal paths are stored here.

| Script | Purpose | Key Flags / Env Vars |
|---|---|---|
| `add_ip_tables.sh` | Idempotently append `ACCEPT` rules to `iptables` `INPUT` chain | `[PORT...]`, `--proto`, `PORTS`, `PROTO` |
| `clean_up_docker.sh` | Prune unused Docker containers, networks, and images | `--volumes` |
| `presearch_node.sh` | Recreate Presearch node + auto-updater containers | `--registration-code` / `PRESEARCH_REGISTRATION_CODE` (required), `--follow-logs` |
| `spinup_raid.sh` | Re-assemble, persist (`mdadm.conf`, `initramfs`, `/etc/fstab`), and mount an `mdadm` RAID array | `--devices` / `COMPONENT_DEVICES` (required), `--md-device`, `--mount-point`, `--skip-initramfs` |
| `update_hass.sh` | Pull and recreate Home Assistant container | `--config-dir`, `--image`, `--name`, `--tz` |
| `update_librephotos_docker.sh` | Pull and restart LibrePhotos monorepo Compose stack | `--dir`, `--compose-file`, `--env-file`, `--project`, `--no-logout` |
| `update_matter_server.sh` | Pull and recreate Python Matter Server container | `--data-dir`, `--image`, `--name` |
| `update_minecraft.sh` | Pull and recreate `itzg/minecraft-server` container | `--data-dir`, `--port`, `--tz`, `MINECRAFT_EULA` |

Every script supports `--help` (`-h`) and auto-detects whether `sudo` is needed for Docker / system commands.
