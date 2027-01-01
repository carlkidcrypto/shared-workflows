---
name: ci-cd-workflow-optimization
description: >-
  Guidelines and best practices for creating, optimizing, and maintaining GitHub Actions
  CI/CD workflows across carlkidcrypto repositories (ezsnmp, purpleair_api, ezsnmp_data_logger, etc.).
  Covers smart file-change detection (tj-actions/changed-files), cross-platform step consolidation
  (carlkidcrypto/os-specific-runner), multi-OS matrix builds, wheel packaging (cibuildwheel/delvewheel),
  GitHub Pages doc deployments (.nojekyll), Dependabot multi-ecosystem setup, SonarQube Cloud quality gates,
  and software requirements synchronization.
---

# CI/CD Workflow Optimization & Standards Guide

This skill documents standard architectures, reusable patterns, and quality gates for authoring and optimizing GitHub Actions CI/CD workflows across the `carlkidcrypto` ecosystem (`ezsnmp`, `purpleair_api`, `ezsnmp_data_logger`, `purpleair_data_logger`, `purpleair-matterbridge`, `os-specific-runner`, etc.).

---

## ⚠️ Critical Rule: Maintainer Merge & Publish Boundaries

> [!CAUTION]
> **NEVER merge pull requests, create git release tags, or trigger automated package publishing.**
> - Merging PRs into `main` or release branches is strictly reserved for the maintainer (`@carlkidcrypto`).
> - Publishing GitHub releases, creating git tags (`vYYYY.M.D`), or running deployment workflows (PyPI, npm, NuGet) must never be executed or merged by the agent.
> - The agent prepares branches, updates configurations, verifies checks, opens PRs, and reports status.

---

## Multi-Agent Concurrency & Git Worktree Isolation

> [!IMPORTANT]
> **Always isolate local workflow updates and branch testing using Git Worktrees.**
> Multiple agents (the human maintainer, background workflows, Dependabot, Copilot, and other agentic assistants) operate simultaneously on the host machine. Checking out branches or running dirty builds in `<workspace_root>/<repo>` breaks other agents' working states.
>
> **Mandatory Worktree Workflow**:
> 1. **Check Active Worktrees**: Run `git worktree list` first to discover existing active worktrees, their directory paths, and active branches before switching or adding, preventing branch collisions (`fatal: '<branch>' is already used by worktree at ...`).
> 2. **Keep Primary Checkout Clean**: The primary checkout `<workspace_root>/<repo>` must remain clean on `main` at all times. Never switch branches or leave unstaged/staged dirty files in the primary repository checkout root.
> 3. **Spawn Dedicated Worktree in Sibling Directory**: Place dedicated worktrees in sibling directories (e.g. `<workspace_root>/<repo>-<task-name>` or `<workspace_root>/wt-<repo>-<task-name>`). Never create worktrees in `/tmp` or `~/.gemini/` unless explicitly requested.
>    ```bash
>    # Fetch latest remote references first:
>    git fetch origin
>
>    # For a new feature/fix branch from origin/main:
>    git worktree add -b <branch-name> <workspace_root>/wt-<repo>-<task-name> origin/main
>    cd <workspace_root>/wt-<repo>-<task-name>
>
>    # Or for checking out an existing branch:
>    git worktree add <workspace_root>/wt-<repo>-<task-name> <branch-name>
>    cd <workspace_root>/wt-<repo>-<task-name>
>    ```
> 4. **Execute Everything Inside Worktree**: Run all workflow edits, syntax validation (`actionlint`, `yamllint`), builds, tests, local formatters (`black`, `prettier`, `csharpier`), targeted staging (`git add <files>`), and `gh pr create` strictly inside `<workspace_root>/wt-<repo>-<task-name>`.
> 5. **Handle Upstream & Remote Syncs**: Sibling background agentic workflows (like `sync_open_prs_with_main`) frequently merge `main` into open PR branches while working. If a push is rejected, run `git pull --rebase origin <branch-name>` inside the worktree before retrying.
> 6. **Handle Maintainer-Merged PR Follow-ups**: If an open PR has already been merged into `main` by the maintainer while follow-up commits are prepared, do not force-push over merged commits. Fetch `origin`, branch cleanly from `origin/main` (`git checkout -b <fix-branch> origin/main`), cherry-pick the required commit (`git cherry-pick <sha>`), and submit a new PR cleanly.
> 7. **Clean Pruning**: Never overwrite or delete other agents' active worktrees. Prune your worktree once the PR is merged or closed:
>    ```bash
>    git worktree remove <workspace_root>/wt-<repo>-<task-name>
>    git worktree prune
>    ```
>    Verify `git worktree list` confirms the worktree was cleanly detached without dangling metadata.

