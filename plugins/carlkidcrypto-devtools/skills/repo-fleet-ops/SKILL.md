---
name: repo-fleet-ops
description: >-
  Fleet-wide repository operations across carlkidcrypto repositories: cross-repo open PR/CI/Codecov/review-mail
  audits, worktree-isolated PR main merge-ups, shared-workflows 40-char SHA propagation, README.rst strict +
  badge SVG validation, and GitHub Release notes auditing/backfill.
---

# Repo Fleet Operations

Standardized, non-destructive scripts for multi-repository maintenance across the `carlkidcrypto` ecosystem (`shared-workflows`, `ezsnmp`, `ezsnmp_data_logger`, `purpleair_api`, `purpleair_data_logger`, `purpleair-matterbridge`, `carlkidcrypto.github.io`, `os-specific-runner`).

## Safety Invariants

- **Never merge PRs** (`gh pr merge` is strictly reserved for `@carlkidcrypto`).
- **Keep PR descriptions in sync**: Whenever follow-up commits alter a PR's design, scope, or verification — especially after addressing review comments / Mail items — always update the PR title and body via `gh pr edit` in addition to posting threaded replies with commit SHAs.
- **Verify PR Titles Match Actual Diffs & Standalone Validators Isolate Globals**: Never claim a tool/version upgrade in a PR title or body if the base branch already pins that version (verify against `git diff`). When adding strict standalone validator modes (e.g., `validate_blog_code.py --check-standalone`), disable injected convenience globals (`inject_globals=False`) so missing imports are never masked.
- **Never mutate primary clones** (`<workspace_root>/<repo>` stays clean on `main`).
- **Isolate all edits in worktrees** (`<workspace_root>/wt-<repo>-<task>`), and prune worktrees when finished.
- **No personal paths** in committed files or scripts (use `$HOME`, `<workspace_root>`, or CLI flags).
- **Windows / WSL2 Workspace Root Override**: On Windows 11 + WSL2 (`Ubuntu-24.04`), set `WORKSPACE_ROOT=$HOME/Github` (or pass `--root`) when running fleet scripts whose default workspace path targets macOS `~/Documents/GitHub`.
- **Multi-Agent PR & Mirror Coordination**: Before committing or pushing changes to `shared-workflows`, inspect both active sibling worktrees (`git worktree list` + read-only `git status -s`) and open PR file lists (`gh pr list --state open --json number,headRefName,files`) to drop or defer overlapping edits. Reserve `robocopy /MIR` for post-merge `origin/main` refreshes; while sibling PRs are in flight, copy only your modified files (or run `robocopy /E /XC /XN /XO` without `/MIR`) so sibling files in the local mirror are preserved.

---

## Quick Fleet CI & Maintenance One-Liners

Prefer these bundled CLI one-liners over ad-hoc inline Python scripts (all scripts resolve `gh` robustly even when `/opt/homebrew/bin` or `/usr/local/bin` is not in `PATH`):

```bash
# Fleet-wide open PRs (behind_by, mergeable, pass/fail/pend/skip + failed checks) & recent PyPI/TestPyPI/NuGet/npm/release runs
python3 ../ci-cd-workflow-optimization/scripts/check_open_prs.py --release-runs
python3 ../ci-cd-workflow-optimization/scripts/check_open_prs.py --release-runs --json

# Bulk PR merge-up via GitHub API (preview first, then apply)
python3 ../ci-cd-workflow-optimization/scripts/merge_up_prs.py --all-repos --dry-run
python3 ../ci-cd-workflow-optimization/scripts/merge_up_prs.py --all-repos

# Rerun infra-cancelled (runner_id == 0) GitHub Actions jobs on a PR or run ID
python3 ../ci-cd-workflow-optimization/scripts/rerun_cancelled_jobs.py --repo carlkidcrypto/<repo> --pr <num> --infra-only --dry-run
python3 ../ci-cd-workflow-optimization/scripts/rerun_cancelled_jobs.py --repo carlkidcrypto/<repo> --pr <num> --infra-only

# Fleet PR + Codecov + unanswered review-mail audit & worktree-isolated git merge-up
python3 scripts/audit_open_prs.py
python3 scripts/sync_prs_with_main.py --dry-run
```

---

## Bundled Scripts

All scripts live in `scripts/` relative to this skill directory and support `--help` and `--json`.

