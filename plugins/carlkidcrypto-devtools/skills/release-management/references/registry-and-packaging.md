# Multi-Ecosystem Registry Onboarding, Packaging & Desktop Releases

## 1. Multi-Ecosystem Registry Onboarding & OIDC-First Publishing

- **Prefer OIDC Trusted Publishing Over Static Tokens by Default**: All publishing pipelines for **PyPI**, **TestPyPI**, **npm**, and **NuGet** must default to keyless OIDC Trusted Publishing (`permissions: id-token: write`, `contents: read`). For PyPI and TestPyPI (`reusable_pypi_publish.yml`), use OIDC exclusively without `PYPI_API_TOKEN` / `secrets.pypi-token` fallbacks. For npm and NuGet, rely on OIDC by default and avoid static API tokens after initial package bootstrap.
- **PyPI vs npm Trusted Publishing Bootstrap**:
  - *PyPI*: Supports "Pending Publishers", allowing OIDC registration before the package exists.
  - *npm*: Requires unscoped packages to exist on npmjs.com before trusted publishers can be configured. The initial package release must be bootstrapped via `NPM_TOKEN` (or maintainer local CLI publish `npm publish --access public`).
  - Once published, configure GitHub Actions Trusted Publisher at `https://www.npmjs.com/package/<pkg>/access` (owner: `carlkidcrypto`, repository, workflow filename, environment).
  - Subsequent releases publish seamlessly via OIDC token exchange with `--provenance`.
- **NuGet.org Trusted Publishing**:
  - Supports keyless publishing via OpenID Connect (`nuget/login@v1`).
  - Configure Trusted Publishing policy under NuGet.org Account Settings -> Trusted Publishing for repository owner `carlkidcrypto` and workflow `build_and_publish_to_nuget.yml`.
  - Pass `--skip-duplicate` to ensure idempotent pushes.
- **Safe Auth Token Injection & Idempotency**: Standardize npm publishing on Node 24 (`actions/setup-node@v7` with `node-version: 24`, pre-provisioning npm 11.19.1+ with native OIDC support) and always specify `registry-url: https://registry.npmjs.org` in `actions/setup-node`. Never set `NODE_AUTH_TOKEN: ${{ secrets.NPM_TOKEN }}` unconditionally in workflow steps; empty tokens cause npm to send an empty bearer header and throw `ENEEDAUTH` rather than negotiating OIDC credentials. Conditionally export `NODE_AUTH_TOKEN` inside the publish script only when `NPM_TOKEN` is non-empty (`if [ -n "${{ secrets.NPM_TOKEN }}" ]; then export NODE_AUTH_TOKEN="${{ secrets.NPM_TOKEN }}"; fi`), maintaining pure OIDC as the default. Always pre-check or use duplicate skipping flags (`--skip-duplicate`, `npm view`) so immutable registries do not fail repeated runs.
- **npm Packaging Hard-Link Protection (Rule E415)**: For native Node.js addons compiled during CI, `package.json` must explicitly define `"files": [...]` (including `index.js`, compiled `.node` addons in `build/Release/`, and dynamic libraries) and include a `.npmignore` file excluding `build/Release/obj.target`, `build/Release/.deps`, and temporary build archives. In Linux, GCC / node-gyp creates hard links in `.deps/` and object trees; omitting `files` causes `npm publish` to pack the entire build directory with hard links, triggering `npm error 415 Unsupported Media Type - Hard link is not allowed` at the npm registry. Additionally, set `"install": "node -e \"\""` and remove `"gypfile": true` so end users installing from npm do not attempt in-tree node-gyp rebuilds looking for source files outside the package.
- **cibuildwheel Multi-OS Runner Matrix Standards**: Standardize wheel packaging runners across ecosystems on `ubuntu-latest`, `windows-latest`, and `macos-latest` (Apple Silicon arm64). Avoid deprecated `macos-13` (Intel) or retired `macos-14-arm64-us-default`. On Linux, standardize on `manylinux_2_28` (AlmaLinux 8) to avoid EOL CentOS 7 dead mirror failures in `manylinux2014`, and equip `CIBW_BEFORE_ALL_LINUX` with resilient multi-package-manager fallbacks (`dnf` / `yum` / `apt-get`). On Windows, constrain builds to `CIBW_ARCHS_WINDOWS: "AMD64"` when external dependencies (like libcurl via Chocolatey) are 64-bit only.
- **Multi-Ecosystem Gating**: For pending tokens (`NUGET_API_KEY`, `WINGET_ACC_TOKEN`), ensure packaging steps run and upload artifacts before publish steps gracefully skip with diagnostic warnings.
- **WinGet Community Repository Publishing (`wingetcreate`) [FUTURE / WIP]**:
  - WinGet automated community package submission is marked as **FUTURE / WIP** pending maintainer credentials provisioning (GitHub PAT with `public_repo` scope for submitting PRs to `microsoft/winget-pkgs`).
  - Generate multi-file manifests conforming to WinGet specification 1.6.0 in canonical directory hierarchy `manifests/{first-letter}/{Publisher}/{AppName}/{Version}/`.
  - Download official `wingetcreate.exe` from `https://aka.ms/wingetcreate/latest` and submit PR via `wingetcreate.exe submit "<path-to-manifest.yaml>" --token "$token" --no-open` with fallback to `wingetcreate.exe update`.
  - Support token secret aliases: `WINGET_CREATE_PAT`, `WINGET_TOKEN`, `WINGET_ACC_TOKEN`. Workflow gracefully skips PR submission with diagnostic notice when secrets are unconfigured.