---

---

## Core DRY & Pinning Rules

- **DRY Principle (`carlkidcrypto/shared-workflows`)**: Centralize reusable workflows (`reusable_verify_syntax.yml`, `reusable_python_black.yml`, `reusable_clang_format.yml`, `reusable_sphinx_build.yml`, `reusable_auto_changelog.yml`, `reusable_tests_cpp_native.yml`, `reusable_tests_cpp_asan.yml`, `reusable_tests_python.yml`, `reusable_tests_csharp.yml`, `reusable_tests_go.yml`, `reusable_tests_node.yml`, `reusable_desktop_publish.yml`, `reusable_pypi_publish.yml`, `reusable_npm_publish.yml`, `reusable_nuget_publish.yml`, `reusable_winget_publish.yml`), composite actions (`actions/build-wheels`, `actions/check-source-changes`, `actions/check-valgrind-leaks`, `actions/comment-valgrind`, `actions/prepare-windows-netsnmp`, `actions/setup-actionlint`, `actions/setup-copilot-gh-aw`, `actions/setup-git-chglog`, `actions/update-versioned-docs`, `actions/upload-codecov`), shared scripts (`scripts/generate_icon_assets.py`, `scripts/generate_swig_bindings.py`, `scripts/bundle_native_package.py`, `scripts/package_desktop_app.py`), and `gh-aw` shared fragments (`shared/codecov-coverage.md`) in `carlkidcrypto/shared-workflows` and pin via immutable 40-char `@<sha>`.
- **Full 40-Char SHA Verification**: Resolve SHAs programmatically (`git rev-parse <ref>` or `gh api`) and verify resolution before committing—never hand-type or use shortened SHAs.
- **Never Downgrade Dependabot Pins**: Inspect `origin/main:.github/workflows/` first and use targeted edits so Dependabot-bumped SHAs are preserved.
- **Keep `.yml` Focused**: Extract non-trivial scripts into `scripts/` next to `.yml` files.
- **Standard CI Job Timeout (`timeout-minutes: 16`)**: Always set an explicit `timeout-minutes: 16` across all OSes (Linux, macOS, Windows) on standard test, build, and integration CI jobs (unless a specific Docker/multi-arch publish job requires more) so race conditions or deadlocks fail fast instead of burning 30–360 minutes of runner time.
- **Plugin Sync**: Whenever skills or `carlkidcrypto-devtools` files change locally, sync them to `carlkidcrypto/shared-workflows` (`plugins/carlkidcrypto-devtools/`) via PR.

---

## Reference Guides

Read only the specific reference file needed for the current task:

- [workflow-optimization-and-caching.md](references/workflow-optimization-and-caching.md) — Change detection (`changed-files`), `os-specific-runner`, Sphinx 3.14 & Pages, Dependabot, SonarCloud, requirements sync, wheel caching, `verify_syntax.yml`.
- [packaging-and-trusted-publishing.md](references/packaging-and-trusted-publishing.md) — `cibuildwheel`/`delvewheel`, npm & NuGet OIDC, C++17 ANSI, WinGet, `gh release upload`, desktop packaging, Homebrew 7.0.14+ local tap testing.
- [coverage-and-testing.md](references/coverage-and-testing.md) — Multi-language Codecov globs, modular test architecture & flakiness prevention, PR coverage comments, JS bundle analysis.
- [gh-aw-and-shared-workflows.md](references/gh-aw-and-shared-workflows.md) — `gh-aw v1.2.2` compilation/validation, script extraction, and `carlkidcrypto/shared-workflows` DRY standards.
- [cpp-netsnmp-porting.md](references/cpp-netsnmp-porting.md) — `patches/master_src/` parity pipeline, `getopt()`/`optind`/`optreset` C++17 porting pitfalls, and macOS Net-SNMP 5.10 dev env.
- [readme-and-hygiene.md](references/readme-and-hygiene.md) — `README.rst` 4-row `flat-square` badge standard, public-repo PII/path hygiene, and Copilot/`gh-aw` quota-exhaustion fallbacks.

---