### 1. Audit Open PRs, CI, Codecov & Review Mail

```bash
python3 scripts/audit_open_prs.py
python3 scripts/audit_open_prs.py --all-repos --show-threads --check-worktrees
python3 scripts/audit_open_prs.py --repo ezsnmp --failing-only
```

Queries `gh pr list`, `gh pr checks`, `compare/{base}...{head}`, issue comments, and pull review comments across ecosystem repos (or all non-archived repos with `--all-repos`):
- Reports base/head branches, `behind_by` commit counts, stacked PR parents (`[stacked on #<parent>]`), `mergeable` state, and CI `pass`/`fail`/`pending` counts.
- Detects Codecov check/comment presence.
- Counts unanswered review-mail root comments (with `--show-threads` printing every `comment_id`, `path:line`, author, and body preview).
- With `--check-worktrees`, cross-references open PR head branches against local `git worktree list` to surface `[WORKTREE COLLISION]` warnings upfront (use `git worktree add --detach ... origin/<branch>` + `git push origin HEAD:refs/heads/<branch>` when a branch is already checked out elsewhere).
- **Stacked PR Merge-Up Order**: When `[stacked on #<parent>]` chains appear (e.g., `carlkidcrypto.github.io` blog stacks), always merge `origin/main` into the stack root first and cascade merges bottom-up through each child branch sequentially.

### 2. Worktree-Isolated PR Sync with `origin/main`

```bash
python3 scripts/sync_prs_with_main.py --dry-run
python3 scripts/sync_prs_with_main.py --repo ezsnmp --pr 1475
```

For each open `-> main` PR whose `origin/<head>` is behind `origin/main`:
- Creates a detached worktree at `<workspace_root>/wt-<repo>-sync-<pr>`.
- Runs `git merge --no-edit origin/main` and pushes `HEAD:<headRefName>` (unless `--no-push` or `--dry-run`).
- Aborts and reports conflicting files cleanly on merge conflict, then removes and prunes the worktree.

### 3. Bump `carlkidcrypto/shared-workflows` 40-Char SHA

```bash
python3 scripts/bump_shared_workflows_sha.py --dry-run
python3 scripts/bump_shared_workflows_sha.py --repo ezsnmp --apply --commit --compile-gh-aw --prune-old-aw-imports
python3 scripts/bump_shared_workflows_sha.py --branch chore/bump-shared-workflows-<short-sha> --apply --compile-gh-aw --prune-old-aw-imports --open-prs
```

- Resolves the 40-character SHA of `carlkidcrypto/shared-workflows` via `git rev-parse` (or `gh api` fallback).
- Always pass a unique `--branch chore/bump-shared-workflows-<short-sha>` when opening fresh bump PRs so it does not collide with a leftover local `chore/bump-shared-workflows-sha` branch from a prior run.
- Scans `.github/workflows/*.yml`, `.github/actions/*/action.yml`, and `.github/workflows/*.md` for `carlkidcrypto/shared-workflows...@<sha>`.
- With `--apply`, creates `<workspace_root>/wt-<repo>-bump-sha` from `origin/main`, updates pins in place, optionally commits (`--commit`), or runs `actionlint`, pushes, opens PRs against `main`, and prunes worktrees (`--open-prs`).
- **Always Compile `gh-aw` When `.md` Workflows Change (`--compile-gh-aw`)**: Whenever `.github/workflows/*.md` files are modified during a `shared-workflows` SHA bump, **always** pass `--compile-gh-aw --prune-old-aw-imports` (or run `gh aw upgrade && gh aw compile --validate` in the worktree and commit updated `*.lock.yml`, `.github/aw/actions-lock.json`, and `.github/aw/imports/<owner>/<repo>/<new-sha>/` in the same commit). Skipping compilation leaves `.lock.yml` frontmatter hashes out of sync and triggers `[aw] ...: has stale lock file` (`stale_lock_file_failed`) failures across the fleet.
- **In-Place Reuse of Open Bump PRs (Zero Duplicates)**: Before opening a new SHA-bump PR in any consumer repository, check `gh pr list --repo <owner>/<repo> --state open --json number,headRefName` for an existing open `bump-shared-workflows` PR. Update any still-open bump PR **in place** (check out its branch in an isolated worktree, update pins to the new 40-char SHA, recompile `gh-aw` if `.md` workflows changed, push, and update the PR title/body via `gh pr edit`) instead of creating duplicate conflicting PRs. Only open a fresh PR when the previous bump PR has already been merged or closed, and always prune temporary bump worktrees immediately after pushing.

