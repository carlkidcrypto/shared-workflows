# Security, Repository Metadata & Cross-Repo Alignment

## 1. Security Vulnerability & Dependabot Resolution

When preparing a release or resolving repository security advisories:

1. **Audit Open Alerts**:
   Prefer the bundled `scripts/audit_dependabot_and_shas.py` script (`--repo`, `--all-repos`, `--check-workflows`, `--json`) to audit open Dependabot alerts and scan `.github/workflows/*.yml` for unpinned `uses:` references lacking 40-char commit SHAs. Raw `gh api` fallback:
   ```bash
   gh api 'repos/<owner>/<repo>/dependabot/alerts?state=open' --jq '.[] | {number: .number, dependency: .dependency.package.name, severity: .security_advisory.severity, summary: .security_advisory.summary}'
   ```

2. **Transitive npm Dependency Upgrades**:
   - When a transitive advisory (e.g. `minimatch` in `test-exclude` / `@jest/reporters`) has a published patch, add an explicit override to root `package.json`:
     ```json
     "overrides": {
       "minimatch": "^11.0.4"
     }
     ```
   - Run `npm install` and verify `package-lock.json` resolves only the patched version across all dependency paths (`npm ls <dependency>`).

3. **Unpatched devDependency Handling (`first_patched_version: null`)**:
   - For low-severity advisories without an upstream patch (e.g. `deepmerge` in `jest-config`):
     1. Verify the dependency is NOT compiled into the production bundle (`dist/index.js` or wheel) via `grep -i <dependency> dist/index.js`.
     2. Confirm it is isolated to development test harness configurations and does not process untrusted user input.
     3. Dismiss via GitHub API with an architectural rationale:
        ```bash
        gh api -X PATCH repos/<owner>/<repo>/dependabot/alerts/<number> \
          -f state="dismissed" \
          -f dismissed_reason="tolerable_risk" \
          -f dismissed_comment="Transitive devDependency inside test configuration merging. Not present in runtime action bundle (dist/index.js), never exposed to untrusted user input, and no upstream patch has been released yet (first_patched_version is null)."
        ```

4. **Multi-Ecosystem Dependabot Configuration**:
   - Every repository must configure `.github/dependabot.yml` covering `github-actions`, `pip` (root and docs), `npm`, `nuget`, and `gomod` where applicable, standardizing commit message prefixes (`chore(deps)`).

5. **`node-gyp` & Transitive Resolution Engine Protection**:
   - Upgrading `node-gyp` to major version 13 (`^13.0.0` / `^13.1.0`) introduces `undici@8` and enforces engine constraint `node: "^22.22.2 || ^24.15.0 || >=26.0.0"`.
   - On Node.js 18 or 20 runners, `undici` fails during `node-gyp rebuild` with `TypeError: Cannot read properties of undefined (reading 'bind')`.
   - For repositories testing or supporting Node.js 18+ (e.g. 18.x, 20.x, 22.x, 24.x), pin or align `node-gyp` to `^11.5.0` (which uses patched `tar@7.5.22` with zero deprecation warnings, excludes `undici`, and supports Node >= 18.17.0 and >= 20.5.0).

6. **SonarQube Cloud Analysis Scope & First-Class Code Policy (Pragmatic Programmer)**:
   - **Why**: Following *The Pragmatic Programmer* ("Don't Live with Broken Windows"), all executable code — including test suites (`tests/**`, `cpp_tests/**`), release automation (`release_tools/**`), and developer tooling (`tools/**`) — is treated as first-class production code and MUST be analyzed by SonarCloud so defects, security vulnerabilities, and smells are fixed at the root rather than hidden behind exclusions.
   - Only exclude generated, vendored, or non-code artifacts (`docs/**`, `sphinx_docs_build/**`, `.github/**`, `third_party/**`, `**/*_wrap.*`, `build/**`, `dist/**`, `coverage/**`) in root `.sonarcloud.properties`. Never exclude `tests/**`, `tools/**`, or `release_tools/**`.
   - In manifest generator scripts (`tools/generate_winget_manifest.py`), sanitize CLI parameters using strict regexes (`^[a-zA-Z0-9_\-]+(?:\.[a-zA-Z0-9_\-]+)+$`), canonicalize target directories with `.resolve()`, and verify paths remain strictly within target boundaries (`path.resolve().is_relative_to(target.resolve())`) before executing file writes to eliminate CWE-20 and CWE-22 agentic path injection vulnerabilities.

---

## 2. Repository Metadata & Topic Baseline Inventory (7 Active Repos)

