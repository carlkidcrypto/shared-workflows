---
name: netsnmp-upstream-bump
description: >-
  Automate and verify upstream Net-SNMP tag bumps (https://github.com/net-snmp/net-snmp/tags)
  across carlkidcrypto/ezsnmp. Covers same-track prerelease-to-stable version selection
  (5.10.pre* -> 5.10.rc* -> 5.10 -> 5.10.x), dual .tar.gz / .zip HTTPS SHA-256 checksum
  verification, atomic pin updates (Dockerfiles, prep scripts, Actions, Homebrew Formula,
  third_party/net-snmp submodule pointer, docs), and Net-SNMP patch parity regeneration.
---

# Upstream Net-SNMP Tag Bump Playbook (`ezsnmp`)

Use this skill whenever checking for or applying a new upstream tag from [net-snmp/net-snmp](https://github.com/net-snmp/net-snmp/tags) in `carlkidcrypto/ezsnmp`.

> [!IMPORTANT]
> **Never** bump Net-SNMP pins manually one file at a time, and **never** reuse the `.tar.gz` SHA-256 for Windows `.github/actions/build-wheels/action.yml` (`net-snmp-sha256` verifies the `.zip` archive!). Always run `tools/bump_netsnmp_version.py` inside a dedicated sibling worktree (`wt-ezsnmp-bump-<ver>`).

---

## 1. Automated CI Schedule & One-Command CLI

`ezsnmp` runs `.github/workflows/update_netsnmp_version.yml` weekly (Saturdays at 06:00 UTC) and on `workflow_dispatch` with zero AI credits (immune to Copilot HTTP 429 rate limits).

To run locally inside an isolated sibling worktree:

```bash
# Dry-run check against upstream net-snmp/net-snmp tags:
python3 tools/bump_netsnmp_version.py --json

# Apply latest same-track tag, update third_party/net-snmp gitlink, and regenerate patches:
python3 tools/bump_netsnmp_version.py --apply --regenerate-patches

# Target an explicit version or opt into prereleases while on a stable release:
python3 tools/bump_netsnmp_version.py --apply --version 5.10.rc2 --regenerate-patches
python3 tools/bump_netsnmp_version.py --apply --include-prerelease --regenerate-patches
```

---

## 2. Version Track Selection Rules

- **Minimum supported track**: `5.10` (`major.minor >= 5.10`).
- **Same-track only**: Never cross `major.minor` tracks automatically (e.g., `5.10.*` stays on `5.10.*`).
- **Ordering**: `alpha < beta < pre < rc < stable` (e.g., `5.10.pre1 < 5.10.pre2 < 5.10.rc1 < 5.10.rc2 < 5.10 < 5.10.1`).
- **Prerelease-to-stable progression**:
  - While pinned on a prerelease (e.g. `5.10.rc1`), newer prereleases (`5.10.rc2`) **and** the stable release (`5.10`) are automatically eligible.
  - Once pinned on a stable release (e.g. `5.10`), subsequent prereleases (`5.10.1.rc1`) are skipped unless `--include-prerelease` is passed.

---

## 3. Complete Pin Inventory Updated in Lockstep

| File | Pin Type | Checksum Archive Format |
| :--- | :--- | :--- |
| `tools/prepare_netsnmp_source.py` | `NETSNMP_VERSION` + `NETSNMP_EXPECTED_SHA256` | `.tar.gz` |
| `tools/prepare_linux_netsnmp.sh` | `NETSNMP_VERSION` + `EXPECTED_SHA256` | `.tar.gz` |
| `tools/prepare_macos_netsnmp.sh` | `NETSNMP_VERSION` + `EXPECTED_SHA256` | `.tar.gz` |
| `Formula/ezsnmp.rb` | `resource "net-snmp"` `url` + `sha256` | `.tar.gz` |
| `.github/actions/build-wheels/action.yml` | `net-snmp-version` + `net-snmp-sha256` | **`.zip` (Windows)** |
| `.github/workflows/build_and_publish_to_pypi.yml` | `third-party-ref: 'v<ver>'` | — |
| `.github/workflows/build_and_publish_to_test_pypi.yml` | `third-party-ref: 'v<ver>'` | — |
| `docker/cache/download_build_cache.sh` | `NETSNMP_VERSION="<ver>"` | — |
| `docker/*_netsnmp_*/Dockerfile` | Tarball path, extracted dir, comments | — |
| `ezsnmp/patches/fetch_net_snmp_versions.sh` | `TAG="v<ver>"` for `5.10` | — |
| `sphinx_docs_build/source/software_requirements.rst` | `` ``v<ver>`` `` reference | — |
| `third_party/net-snmp` | Git submodule gitlink (`160000,<commit_sha>`) | — |
| `ezsnmp/patches/net-snmp-5.10-patches/*.patch` | Regenerated via `./do_all_that_stuff.sh 5.10` | — |

---

## 4. Verification & PR Hand-Off

1. Run unit tests for the updater and build helpers:
   ```bash
   pytest python_tests/test_bump_netsnmp_version.py python_tests/test_setup_parallel.py
   ```
2. Verify `git diff --stat` and confirm `git status` has no leftover temporary `ezsnmp/patches/net-snmp-5.10/` clone directory.
3. Stage modified files (plus `third_party/net-snmp` gitlink), commit with `chore(deps): bump net-snmp from <old> to <new>`, push, open a PR against `main` (**never merge**), and prune the temporary worktree.