### 4. Validate `README.rst` & Badge SVG Health

```bash
python3 scripts/validate_readme_rst.py /path/to/README.rst
python3 scripts/validate_readme_rst.py --probe-url https://img.shields.io/npm/v/purpleair-data-logger?style=flat-square
```

- Runs `rst2html --strict` (or `--halt-level 2`) on `README.rst` to catch reStructuredText syntax/link errors.
- Verifies no `.github/README.*` file exists alongside the root `README.rst` (GitHub renders `.github/README.*` ahead of the root README; name `.github/` docs `.github/AI_TOOLING.md` instead).
- Fetches every `.. image::`, `.. figure::`, and `.. |Sub| image::` substitution URL and verifies HTTP `200` with no `not found`, `missing`, or `invalid` SVG error text (automatically falling back to `curl` on macOS SSL errors).

### 5. Audit & Backfill GitHub Release Notes

```bash
python3 scripts/audit_release_notes.py --repo ezsnmp
python3 scripts/audit_release_notes.py --repo os-specific-runner --tag v2.2.0 --apply
```

- Audits releases via `gh api .../releases` for missing `auto_release_notes` sections (`Compared to:` / `**Full Changelog**:`, `## ` headers, or `(pypi.org/redacted)` links).
- Runs in dry-run mode by default; pass `--apply` to backfill missing notes via `gh release edit`.
- **Prefer Canonical Deterministic Generator (Multi-Language Aware)**: Run `python3 <workspace_root>/shared-workflows/scripts/generate_release_notes.py --repo carlkidcrypto/<repo> --tag <tag> --publish` from a detached worktree checked out at `<tag>` (or `origin/main`) rather than hand-authoring release bodies, then verify conformance with `audit_release_notes.py --repo <repo>`. For multi-language repositories (`purpleair_api` with `python/`, `javascript/`, `csharp/`, `go/`), `--ecosystem auto` automatically emits PyPI, npm, NuGet, and Go install blocks with PEP 440 -> SemVer prerelease conversion. (Always run from the target repo's own worktree directory — never from another repo's cwd — so `git log` and manifest detection reflect the target repository.)

### 6. Close `gh-aw` Copilot HTTP 429 Rate-Limit Issues

```bash
python3 scripts/close_aw_rate_limit_issues.py
python3 scripts/close_aw_rate_limit_issues.py --repo ezsnmp --verify-logs
python3 scripts/close_aw_rate_limit_issues.py --verify-logs --apply
```

- Scans open issues across `--repo` (or all `DEFAULT_REPOS` when `--repo` is omitted) for genuine `gh-aw` Copilot HTTP 429 rate-limit / credit-exhaustion failure issues (`app/github-actions` / `github-actions[bot]` or `agentic-workflows` label; title `hit engine rate limit (HTTP 429)`, or `had a request rejected` with `Engine HTTP error codes: 429` / `failure_cause: request_rejection` — including issues prefixed with `<!-- gh-aw-threat-engine-error -->` when the underlying failure is HTTP 429, like `ezsnmp#1729` — or body `engine_rate_limit_429` + `engine: copilot` + `gh-aw-failure-issue: true`), explicitly excluding `[aw] Detection Runs`, `[aw] No-Op Runs`, and `activation failed`.
- Runs in dry-run mode by default; pass `--apply` to post the explanatory comment and close each matched issue as `"not planned"`.
- Pass `--verify-logs` to extract the Actions `run_id` from each issue body and verify `gh run view <id> --log-failed` contains `ai_credits_rate_limit_error`, `errorCodes=[429]`, or `errorTypes=["rate_limit"]` before closing.

### 7. Retarget Stacked PRs & Cascade Stack Merges

```bash
python3 scripts/retarget_stacked_pr.py --repo carlkidcrypto/ezsnmp --pr 1530 --base main --dry-run
python3 scripts/retarget_stacked_pr.py --repo carlkidcrypto/ezsnmp --pr 1530 --base main
python3 scripts/sync_pr_stack.py --repo carlkidcrypto/purpleair_api --root-pr 605
python3 scripts/sync_pr_stack.py --repo carlkidcrypto/purpleair_api --root-pr 605 --apply
```