- **Standard Package Naming Across Ecosystems**: For `ezsnmp_data_logger`, standardize package, executable, and installer names on **`EzSnmpDataLogger`** (e.g. NuGet `EzSnmpDataLogger`, WinGet `carlkidcrypto.EzSnmpDataLogger`, Windows executable `EzSnmpDataLogger.exe`, Inno Setup installer `EzSnmpDataLogger-Windows-x64-Setup.exe`, macOS DMG `EzSnmpDataLogger-macOS-<arch>.dmg`, macOS bundle `EzSnmpDataLogger.app`). Avoid the 'Studio' suffix in package/installer/executable filenames.
- **Multi-Platform Desktop Distributions & Asset Publishing**:
  - For desktop-enabled projects, package across Linux (`.deb`, `.rpm`, `.tar.gz`), Windows (Inno Setup `Setup.exe`, `.zip`), and macOS (`.dmg`, `.app`).
  - In release asset publishing jobs, ensure `actions/checkout` is executed, set `GH_REPO: ${{ github.repository }}`, and supply `--repo "${{ github.repository }}"` explicitly to `gh release view` and `gh release upload` to eliminate repository resolution errors.

---

## 2. GitHub Immutable Releases Pattern

When GitHub Immutable Releases are enabled on a repository, assets **cannot** be uploaded or modified once a release is published:

1. **Workflow Trigger & Draft Upload**:
   - Trigger release asset workflows on `release: types: [created, published]`.
   - Upload binaries/installers while `github.event.release.draft == true` (on `created`), before the release is published and locked.
2. **Immutable Guard on `published`**:
   - Before attempting `gh release upload` or asset mutation on a published release, query the release's immutability state via GitHub API:
     ```bash
     is_immutable="$(gh api "repos/${GITHUB_REPOSITORY}/releases/${RELEASE_ID}" --jq '.immutable // false')"
     ```
   - Skip asset uploads cleanly with a diagnostic notice when `is_immutable == "true"` (and `draft == "false"`), preventing `422 Unprocessable Entity` / immutable release errors on re-runs or `published` events.

---

## 3. Windows 11 Desktop Release Verification (Free Standard)

- **Smart App Control & Free Verification**: Unsigned `.exe` installers from GitHub Releases are blocked by Windows 11 Smart App Control. Never bypass Application Control or wire paid code-signing services (do **not** configure SignPath.io); document the Smart App Control-safe Windows 11 `pip` wheel install + `--frontend tk` launch path and `Get-FileHash` / `gh attestation verify` / `gpg --verify` commands in `README.rst`.
- **Release Workflow Trust Artifacts**: Desktop release workflows (`build_and_publish_desktop_apps.yml`) should generate and upload `SHA256SUMS.txt`, attach SLSA build provenance via `actions/attest-build-provenance@v2` (`permissions: id-token: write, attestations: write`), and support optional detached GPG signing (`SHA256SUMS.txt` -> `SHA256SUMS.txt.asc`) gated on `secrets.GPG_PRIVATE_KEY` (and optional `secrets.GPG_PASSPHRASE`).

---

## 4. Local Desktop App Update

To install a local `ezsnmp_data_logger` worktree or repository non-editably into macOS Framework Python 3.13 (or pass `--python <wsl-venv-python>` in WSL2), clean build artifacts, and run `version --json` + `ezsnmp_data_logger.gui` import smoke tests, run:

```bash
./scripts/update_local_desktop.sh \
  --source-dir <workspace_root>/wt-ezsnmp_data_logger-<task> \
  [--ezsnmp-spec <pip-spec-or-wheel>]
```

---

## 5. `purpleair-matterbridge` Release & Matterbridge `--bridge` Notes

- **PyPI Hash Regeneration (`docker/requirements.txt`)**: `release_tools/bump_purpleair_data_logger.sh` updates the `purpleair-data-logger==<ver>` line and markdown fences, but `docker/Dockerfile` installs with `--no-build --require-hashes`. Always fetch and write all sorted PyPI `--hash=sha256:...` digests for both `purpleair-data-logger` and `purpleair-api` (after verifying `cp314` `manylinux` wheels are live on PyPI), and `git grep` for stale prerelease versions in `README.rst` (`.. code-block:: text` blocks).
- **Matterbridge `--bridge` Root Node vs. Bridged Endpoints**: In `--bridge` mode (`@matterbridge/core` `createMatterbridgeServerNode`), Matterbridge supports `--vendorName` and `--productName` CLI flags and writable `BasicInformation.nodeLabel`, but hardcodes root `productLabel` (`"Matter Bridge"`) and `softwareVersionString` (Matterbridge runtime version). Never silently switch a commissioned bridge from `--bridge` to `--childbridge` (changes `storeId` and breaks existing Google Home pairing); expose the repo release version (`package.json`) and product URL on each bridged endpoint's `BridgedDeviceBasicInformation` instead.