## Quota-Resilient Checkpoint Convention (Multi-Repo Sweeps)

When running multi-repository audits, PR sweeps, or CI updates across the `carlkidcrypto` ecosystem:
1. Process repositories in a deterministic order and record per-repository state (`pending`, `in_progress`, `done`, `blocked`, plus PR URL / commit SHA) in a scratch checkpoint file (e.g., `sweep_checkpoint.json` in the conversation scratch directory).
2. Update the checkpoint immediately after each repository completes so a quota limit or session restart never forces re-scanning already-completed repositories.
3. On resume, read the checkpoint file first, skip `done` entries, and continue from the next `pending` or `in_progress` repository.

---

## Quick Fleet & PR CLI One-Liners

Avoid writing ad-hoc inline Python scripts for fleet CI checks, bulk merge-ups, or cancelled-job reruns. All bundled scripts resolve `gh` robustly (even when `/opt/homebrew/bin` or `/usr/local/bin` is not on `PATH`):

```bash
# 1. Scan all 8 carlkidcrypto repos: open PRs (behind_by, mergeable, pass/fail/pend/skip + failed names) + recent PyPI/TestPyPI/NuGet/npm/release runs
python3 scripts/check_open_prs.py --release-runs
python3 scripts/check_open_prs.py --release-runs --json
python3 scripts/check_open_prs.py --failing-only

# 2. Bulk merge-up open -> main PRs across all repos (preview first, then apply)
python3 scripts/merge_up_prs.py --all-repos --dry-run
python3 scripts/merge_up_prs.py --all-repos

# 3. Detect & rerun cancelled/failed GitHub Actions jobs (especially runner_id == 0 infra drops)
python3 scripts/rerun_cancelled_jobs.py --repo carlkidcrypto/ezsnmp --pr <num> --infra-only --dry-run
python3 scripts/rerun_cancelled_jobs.py --repo carlkidcrypto/ezsnmp --pr <num> --infra-only
```

---

## Bundled Scripts

- `scripts/check_open_prs.py` — Scans all 8 `carlkidcrypto` repositories in a single invocation for open PRs (`behind_by`, `mergeable`, base/head topology, `pass`/`fail`/`pending`/`skip` counts, and failed check names) plus recent `PyPI`/`TestPyPI`/`NuGet`/`npm`/`WinGet`/`release` workflow runs (`--repo`, `--failing-only`, `--release-runs`, `--release-limit`, `--json`).
- `scripts/watch_pr_ci.py` — Monitors `gh pr checks` for a specific PR (`--pr <num> --repo <owner/repo> [--wait] [--interval 30] [--max-polls 20] [--json]`), handles pending exit code `8` cleanly, summarizes passed/pending/failed/skipped checks, and optionally fetches `--log-failed` or checks `rerun-failed-jobs` eligibility.
- `scripts/gh_pr_mail.py` — Performs 2-pass PR review/MAIL comment discovery (GraphQL `reviewThreads` + REST `pulls/N/comments` + `issues/N/comments`), posts threaded replies (`--reply-to COMMENT_ID --commit SHA --summary TEXT`), and verifies no unpushed commits remain (`--check-unpushed`).
- `scripts/rerun_cancelled_jobs.py` — Finds workflow runs on a PR or run ID with cancelled/failed jobs (especially `runner_id == 0` infrastructure cancellations) and triggers `rerun-failed-jobs` (`--repo owner/repo`, `--pr N` | `--run-id ID`, `--dry-run`).
- `scripts/lint_ci.sh` — Pre-PR CI validation script checking `HEAD != main` (unless `--allow-main`), verifying no helper scripts exist under `.github/script/` (must be `.github/scripts/`), and running `yamllint`, `actionlint -shellcheck=`, and `black --check`.
- `scripts/triage_ci_failures.py` — Lists failing workflow runs/jobs (including `failed_steps`) on a PR or repository, detects platform infra drops (`conclusion == "cancelled"` with empty steps or `runner_id == 0`), optionally reruns failed jobs, and prints ANSI/Post-job-cleanup-stripped failed step logs with automatic `--allow-escape-sequences` job-log fallback for in-progress runs (`--repo`, `--pr`, `--run-id`, `--job-id`, `--rerun-infra-drops`, `--dry-run`, `--json`, `--max-log-lines`).
- `scripts/pr_review_threads.py` — Lists inline PR review comments, identifies unreplied threads, and posts formatted threaded replies (`Addressed in commit \`<sha>\`: <message>`) (`--repo`, `--pr`, `--unreplied-only`, `--reply-to`, `--commit`, `--message`, `--json`).
- `scripts/merge_up_prs.py` — Lists open PRs targeting `main` (skipping stacked PRs unless `--include-stacked` is passed), runs `gh pr update-branch`, and reports updated vs conflicted PRs (`--repo`, `--pr`, `--all-repos`, `--include-stacked`, `--dry-run`, `--json`).
- `scripts/worktree_hygiene.py` — Scans git repositories under `<workspace_root>/`, verifies primary checkouts are clean on `main`/default branch, lists `git worktree list` entries, flags stale `wt-*` worktrees, and detects/optionally cleans `.git/refs` cloud-sync duplicates (`--root`, `--prune-merged`, `--clean-cloud-refs`, `--dry-run`, `--json`).
- `scripts/validate_workflows.py` — Discovers `.github/workflows/*.yml` and `.md` agentic workflows (or specified files), runs `yamllint` and `actionlint` if installed, and optionally runs `gh aw compile --validate` (`--repo-dir`, `--files`, `--compile-gh-aw`, `--json`).
- `scripts/manage_dependabot.py` — Detects active repository ecosystems (`github-actions`, `pip`, `npm`, `nuget`, `gomod`) and generates or validates `.github/dependabot.yml` with weekly schedules and `chore(deps)` commit prefixes (`--repo-root`, `--generate`, `--validate`, `--output`).