- Apply repository topics, descriptions, and homepage URLs via GitHub CLI:
  ```bash
  gh repo edit <owner>/<repo> --add-topic <t1> --add-topic <t2> -d "..." -h "..."
  ```
- Utilize the full 350-character description budget (345–350 chars), enforce up to 20 hyphenated lowercase topic tags, and enable **Releases** and **Packages** in the repository sidebar.

Baseline established on 2026-11-04:

| Repository | Desc Len | Homepage | Topics (20/20) |
| :--- | :---: | :--- | :--- |
| `carlkidcrypto/ezsnmp` | 350 | `https://carlkidcrypto.github.io/ezsnmp/` | `c-plus-plus`, `devops`, `easysnmp`, `ezsnmp`, `infrastructure-monitoring`, `mib`, `net-snmp`, `network-automation`, `network-management`, `network-monitoring`, `pysnmp`, `python-snmp`, `python3`, `snmp`, `snmpv1`, `snmpv2c`, `snmpv3`, `swig`, `sysadmin`, `telemetry` |
| `carlkidcrypto/ezsnmp_data_logger` | 350 | `https://carlkidcrypto.github.io/ezsnmp_data_logger/` | `c-plus-plus`, `cli`, `data-logger`, `ezsnmp`, `gui`, `net-snmp`, `network-automation`, `network-monitoring`, `observability`, `postgresql`, `prometheus`, `python3`, `snmp`, `snmpv1`, `snmpv2c`, `snmpv3`, `sqlite3`, `swig`, `telemetry`, `timescaledb` |
| `carlkidcrypto/purpleair_api` | 350 | `https://carlkidcrypto.github.io/purpleair_api/` | `air-quality`, `c-plus-plus`, `calsemver`, `csharp`, `environmental-sensing`, `golang`, `home-automation`, `iot`, `matter`, `nodejs`, `pm25`, `purpleair`, `purpleair-api`, `python3`, `rest-api`, `sensors`, `smart-home`, `swig`, `telemetry`, `time-series` |
| `carlkidcrypto/purpleair_data_logger` | 350 | `https://carlkidcrypto.github.io/purpleair_data_logger/` | `air-quality`, `data-logger`, `environmental-sensing`, `grafana`, `home-automation`, `iot`, `loki`, `matter`, `pm25`, `postgresql`, `prometheus`, `purpleair`, `purpleair-api`, `python3`, `sensors`, `smart-home`, `sqlite3`, `telemetry`, `time-series`, `timescaledb` |
| `carlkidcrypto/purpleair-matterbridge` | 350 | `https://carlkidcrypto.github.io/purpleair-matterbridge/` | `air-quality`, `alexa`, `apple-home`, `aqi`, `calsemver`, `environmental-sensing`, `google-home`, `home-assistant`, `home-automation`, `iot`, `matter`, `matterbridge`, `nodejs`, `pm25`, `purpleair`, `sensors`, `smart-home`, `telemetry`, `typescript`, `voc` |
| `carlkidcrypto/os-specific-runner` | 350 | `https://carlkidcrypto.github.io/os-specific-runner/` | `actions`, `automation`, `calsemver`, `ci-cd`, `continuous-integration`, `cross-platform`, `developer-tools`, `devops`, `freebsd`, `github-actions`, `linux`, `macos`, `matrix-builds`, `multi-os`, `nodejs`, `runner`, `shell-scripts`, `typescript`, `windows`, `workflow-automation` |
| `carlkidcrypto/carlkidcrypto.github.io` | 350 | `https://carlkidcrypto.github.io/` | `air-quality`, `automation`, `blog`, `calsemver`, `ci-cd`, `cpp17`, `developer`, `devops`, `embedded-systems`, `github-actions`, `iot`, `matter`, `open-source`, `portfolio`, `python`, `sensors`, `snmp`, `swig`, `systems-engineering`, `telemetry` |

