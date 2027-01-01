---
name: docs-continuous-improvement
description: >-
  Run the Document Continuous Improvement Agent (docs_continuous_improvement.md) locally
  across one or all carlkidcrypto repositories in single or multi-iteration stacked PR chains,
  feeding forward each iteration's recommendations into the next PR while enforcing single-target
  scope, audit_docs.py / RST / Sphinx -W validation, and maintainer-only merge boundaries.
---

# Documentation Continuous Improvement (Local Stacked Feed-Forward Runner)

Use this skill when running `.github/workflows/docs_continuous_improvement.md` locally across one or more `carlkidcrypto` repositories — especially for multi-iteration stacked PR campaigns (e.g., 3–5 iterations per repository) where each iteration's **Feed-Forward Recommendations** drive the next stacked PR.

---

## ⚠️ Non-Negotiable Guardrails

- **NEVER merge pull requests or publish releases**: `gh pr merge`, `--admin`, `--squash`, `git merge` into `main`, `git tag`, and `gh release create` are strictly reserved for `@carlkidcrypto`.
- **Documentation / Docstring Only**: Never change runtime logic, control flow, or public API signatures. Only edit documentation files (`.rst`, `.md`, `action.yml` descriptions, Sphinx sources) and code docstrings/comments.
- **Worktree Isolation**: Keep primary checkouts (`<workspace_root>/<repo>`) permanently clean on `main`. Do all work in a dedicated sibling worktree (`<workspace_root>/wt-<repo>-docs-stack`), and remove/prune it when finished.
- **Targeted Staging Only**: Always run `git add <file1> <file2>` — never `git add -A` or `git add .`.
- **Single-Target Scope**: Limit each iteration to **1–2 documentation files or 1 module's docstrings (1–3 focused, high-value improvements)**. Never attempt a repository-wide rewrite in a single PR.
- **No Churn**: If an iteration finds zero meaningful improvements remaining, stop the stack early rather than creating low-value edits.

---

## Objective Stopping Rubric (`P0` / `P1` vs. `P2` / `P3`)

Every candidate documentation change must be classified against this rubric before opening a PR. **Only `P0` and `P1` items justify opening a PR or continuing a stacked chain.**

| Priority | Actionable? | Criteria & Concrete Examples |
| :--- | :---: | :--- |
| **`P0` — Correctness / Build Defect** | **Yes (Must Fix)** | Broken links (`404`), broken or non-executable CLI/build/test commands, inverted or factually wrong behavior/requirements, Sphinx `-W` / `rst2html` / `validate_readme_rst.py` errors, `audit_docs.py` findings, `software_requirements.rst` lines `> 80` chars. |
| **`P1` — Coverage / Drift Gap** | **Yes (Should Fix)** | Stale version pins/Python/Node/Docker versions vs. manifests, undocumented public classes/functions/methods/CLI flags/REST endpoints/env vars, missing config schema sections or examples for supported features. |
| **`P2` — Minor Clarity / Polish** | **No (Stop / `noop`)** | Rewording already-accurate prose, reordering bullets, synonym swaps, expanding an already-complete docstring with redundant phrasing. |
| **`P3` — Cosmetic / Subjective** | **No (Stop / `noop`)** | Purely stylistic formatting tweaks that do not fix a linter/validator error or factual gap. |

### Convergence & Batch-Cap Rules

1. **Early-Stop Condition**: Before starting iteration `k`, inspect the feed-forward backlog from iteration `k - 1`. If **zero `P0` or `P1` items remain**, halt the stack immediately (emit `noop` / report "0 P0/P1 doc defects remaining") instead of padding remaining iterations with `P2/P3` churn.
2. **Tag Every Feed-Forward Item**: Prefix each recommendation in the PR body with `[P0]` or `[P1]` (and list any optional `[P2]` notes separately as non-blocking) so the next iteration can decide unambiguously whether to continue or stop.
3. **Recommended Stack Depth**: Cap each wave at **3–5 stacked PRs** per repository (`N <= 5`). Wait for `@carlkidcrypto` to merge the wave into `main` before starting another wave so deep rebase cascades and redundant CI runs are avoided.
4. **Steady-State Handoff**: Once a repository reaches `0` `P0/P1` items, rely on the scheduled weekly `docs_continuous_improvement.md` workflow to catch new drift as code changes.

---

## 1. Fleet Discovery & Collision Check

Before starting a multi-repo run, run `scripts/discover_docs_targets.py` (supports `--json` and `--no-fetch`) to discover which local repositories ship `.github/workflows/docs_continuous_improvement.md` and list existing open docs PRs so iterations do not duplicate open work:

```bash
for r in shared-workflows ezsnmp ezsnmp_data_logger purpleair_api purpleair_data_logger purpleair-matterbridge carlkidcrypto.github.io os-specific-runner; do
  p="$HOME/Github/$r"
  [ -d "$p" ] || continue
  git -C "$p" fetch origin main >/dev/null 2>&1 || true
  has_wf=$(git -C "$p" ls-tree origin/main:.github/workflows 2>/dev/null | grep -c 'docs_continuous_improvement.md' || true)
  open_docs=$(gh pr list --repo "carlkidcrypto/$r" --state open --json number,headRefName,title --jq '[.[] | select(.title | test("docs"; "i"))] | length' 2>/dev/null || echo '?')
  echo "$r | has_docs_wf=$has_wf | open_docs_prs=$open_docs"
done
```