---

## Cross-Repo DRY Sync Checklist

When updating shared workflows, composite actions, `gh-aw` fragments, or `carlkidcrypto-devtools` plugin files, verify synchronization across all 8 `carlkidcrypto` repositories using isolated `<workspace_root>/wt-<repo>-<task>` worktrees:

- [ ] `carlkidcrypto/shared-workflows` — Canonical source for reusable workflows, composite actions, `gh-aw` shared fragments, and `plugins/carlkidcrypto-devtools/`.
- [ ] `carlkidcrypto/ezsnmp` — Native C++17/SWIG Python bindings; verify SHA pins, `cibuildwheel`, and `reusable_*` caller workflows.
- [ ] `carlkidcrypto/ezsnmp_data_logger` — Multi-language CMake/SWIG & desktop packaging; verify SHA pins and `reusable_*` caller workflows.
- [ ] `carlkidcrypto/purpleair_api` — Multi-language Meson/SWIG; verify SHA pins and `reusable_*` caller workflows.
- [ ] `carlkidcrypto/purpleair_data_logger` — Python/C++ telemetry logger & Sphinx docs; verify SHA pins and `reusable_*` caller workflows.
- [ ] `carlkidcrypto/purpleair-matterbridge` — Node.js/TypeScript Matterbridge plugin; verify SHA pins and `reusable_*` caller workflows.
- [ ] `carlkidcrypto/carlkidcrypto.github.io` — Technical blog & Sphinx/GitHub Pages site; verify `reusable_*` caller workflows and `audit_blog_posts.py`.
- [ ] `carlkidcrypto/os-specific-runner` — Cross-platform GitHub Action; verify SHA pins, Node.js bundle, and `reusable_*` caller workflows.

## Reusable Wheel Integration & Inline Script Guardrails

- **Prefer `shared-workflows` Over Inline Matrix Duplication**: When adding new OS/container verification matrices (e.g., Debian `bookworm`/`trixie` `python:<ver>-slim-<release>` containers for PyPI/TestPyPI post-publish verification), add the job and optional matrix input (e.g., `debian-releases`) to `carlkidcrypto/shared-workflows/.github/workflows/reusable_wheel_integration.yml` first, then pin downstream callers (`integration_tests_pypi_wheels.yml`, `integration_tests_test_pypi_wheels.yml`) to the merged `main` 40-char SHA.
- **Verify Docker Hub Tags Before Adding Distro Matrices**: Before adding a Debian/Linux codename (e.g., `forky`), check official tag availability via `curl -s -o /dev/null -w "%{http_code}" https://hub.docker.com/v2/repositories/library/python/tags/<ver>-slim-<codename>/`. Only include codenames returning HTTP `200` and document unreleased codenames in a comment.
- **Inline Python Inside Double-Quoted Bash (`python3 -c "..."`)**: Never use unescaped double quotes (`"`) inside `python3 -c "..."` workflow steps (e.g., `f"| {g['samples']} |"` breaks bash quoting and fails `shellcheck`/`actionlint`). Bind dict values to local variables and use single-quoted f-strings, and always run `actionlint` before pushing.
- **SWIG/C++ Benchmark Summary Aggregation**: In `integration_tests.yml` and `integration_tests_docker.yml`, parse `repeats=(\d+)` from each `test_swig_perf_*.log` header and sum `file_repeats` per metric for the `Samples` column rather than counting `len(avgs)` (runner count).