### Exact Baseline Descriptions (All 350/350 chars)
- `ezsnmp`: `"A blazingly fast, Pythonic SNMP library based on official Net-SNMP bindings (5.10) with modern C++17 & SWIG. Active fork of Easy SNMP supporting Python 3.11+, SNMPv1/v2c/v3, and cross-platform network telemetry. Features high-speed GET, SET, WALK, and BULKWALK queries, MIB translation, and precompiled binary wheels across Linux, macOS, and Windows."`
- `ezsnmp_data_logger`: `"Self-contained C++17 SNMP telemetry engine & data logger powered by ezsnmp (Net-SNMP 5.10). Features SWIG bindings for Python 3.11+, Node.js N-API, C# .NET 8+, and Go, plus an automation CLI and Desktop/Web GUIs. Streams SNMPv1/v2c/v3 GET, SET, and BULKWALK metrics to SQLite3, CSV, JSONL, PostgreSQL, TimescaleDB, and a built-in Prometheus exporter."`
- `purpleair_api`: `"Multi-language PurpleAir API client powered by a shared C++17 core with SWIG bindings for Python 3.11+, Node.js N-API, C# .NET 8+, and Go. Supports official cloud and local sensor APIs, CSA Matter 1.5.1 Air Quality data translation, historical telemetry, and real-time sensor polling with prebuilt binary wheels for Linux, macOS, and Windows systems."`
- `purpleair_data_logger`: `"High-performance air quality telemetry logger for PurpleAir sensors. Streams real-time and historical sensor data from cloud and local-network APIs to TimescaleDB PostgreSQL, SQLite3, CSV files, and Grafana Loki. Features Prometheus metrics exports and Matter 1.5.1 JSON formatting for air quality monitoring, environmental research, and smart homes."`
- `purpleair-matterbridge`: `"Official Matterbridge plugin bridging PurpleAir sensors into Apple Home, Google Home, Amazon Alexa, and Home Assistant via CSA Matter 1.5.1. Exposes real-time PM2.5, PM10, AQI, temperature, relative humidity, pressure, and VOC clusters from local and cloud PurpleAir Matter JSON endpoints for smart home automations and indoor air quality monitoring."`
- `os-specific-runner`: `"Cross-platform GitHub Action executing OS-specific shell commands tailored to each runner platform. Consolidates fragmented if-conditional steps across Linux, macOS, Windows, FreeBSD, OpenBSD, SunOS, and AIX into a single unified step. Eliminates workflow boilerplate, accelerates matrix builds, and optimizes multi-OS GitHub Actions CI/CD pipelines."`
- `carlkidcrypto.github.io`: `"Personal technical blog and engineering portfolio of Carlos Santos (@carlkidcrypto). Showcasing open-source systems engineering, high-performance C++17/SWIG architectures, SNMP network telemetry (ezsnmp), IoT environmental monitoring (PurpleAir, Matter 1.5.1), and resilient GitHub Actions CI/CD automations across cross-platform software ecosystems."`

---

## 3. AI-Assisted Issue & Feature Templates Standard

- All repositories maintain `.github/ISSUE_TEMPLATE/` (`bug_report.md` and `feature_request.md`) with a standardized `> [!TIP]` callout explaining AI-assisted issue triage and feature planning, tailored to each repo's domain fields (Python/Net-SNMP/Node.js/Matterbridge versions, runner OS, telemetry sinks).

---

## 4. Cross-Repository Synchronization & Architectural Alignment Protocol

- **Cross-Repo Learning**: Always inspect sibling repositories (`ezsnmp`, `ezsnmp_data_logger`, `purpleair_api`, `purpleair_data_logger`, `purpleair-matterbridge`, `os-specific-runner`, `carlkidcrypto.github.io`) to keep release tools, packaging, CI matrices, docs, and security configs synchronized.
- **Reference Implementations**:
  - *Multi-Language Core with CMake*: `ezsnmp_data_logger`
  - *Multi-Language Core with Meson*: `purpleair_api`
  - *Native Python C/C++ Extensions & Wheel Packaging*: `ezsnmp`
  - *Multi-Ecosystem Release Pipelines*: `ezsnmp_data_logger` and `purpleair_api`
  - *Standardized Release Tools*: `release_tools/release.sh`
- **Core Uniformity Guarantees**:
  - Pin immutable 40-char commit SHAs for GitHub Actions.
  - Maintain root `.sonarcloud.properties` excluding only generated/non-code artifacts (`docs/**`, `sphinx_docs_build/**`, `.github/**`, `dist/**`, `coverage/**`) — keep `tests/**`, `tools/**`, and `release_tools/**` in scope as first-class code.
  - Protect manifest generators and CLI tools against path traversal (SonarCloud Rule S8707).
  - Ensure `.nojekyll` is present for all GitHub Pages documentation deployments.
  - Enforce CalSemVer standards and automated PEP 440 prerelease regex translation (`aN` -> `-alpha.N`, `bN` -> `-beta.N`, `rcN` -> `-rc.N`).
  - **Zero-Tolerance Legacy Version Purge**: When transitioning to CalSemVer, eliminate stale legacy SemVer strings across `README.rst`, unit tests, `software_requirements.rst`, and tooling (retaining them only in immutable changelogs or external dependency manifests).
