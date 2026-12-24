---
name: release-management
description: Guidelines and procedures for preparing version bumps and releases across carlkidcrypto repositories (purpleair_api, purpleair_data_logger, ezsnmp, ezsnmp_data_logger, etc.). Enforces maintainer-only merging and release publishing, CalSemVer standards, security vulnerability resolution, and software requirements specification synchronization.
---

# Release Management Procedure & Maintainer Boundaries

This skill defines the standard procedure for preparing software releases across the `carlkidcrypto` ecosystem (`purpleair_api`, `purpleair_data_logger`, `purpleair-matterbridge`, `ezsnmp`, `ezsnmp_data_logger`, `os-specific-runner`, etc.).

---

## ⚠️ Critical Rule: Maintainer Boundaries

> [!CAUTION]
> **NEVER merge pull requests or publish releases.**
> Merging PRs into `main` and creating/publishing GitHub releases or PyPI/npm/NuGet distribution packages is strictly reserved for the **maintainer (the user, @carlkidcrypto)**.
>
> **The agent must NEVER:**
> - Merge release PRs (`gh pr merge`).
> - Create git release tags (`git tag <version>`).
> - Publish GitHub releases (`gh release create`).
> - Trigger deployment workflows or PyPI/npm/NuGet publishing (`gh workflow run build_and_publish_to_pypi.yml` or `publish_npm`).
> - Ask or prompt the user if the agent should merge or publish the release.

---

## Multi-Agent Concurrency & Git Worktree Isolation

> [!IMPORTANT]
> **Always isolate tasks using Git Worktrees.**
> 1. Run `git worktree list` first to avoid branch collisions.
> 2. Keep the primary clone (`<workspace_root>/<repo>`) clean on `main`.
> 3. Spawn a sibling worktree: `git fetch origin && git worktree add -b <branch> <workspace_root>/wt-<repo>-<task> origin/main`.
> 4. Run all installs, builds, tests, formatters, targeted `git add <files>`, and `gh pr create` strictly inside the worktree.
> 5. If remote push is rejected due to `sync_open_prs_with_main`, run `git pull --rebase origin <branch>`.
> 6. If cloud sync creates duplicate refs (`main (1)`), clean via `find .git/refs -name "* (*" -delete`.
> 7. Never force-push over maintainer-merged PRs; branch fresh from `origin/main` and cherry-pick.
> 8. Prune your own worktree after merge (`git worktree remove ... && git worktree prune`); never touch other agents' worktrees.

---

## Reference Guides

Read only the reference needed for the current task:
- [registry-and-packaging.md](references/registry-and-packaging.md) — OIDC-first PyPI/TestPyPI/npm/NuGet publishing, npm E415 hard-link protection, `cibuildwheel`, WinGet, GitHub Immutable Releases, Windows 11 Smart App Control free release verification (`SHA256SUMS.txt` + SLSA + GPG), and `update_local_desktop.sh`.
- [repo-metadata-and-security.md](references/repo-metadata-and-security.md) — Dependabot alert resolution, npm overrides, `node-gyp ^11.5.0`, SonarCloud S8707, 7-repo metadata/topic baseline inventory, AI-assisted issue templates, and cross-repo alignment protocol.

---

## Versioning Standards: CalSemVer & SemVer

1. **SemVer-Compliant Calendar Versioning (CalSemVer)**:
   - **Format**: `YYYY.M.D` for stable releases (no leading zeroes: `2026.11.3`, never `2026.11.03`).
   - **Pre-releases**: PEP 440 `YYYY.M.DaN` / `bN` / `rcN` (Python, Meson, `uv.lock`) mapped to SemVer 2.0.0 `YYYY.M.D-alpha.N` / `-beta.N` / `-rc.N` (npm `package.json`, NuGet `*.csproj`, WinGet).
   - **Documentation**: `release = "vYYYY.M.DaN"` in `conf.py`, download shields in `README.rst`.
   - **Prerelease Tag Validation in CI**: Workflows comparing package versions to git tags must regex-map `aN` -> `-alpha.N`, `bN` -> `-beta.N`, `rcN` -> `-rc.N`.
   - **Agent Plugin (`plugins/carlkidcrypto-devtools/plugin.json`)**: Whenever `carlkidcrypto-devtools` is updated (either locally or via PR in `shared-workflows`), bump `"version"` in `plugins/carlkidcrypto-devtools/plugin.json` using CalSemVer (`YYYY.M.D`, e.g., `2026.12.14`, without leading zeroes; use `YYYY.M.D+N` or `YYYY.M.D-N` only if needed for same-day revisions) and sync the updated `plugin.json` to the local `~/.gemini/config/plugins/carlkidcrypto-devtools/` mirror.
2. **SWIG & Multi-Language Core Scope**: Strictly **4 languages** — Python, JavaScript, C#, Go (Java excluded).
3. **Specification Collision Protection**: `release_tools/release.sh` must exclude external specification references (e.g. CSA Matter 1.5.1).