## macOS Homebrew OpenSSL Cache Guard & PowerShell Fallbacks

- **Self-Healing macOS Net-SNMP Cache (`tests_cpp_native.yml`)**: Cached `/tmp/netsnmp-5.10/lib/pkgconfig/netsnmp.pc` can embed a runner-specific `/opt/homebrew/Cellar/openssl@*/.../lib` path that disappears after runner image updates (`ld: library 'ssl' not found`). Before invoking `prepare_macos_netsnmp.sh`, verify every `/opt/homebrew/Cellar/openssl*` path in `netsnmp.pc` exists; if any is missing, delete `/tmp/netsnmp-5.10` and `cpp_tests/build` to force a clean rebuild.
- **PowerShell-Native Fallback in `os-specific-runner` Windows Blocks**: Never use bash `&&`, `||`, or `(cmd1 || cmd2)` subshells in `windows:` blocks (PowerShell 5.1 rejects them). Temporarily set `$ErrorActionPreference = 'Continue'`, check `if ($LASTEXITCODE -ne 0)` to run the fallback (e.g. `pip install ./third_party/purpleair_api/python`), then restore `$ErrorActionPreference = 'Stop'`.

## Docker Image Slimming & OCI Compression

- **Use `uv python install` Over Source-Compiled CPython**: Install managed multi-version Python toolchains via `uv python install` instead of compiling CPython from source, and drop CPython-only build dependencies (`libbz2-dev`, `libreadline-dev`, `libsqlite3-dev`, `libffi-dev`, `liblzma-dev`, `tk-dev`, etc.) while keeping `gdb` for in-container debugging.
- **BuildKit Bind Mounts & Same-Layer Pruning**: Declare `# syntax=docker/dockerfile:1`, use `RUN --mount=type=bind,source=...,target=...` for transient build inputs instead of `COPY`, pass `--no-cache-dir` to `pip`, and clean package/build caches in the same `RUN` layer.
- **Slim Base Images & Local Validation**: Prefer slim base images (e.g., `debian:13-slim`) and validate locally with `docker build` + in-container tests before stacking follow-up PRs.
- **OCI `zstd` Registry Compression**: Enable `zstd` layer compression (`outputs: type=registry,oci-mediatypes=true,compression=zstd,compression-level=9,force-compression=true`) on `docker/build-push-action` (or pass `compression: zstd` to `reusable_docker_publish.yml`) for faster pulls and smaller registry footprints.
- **Pin `UV_PYTHON_INSTALL_DIR` Outside Docker `VOLUME` Mounts**: When a Dockerfile runs `uv venv --python <ver>` while `HOME` points to a declared `VOLUME` (e.g., `HOME=/data` + `VOLUME ["/data"]`), `uv` installs managed CPython inside `/data/.local/share/uv/python/...`, leaving `/opt/logger-venv/bin/python3` as a dangling symlink (`python3: not found`) whenever a volume is mounted at runtime. Always set `ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python` (outside any `VOLUME`), add a build-time `readlink -f` assertion rejecting `/data/*` targets plus an import smoke test, and verify locally with an empty host directory mounted over every declared `VOLUME` (`-v "$TMPDATA:/data"`).

## CI Reliability & DRY-Migration Guardrails