If an open docs PR already exists in a repository, inspect its changed files (`gh pr view <N> --repo carlkidcrypto/<repo> --json files`) and either target complementary files or stack Iteration 1 on top of that PR's head branch.

---

## 2. N-Iteration Stacked Feed-Forward Protocol

For each target repository `<repo>` and iteration count `N` (typically `N = 5`):

1. **Read Repo Rules**: Inspect `origin/main:.github/workflows/docs_continuous_improvement.md` and `shared-workflows/shared/docs-continuous-improvement-core.md` for repo-specific constraints (e.g., `<= 80 chars/line` for `sphinx_docs_build/source/software_requirements.rst`, RST heading underline consistency, Doxygen/Sphinx `-W` zero-warnings).
2. **Create Isolated Worktree**:
   ```bash
   git -C "$HOME/Github/<repo>" worktree add -B docs/ci-stack-iter-1 "$HOME/Github/wt-<repo>-docs-stack" origin/main
   ```
3. **Loop `iter = 1 .. N`**:
   - **Branch & Base**:
     - `iter == 1`: branch `docs/ci-stack-iter-1`, PR base `main`.
     - `iter >= 2`: `git checkout -b docs/ci-stack-iter-<iter>` from `docs/ci-stack-iter-<iter-1>`, PR base `docs/ci-stack-iter-<iter-1>`.
   - **Select Target (Feed-Forward)**:
     - On `iter == 1`: Run `audit_docs.py` and survey READMEs, Sphinx docs, and docstrings; pick the #1 highest-impact target for Iteration 1 and draft a prioritized backlog of `N - 1` concrete recommendations for Iterations `2..N`.
     - On `iter >= 2`: Consume the top prioritized recommendation emitted by Iteration `iter - 1`, verify it is still valid against the current branch state, apply 1–3 focused improvements to 1–2 files, and emit updated feed-forward recommendations for `iter + 1`.
   - **Mandatory Per-Iteration Validation**:
     - Run `audit_docs.py` with `--source-dir <pkg>` for Python packages (`ezsnmp`, `ezsnmp_data_logger`, `python/purpleair_api`, `purpleair_data_logger`) so package docstrings are audited alongside docs and `sphinx_docs_build/source/**`: `python3 <workspace_root>/shared-workflows/scripts/audit_docs.py --source-dir <pkg>`
     - If `README.rst` changed: `python3 <workspace_root>/shared-workflows/plugins/carlkidcrypto-devtools/skills/repo-fleet-ops/scripts/validate_readme_rst.py --skip-urls README.rst`
     - If `.py` files changed: `black --check <modified_py_files>` (default line length `88`) and fast unit tests where applicable.
     - If `.ts`/`.js`/`.md` files changed in a Prettier repo: `npx prettier --check <modified_files>`.
     - If Sphinx `.rst` files changed: verify zero RST errors / `sphinx-build -b html -W` where available.
     - Never edit generated HTML artifacts (`docs/html_*`, `docs/build/`).
   - **Commit, Push & Open Stacked Draft PR**:
     ```bash
     git add <modified_files>
     git commit -m "docs(iter-<iter>): <concise summary>"
     git push -u origin docs/ci-stack-iter-<iter>
     gh pr create --draft \
       --repo carlkidcrypto/<repo> \
       --base <base_branch> \
       --head docs/ci-stack-iter-<iter> \
       --label documentation \
       --title "[docs-improvement] (Iter <iter>/<N>) <concise summary>" \
       --body "<stack header + changes + validation + Feed-Forward Recommendations>"
     ```
     Each PR body **must** include:
     - **Stack Position**: `Iteration <iter>/<N>` — stacked on `#<prev_pr>` (`<base_branch>`).
     - **Changes Made**: Bullet list of files and focused improvements.
     - **Verification**: Exact commands run and pass status.
     - **Feed-Forward Recommendations for Iteration `<iter+1>`** (or **Remaining Follow-Ups** on the final iteration).
4. **Clean Up Worktree**:
   ```bash
   git -C "$HOME/Github/<repo>" worktree remove "$HOME/Github/wt-<repo>-docs-stack"
   git -C "$HOME/Github/<repo>" worktree prune
   ```

---

## 3. Parallel Multi-Repository Fan-Out

When running across multiple repositories simultaneously (e.g., all 6 repositories with `docs_continuous_improvement.md`):
- Spawn **one dedicated subagent per repository** in parallel (each owning its own isolated sibling worktree `wt-<repo>-docs-stack` so there are zero cross-repo git collisions).
- Keep the parent coordinator responsible for fleet discovery, subagent supervision, and compiling a unified markdown summary table of all stacked PR chains (`Repo | Stack Order (Iter 1 -> N) | Key Improvements | Validation`).
- On Windows 11 + WSL2, execute `git push` and `gh` inside WSL2 (`wsl -d Ubuntu-24.04 -- ...`) with `GIT_TERMINAL_PROMPT=0` and `PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"` (passing `-c "credential.helper=!$HOME/.local/bin/gh auth git-credential"` if `git push` reports terminal prompts disabled).
- **Subagent Teardown**: Once all parallel repo subagents have reported their final PR tables and removed their worktrees, explicitly terminate completed subagents (`manage_subagents(Action="kill", ...)`) so none linger in `waiting_for_dependents` state in the UI.