---

## Software Requirements Specification Standards

Whenever new capabilities, CI/CD features, or release configurations are added:
1. Update requirement tags in `sphinx_docs_build/source/software_requirements.rst` (`[CICD-xx]`, `[CORE-xx]`).
2. **Single Responsibility**: Each requirement **Shall** test exactly one feature/ecosystem (never stack PyPI + npm, C++ + Python, or multiple sinks in one ID).
3. **Formatting**: Strictly **<= 80 characters** per line, separated by blank lines.

---

## Standardized Release Tools (`release_tools/`)

Always execute version bumps via `./release_tools/release.sh` — **never manually edit version strings file-by-file**:

```bash
./release_tools/release.sh --dry-run <new_version>
./release_tools/release.sh --verify <new_version>
./release_tools/release.sh <new_version> [old_version]
```

Guarantees: atomic multi-language manifest sync (`to_semver()`), pre/post-flight `git grep` audits, and automatic exclusion of `CHANGELOG.md`, `docs/**`, and external specs.

---

## Standard Agent Release Preparation Workflow

1. **Environment Setup**: Use a Python 3.14 venv (`python3.14.venv` or `.venv`) for Sphinx 9.2.0+ (`SPHINXOPTS="-W"`).
2. **Create Release Worktree**: `git worktree add -b chore/bump-v<version> ../wt-<repo>-release-v<version> origin/main`.
3. **Execute Version Bump & Upstream Dependency Audit**:
   - Run `./release_tools/release.sh <version>`.
   - **Mandatory Post-`release.sh` Diff Audit (Shared-Date Dependencies & Numeric Assertions)**: Always inspect `git diff` immediately after `./release_tools/release.sh <version>`. If an upstream pinned dependency (e.g., `purpleair-data-logger==YYYY.M.D` in `docker/requirements.txt` with `--require-hashes`, plus its verification examples in `README.rst` / `TROUBLESHOOTING-WINDOWS-WSL.md`) shares the same CalSemVer date as the repo being bumped, revert those unintended replacements so `--require-hashes` Docker builds do not break. Also check for integer/numeric version assertions (e.g., Matter `softwareVersion` `20261220` -> `20261221` in `vitest/purpleair-endpoint.test.ts`) that dotted-string replacement misses.
   - **Data Logger Upstream Dependency Bump (`ezsnmp_data_logger` / `purpleair_data_logger`)**: Check latest published upstream tag (`ezsnmp` / `purpleair_api`) and sync `pyproject.toml`, `setup.cfg`, `CMakeLists.txt`, `requirements*.txt`, `src/version.cpp`, `include/*/version.h`, `tools/prepare_*`, tests, docs, and CI pins. Keep upstream pins at the latest **published** tag until an upstream release actually ships, and revert accidental replacements in immutable `analysis/data/*.csv`.
   - **Stable Promotion**: When promoting to `YYYY.M.D`, update PyPI classifier to `"Development Status :: 5 - Production/Stable"` and remove stale `--pre` / alpha phrasing.
   - Ensure `.nojekyll` exists for GitHub Pages and `software_requirements.rst` stays <= 80 chars/line.