- Queries `GET /repos/{owner}/{repo}/pulls/{pr}` to detect whether GitHub still associates the PR with a stack (`.stack.number`), which causes `gh pr edit --base` to fail with `Cannot change the base branch because the pull request is part of a stack`.
- When a stack is attached, calls `POST /repos/{owner}/{repo}/stacks/{stack_number}/unstack` first and then retargets the PR via `gh pr edit --base <branch>`.
- Supports `--dry-run` and `--json`.

### 8. Inspect PR CI Checks & Rerun Failed Runs

```bash
python3 scripts/inspect_pr_ci.py --repo carlkidcrypto/ezsnmp --pr 1530
python3 scripts/inspect_pr_ci.py --repo carlkidcrypto/ezsnmp --pr 1530 --rerun-failed
```

- Summarizes `statusCheckRollup` counts (`pass`, `fail`, `pending`, `skipped`), lists every non-passing check with its workflow name, `run_id`, and `job_id`, and avoids ad-hoc `gh pr view --json statusCheckRollup` Python one-liners.
- Pass `--rerun-failed` (optionally with `--dry-run`) to trigger `POST /repos/{owner}/{repo}/actions/runs/{run_id}/rerun-failed-jobs` for every unique failed Actions run on the PR.

### 9. Upload Anonymized Issue/PR Screenshots (`ci-screenshots` Orphan Branch)

```bash
python3 scripts/upload_issue_screenshot.py --repo-dir /path/to/repo --files img1.png img2.png --dry-run
python3 scripts/upload_issue_screenshot.py --repo-dir /path/to/repo --files img1.png img2.png
```

- Copies anonymized screenshots into an isolated worktree on the orphan `ci-screenshots` branch, commits and pushes, prints pinned 40-char commit SHA `raw.githubusercontent.com` Markdown image tags, and prunes the temporary worktree.

### 10. Audit Default-Branch (`main`) CI Runs Across Fleet

```bash
python3 scripts/audit_main_ci.py
python3 scripts/audit_main_ci.py --repo ezsnmp --include-release-events
python3 scripts/audit_main_ci.py --rerun-infra --dry-run
```

- Audits recent default-branch (`main`) workflow runs across all 8 fleet repos (or specified `--repo`s), checking latest completed run per workflow (or all runs with `--all-runs`) and optionally `release`-event runs (`--include-release-events`).
- Classifies non-success runs into `COPILOT_429`, `INFRA_CANCELLED` (with optional `--rerun-infra`), or `REAL_FAILURE` (extracting failing job/step names and cleaned log tails via `gh api --allow-escape-sequences`).

### 11. Audit Fleet DRY & `shared-workflows` Adoption

```bash
python3 scripts/audit_fleet_dry.py
python3 scripts/audit_fleet_dry.py --root "$WORKSPACE_ROOT" --no-fetch --json
```

- Read-only scan of `origin/main` across all 8 ecosystem clones via `git ls-tree`/`git show` (never mutates working trees).
- Reports `shared-workflows` 40-char SHA pin drift, repeated/large inline `.github/workflows/*.yml` vs. `reusable_*.yml` callers, local `.github/actions/*` duplicating `shared-workflows/actions/*`, `gh-aw` `.md` workflows missing `shared-workflows/shared/` imports, and repeated helper scripts across `.github/scripts/`, `tools/`, `release_tools/`, and `scripts/` grouped by SHA-256 content hash.

---

## Cross-Repo Configuration Synchronization (`multi-repo-sync`)

When propagating standardized templates or configs across the fleet (using `ezsnmp` as the reference repository):

### Standard Configuration Items
- **GitHub Issue & PR Templates**: `.github/ISSUE_TEMPLATE/`, `.github/PULL_REQUEST_TEMPLATE.md` (respect repo-specific naming such as lowercase `pull_request_template.md` in `purpleair_api`).
- **CI & Agentic Workflows**: `.github/workflows/*.yml` and `.github/workflows/*.md` (always explicitly whitelist `api.github.com` instead of `agy` and recompile with `gh aw compile`).
- **Dependabot**: `.github/dependabot.yml`.
- **SonarQube Cloud Exclusions**: Root `.sonarcloud.properties` on `main` with `sonar.exclusions=docs/**` and `sonar.cpd.exclusions=docs/**` (`_build/**,docs/**` for `carlkidcrypto.github.io`).
- **Release Tools**: `release_tools/release.sh`.
- **README Star History Chart**: Every repo's `README.rst` includes a `Star History` section (`https://api.star-history.com/chart?repos=carlkidcrypto/<repo>&type=date&legend=bottom-right` with `:target: https://www.star-history.com/?repos=carlkidcrypto%2F<repo>&type=date&legend=bottom-right`) immediately before any `----` AI disclaimer footer.