- **Retry All `raw.githubusercontent.com` Downloads in CI**: Fastly/GitHub periodically returns transient `HTTP 503` (`curl: (22)`, `wget` exit `8`, or `urllib.error.HTTPError: HTTP Error 503: Backend.max_conn reached`). Always pass `--retry 5 --retry-delay 2 --retry-all-errors` to `curl` (or exponential-backoff retries on `429`/`500`/`502`/`503`/`504` in Python downloaders such as `tools/_shared_workflows_loader.py`).
- **`workflow_call` Permission Propagation (`startup_failure`)**: When a reusable workflow adds a job requesting `checks: write` or `pull-requests: write` (even behind a default-`false` `if:` condition such as `publish-test-results`), every caller workflow with top-level `permissions: contents: read` must also grant those permissions on its calling job or GitHub Actions statically rejects the run with `startup_failure`.
- **`--only-binary :all:` + Python 3.14 Sphinx Pins**: Under `reusable_sphinx_build.yml`'s `--only-binary :all:` (SonarCloud `S8541`), legacy `sphinx-js==3.2.2` pins `markupsafe==2.0.1` which has no `cp314` wheel; bump to `sphinx-js>=5.0.3` in consumer `docs/requirements.txt`.
- **Update Workflow-Assertion Unit Tests on DRY Migrations**: Always grep for and update workflow-content unit tests (e.g., `test_desktop_packaging.py`, `test_swig_multilang.py`, `test_bump_netsnmp_version.py`) whenever collapsing inline workflows or `.github/actions/*` into `reusable_*.yml`.
- **`hashFiles()` Is Invalid in Job-Level `with:` Inputs**: Do not pass `hashFiles(...)` expressions to `workflow_call` `with:` inputs; omit the input so the inner composite action (e.g., `actions/build-wheels`) evaluates `hashFiles(...)` at step level.

## Native Build & Self-Hosted Matrix Caching Invariants

- **Align `CCACHE_DIR` with `actions/cache`**: Always export `CCACHE_DIR` (e.g., `${CACHE_ROOT}/ccache` via `$GITHUB_ENV`) and pass `${{ env.CCACHE_DIR }}` to `actions/cache` so ccache does not silently write to its platform default while `actions/cache` archives a different path.
- **Persistent Host Cache on Self-Hosted Runners**: Never point self-hosted caches at ephemeral `runner.temp`; use a persistent host-provisioned directory scoped by OS/arch/job (e.g., `/var/cache/actions-runner/${RUNNER_OS}-${RUNNER_ARCH}/${GITHUB_JOB}`).
- **Gate All `actions/cache` Steps on Self-Hosted Runners**: Apply `if: ${{ !inputs.is_self_hosted }}` to *every* `actions/cache` step (both `ccache` and native dependency prefixes like Net-SNMP) unless explicitly documenting a remote-cache exception.
- **Encode `libc` and `openssl` ABI in Cache Keys**: Include a resolved `libc_tag` (`glibc`/`musl`/`darwin`/`msvc`) in both exact keys and `restore-keys`, and include the resolved `openssl_abi` in exact Net-SNMP prefix keys so OpenSSL upgrades invalidate stale prefixes.
- **Never Interpolate `${{ inputs.* }}` Directly in Shell `run:` Blocks**: Pass all `workflow_call` inputs via step `env:` and quote shell variables to prevent command injection (especially on self-hosted runners).
- **Keep `actions/cache` `key:` Single-Line**: Never use multi-line folded YAML (`key: >-`) for cache keys—YAML folds line breaks into spaces, silently breaking `restore-keys` prefix matching.
- **Use `set -euo pipefail` + Full Self-Hosted ABI Paths**: Guard ABI probe pipelines (`openssl version | awk ...`) with `set -euo pipefail` or `command -v` so missing binaries cannot leave empty discriminators, and include `libc`, `compiler_tag`, `openssl_abi`, and config hash in self-hosted prefix paths.
- **Self-Hosted Cache Path Validation, PR Isolation & Atomic Staging**: Validate caller-supplied path tokens against `^[A-Za-z0-9._-]+$` **plus** explicit `val != "." && val != ".." && val != *".."*` checks (since the regex alone allows `.`/`..`), confine `self_hosted_cache_base` with a boundary-aware prefix test (`base == ROOT || base == ROOT/*`, never unanchored `ROOT*`), hash full `GITHUB_REF` (avoiding lossy `GITHUB_REF_NAME` slash replacement collisions), isolate untrusted `pull_request` events from writing persistent host caches, stage shared prefix builds into run-unique temp directories with atomic `mv -n`, and split Linux/macOS `ccache c++` from Windows MSVC `sccache` (caching a unified `COMPILER_CACHE_DIR` pointing to `CCACHE_DIR` on POSIX and `SCCACHE_DIR` on Windows, and passing `EZSNMP_NETSNMP_INCLUDE_DIR`/`EZSNMP_NETSNMP_LIB_DIR` on MSVC).