4. **Verify Locally & Across Target Languages**:
   - Formatters (`black --check .`, `prettier`, `csharpier`, `clang-format`), linters (`yamllint`, `actionlint -shellcheck=`, `flake8`/`oxlint`), and Sphinx `-W` + `validate_readme_rst.py`.
   - Multi-language SWIG repos: verify all 4 languages (Python `pytest`, JS `npm test`, C# `dotnet test`, Go `go test ./...`).
   - Native C/C++ repos: verify **0 native Valgrind leaks** (`check-valgrind-leaks`) and green **SonarCloud Quality Gate** (`query_quality_gates.py`).
5. **Commit, Push & Open PR**: Targeted `git add <files>`, `git commit -m "chore(release): bump version to <version>"`, push, and `gh pr create` targeting `main`.
6. **Monitor CI & Hand Off**: Check `gh pr checks <PR>`, summarize status, and **stop for maintainer review/merge**.
7. **Review Thread Replies**: Reply to every review thread with `Addressed in commit \`<sha>\`: <summary>`.
8. **Post-Merge Verification**: Verify `build_and_publish_to_test_pypi.yml` passes (rerun only infra-dropped `runner_id: 0` jobs if needed), then hand off to the maintainer for formal tag/release publishing.

---

## Same-Day CalSemVer, Prerelease Docs Pruning & Release Notes Backfill

- **Same-Day `.1` Suffix**: Use `YYYY.M.D.1` (e.g. `2026.11.19.1`) for same-day hotfixes.
- **Versioned Docs Pruning**: Wire `carlkidcrypto/shared-workflows/actions/update-versioned-docs@<40-char-sha>` in Sphinx release workflows to normalize `html_V*` -> `html_v*`, prune superseded prerelease dirs (`html_v*a*`, `b*`, `rc*`) on stable releases, and refresh `VERSION_LIST_START`/`END`.
- **Deterministic Release Notes Backfill (HTTP 429 Fallback & Multi-Language Packages)**: Run `git fetch origin tag <tag> --no-tags` inside the target repo checkout (avoiding `git fetch origin --tags` clobber errors on re-tagged historical tags) and create a detached worktree checked out at `<tag>` so manifests match the tagged release, then:
  ```bash
  python3 <workspace_root>/shared-workflows/scripts/generate_release_notes.py \
    --repo carlkidcrypto/<repo> --tag <tag> --publish
  ```
  - For **multi-language repositories** (e.g., `purpleair_api` targeting Python/PyPI, JavaScript/npm, C#/NuGet, and Go), `--ecosystem auto` (or `--ecosystem multi`) automatically detects `python/pyproject.toml`, `javascript/package.json`, `csharp/*.csproj`, and `go/go.mod`, renders per-language `Install / Upgrade` blocks and registry links, and maps PEP 440 prereleases (`aN`/`bN`/`rcN`) to SemVer 2.0.0 (`-alpha.N`/`-beta.N`/`-rc.N`) for npm, NuGet, and Go.

---

## Bundled Scripts

- `scripts/wt_preflight.sh` — Safe worktree `check`, `create`, and `prune` without touching other agents' worktrees.
- `scripts/audit_dependabot_and_shas.py` — Audits open Dependabot alerts and scans workflows for unpinned `uses:` refs (`--repo`, `--all-repos`, `--check-workflows`, `--json`).
- `scripts/post_release_check.py` — Verifies `release`-event workflow runs (with per-job status and cleaned `--allow-escape-sequences` failed-job log tails), live PyPI/npm/NuGet/GitHub Release assets (including exact `pypi_tag_files` count), and optionally backfills + audits release notes (`--repo`, `--tag`, `--update-notes`, `--verify-notes`, `--no-job-details`, `--json`).
- `scripts/triage_release_issues.py` — Cross-references open non-PR issues against merged & open PRs since `--from-tag` (or auto-resolved latest tag / `--stable-only`), categorizing each as `RESOLVED`, `PARTIAL`, `AW_429`, `EXCLUDED` (`--exclude <num>`), or `UNTOUCHED` (`--repo`, `--from-tag`, `--stable-only`, `--exclude`, `--json`).
- `scripts/calsemver_release_helper.py` — Parses/normalizes CalSemVer versions across PEP 440, SemVer 2.0.0, and Sphinx tags, and discovers local Sphinx Python 3.13/3.14 venvs.
- `scripts/update_local_desktop.sh` — Non-editable local desktop app install & smoke test (`--source-dir`, `--python`, `--ezsnmp-spec`).
- `scripts/update_pypi_requirement_hashes.py` — Zero-dependency PyPI SHA-256 hash updater for `--require-hashes` files (`--requirements`, `--pkg name==ver`, `--require-wheel cp314 --require-wheel manylinux`, `--dry-run`, `--json`).

## Dependency-Ordered Fleet Releases & Pre-Publish Gates

- **Bottom-Up Release Sequencing**: Always merge and publish PyPI/npm packages strictly in dependency order:
  1. **Base layer**: `ezsnmp`, `purpleair_api`, `os-specific-runner` (verify PyPI/npm wheels are live).
  2. **Data loggers**: `ezsnmp_data_logger`, `purpleair_data_logger` (bump upstream pins to published base-layer tags; verify `python_tests/test_desktop_packaging.py` has no stale hardcoded `YYYY.MM` or `format_msix_version()` expectations mangled by `release.sh`).
  3. **Downstream containers/plugins**: `purpleair-matterbridge` (only bump `docker/requirements.txt` with `--no-build --require-hashes` after `purpleair_api` and `purpleair_data_logger` wheels are live on PyPI, and match `docker/Dockerfile` `uv venv --python <X.Y>` to the highest Python version with published `manylinux` wheels on PyPI).
- **Mandatory `README.rst` `twine check` Gate Before Release**: Always run `validate_readme_rst.py --skip-urls README.rst` before opening or merging release PRs. Heading underline level skips (e.g. `~` when established levels are `= - ^`) fail `Publish distribution to TestPyPI`/`PyPI` at `twine check`.
- **Audit `release`-Event Runs Too**: When checking post-merge CI failures, query `gh run list --limit 15` across **all events** (not just `--branch main`) so `release`-triggered workflows (`Build and Publish Docker Image`, `PyPI Distributions`, `Auto Update Release Notes`) are never missed.
- **Zsh Targeted Staging in Loops**: In macOS `zsh`, never run `git add $files` on a newline-delimited variable; always use `git diff --name-only | xargs git add`.