### Sync Steps
1. Fetch latest `origin/main` across target repos and create isolated sibling worktrees (`wt-<repo>-sync-<topic>` on branch `chore/sync-<topic>` or `feature/sync-<topic>`).
2. Adapt runtime/platform specifics per repo (Python vs Node.js/TypeScript vs C++/SWIG).
3. Commit with conventional messages (e.g. `chore(github): sync <item> with ezsnmp conventions`), push, and open PRs via `gh pr create --base main`. **Never merge PRs.**

---

## Quick Fleet Git Status & Test Dispatch

Run a quick clean/branch audit across all ecosystem clones (adjust `WORKSPACE_ROOT` as needed):

```bash
python3 -c "
import os, subprocess
root = os.environ.get('WORKSPACE_ROOT', os.path.expanduser('~/Github'))
repos = ['shared-workflows', 'ezsnmp', 'ezsnmp_data_logger', 'purpleair_api', 'purpleair_data_logger', 'os-specific-runner', 'purpleair-matterbridge', 'carlkidcrypto.github.io']
for r in repos:
    p = os.path.join(root, r)
    if not os.path.isdir(p):
        continue
    status = subprocess.check_output(['git', 'status', '-s'], cwd=p).decode().strip()
    branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=p).decode().strip()
    print(f'[{r}] ({branch}): {status if status else \"Clean\"}')
"
```

Common per-repo test entry points (run inside a sibling worktree):
- **Python (`ezsnmp`, `purpleair_api`, `purpleair_data_logger`)**: `pytest` (or `cd tests && python3 -m unittest`)
- **Node / TypeScript (`purpleair-matterbridge`, `os-specific-runner`)**: `npm test`
- **Blog / Docs (`carlkidcrypto.github.io`)**: `.venv/bin/sphinx-build -b html source _build/html -W`

---

### External Upstream Contributions & Issue Hygiene
- **Auto-linked references**: Never wrap `#1234` issue/PR references in backticks in GitHub issues or comments (backticks prevent GitHub auto-linking).
- **AI disclosure**: Include a brief footer noting AI assistance on behalf of `@carlkidcrypto` when posting issues or comments on external repositories.
- **Read target repo rules first**: Inspect `AGENTS.md`, `CONTRIBUTING.md`, linter pins, docs rules, and formal-verification hooks (e.g., LibrePhotos's zero-comment check and TLA+ `verification/stateful-paths.json`) before writing POC code in a fork.
- **Independent verification of third-party suggestions**: Evaluate edge cases raised in comments on their merits and write independent tests rather than copying third-party code.
- **Cross-Fork Stacked PRs**: GitHub only lets cross-fork PRs target branches in the upstream repo (not branches on your fork). Sync `origin/<default>` to `upstream/<default>`, build and validate all clean stacked branches (`1..N`) in sibling worktrees on the fork, and open **PR 1** against `upstream:<default>` with a roadmap table linking branches `2..N`. After each PR merges (especially via squash or rebase merge), fetch `upstream/<default>`, restack the next branch onto it (`git rebase --onto upstream/<default> <old-parent-tip> <next-branch>`), push with `git push --force-with-lease origin <next-branch>`, and then open the next PR cleanly without duplicate diff noise.
- **Upstream HACS / Home Assistant Integration PR Hygiene**: Read the upstream repo's `AGENTS.md`, `DESIGN.md`, and `.github/PULL_REQUEST_TEMPLATE.md` before editing; honor hard constraints (no `manifest.json` `version` bumps, keep `manifest.json` keys hassfest-alphabetized after `domain`/`name`, never edit `tests/fixtures/`, avoid `pip install -e .` on Python 3.14 HA repos). Land missing library capabilities via stacked PRs in the `carlkidcrypto` library first, validate locally via `PYTHONPATH=<library-worktree>/python make test`, and open the upstream PR as a **Draft** until the new library version is published to PyPI.
