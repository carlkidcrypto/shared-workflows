# README Standards, Public-Repo Hygiene & Quota Fallbacks

This guide covers `README.rst` badge and syntax conventions, public-repository PII/path hygiene, and fallback procedures when Copilot or `gh-aw` quotas are exhausted.

---

## 1. `README.rst` Per-Ecosystem Badge Grouping & Multi-Language Docs Standard

- **Format & Validation**: Ecosystem READMEs use reStructuredText (`README.rst`), validated with `docutils --halt=2` / `rst2html --strict` and live HTTP-200 SVG checks (use `curl -sS` on macOS rather than system Python `urllib.request`, which lacks bundled CA certs). Never add a version badge for a registry that returns `package not found` (e.g., WinGet prior to `microsoft/winget-pkgs` submission — show the `WinGet Distributions` workflow status badge only).
- **Per-Ecosystem Grouped Badge Rows (`style=flat-square`)**: Group each distribution ecosystem's **published version**, **download stats**, and **workflow status** side-by-side on its own row:
  1. **Row 1 — Build / Tests / Docs**: GitHub Actions workflow status badges (CI, multi-OS tests, formatters, Sphinx documentation).
  2. **Row 2 — Quality & Security**: Codecov coverage, SonarCloud Quality Gate / Security / Maintainability, and CodeQL status.
  3. **Distribution Rows (one row per active ecosystem)**:
     - **PyPI / TestPyPI**: `|PyPI Version| |PyPI Downloads| |PyPI Distributions| |TestPyPI Version| |TestPyPI Distributions|`
     - **npm**: `|npm Version| |npm Downloads| |npm Distributions|`
     - **NuGet**: `|NuGet Version| |NuGet Downloads| |NuGet Distributions|`
     - **Go / WinGet / Desktop**: `|Go Version|` (`github/go-mod/go-version/...`), `|Go Distributions|`, `|WinGet Distributions|`, `|Desktop Downloads|` (`github/downloads/<owner>/<repo>/total` for repos shipping standalone Desktop installers), `|Desktop Distributions|`
  4. **Meta / License Row**: Python/Node versions and License.
- **Multi-Language Install & Quick-Start Standard**: Repositories publishing 4-language SWIG bindings (`purpleair_api`, `purpleair_data_logger`, `ezsnmp_data_logger`) must include copy-pasteable install commands (`pip`, `npm`, `dotnet add package`, `go get`) and minimal quick-start snippets for all 4 languages in `README.rst`.
- **AI Disclaimer Footer Placement**: Keep any AI-generated disclaimer footer at the very bottom of `README.rst` (never above feature sections such as Matter, Tests, or Documentation).
- **Star History Chart Standard**: Every repository `README.rst` includes a `Star History` section (placed near the bottom, immediately before any `----` AI disclaimer footer) using native reStructuredText `.. image::` syntax (never `.. raw:: html`, which GitHub strips in `.rst` files):
  ```rst
  Star History
  ------------

  .. image:: https://api.star-history.com/chart?repos=carlkidcrypto/<repo>&type=date&legend=bottom-right
     :alt: Star History Chart
     :target: https://www.star-history.com/?repos=carlkidcrypto%2F<repo>&type=date&legend=bottom-right
  ```
- **Never Create `.github/README.md` or `.github/README.rst` (GitHub Precedence Shadowing)**: GitHub renders `.github/README.*` ahead of the repository root `README.rst` / `README.md`, hijacking the repository landing page. Name `.github/` documentation files `.github/AI_TOOLING.md` (or another non-`README` filename) and update links in `HOWTOAI.rst` and `.github/copilot-instructions.md` accordingly.
- **README TLDR vs. Sphinx Documentation Scope**: Keep repository and subdirectory `README.rst` files focused on a concise TLDR and pointers to where readers can find more information. Place detailed CLI flags, environment variables (e.g., `EZSNMP_PERF_REPEATS`), log summarization workflows (`summarize_logs.py`), and CI PR comment reporting details in Sphinx docs (e.g., `sphinx_docs_build/source/development.rst`) rather than bloating `README.rst`.

---

## 2. PR Summary Comment Hygiene

- **Evergreen Headings**: Never embed transient issue or PR ranges (e.g., `(#1578-#1582)`) in permanent PR comment section headings.
- **Consistent Units & Practical Precision**: Use the same unit across all tables in a PR comment (e.g., seconds `(s)` across all integration test tables). Use 6 decimal places (`:.6f`, 1 µs resolution) for sub-second microbenchmarks to match `Avg/Call (s)` — digits beyond 6 decimals are OS/CI scheduling noise. Keep non-duration counts (e.g., varbind counts) out of `(s)` timing tables.
- **No Empty Coverage Columns in Pytest PR Comments**: When using `MishaKav/pytest-coverage-comment` without local coverage data (because Codecov is the source of truth for coverage), rename headings to `Pytest Test Report - ...` and strip the empty `Coverage` column in `clean-report` while preserving the existing invisible HTML marker (`<!-- pytest-coverage-... -->`) so open PR comments update in place without duplicates.
- **Inline `python3 -c "..."` Safety in Workflows**: Never include literal backticks inside double-quoted `python3 -c "..."` bash blocks in GitHub Actions YAML — bash evaluates backticks as command substitution before Python runs.

---

## 3. Public-Repo PII & Personal-Path Hygiene

> [!CAUTION]
> **Never commit personal home directory paths, usernames, or PII into public repositories, skills, memory files, or `shared-workflows`.**

- **Use Generic Placeholders**:
  - Use `<workspace_root>` for the parent GitHub checkout directory.
  - Use `<path/to/home>` or `$HOME` for user home directories.
  - Use `<repo>` for repository names when writing generic examples.
- **Pre-Commit Hygiene Gate**: Before committing changes to `plugins/` or any public repository, verify zero personal home paths exist:
  ```bash
  grep -rnE "(/home/[a-zA-Z0-9._-]+|/U[s]ers/)" plugins/
  ```
  (Must return **0 matches**.)

---

## 4. Copilot / `gh-aw` Quota-Exhaustion Fallback

When GitHub Copilot or `gh-aw` agentic workflows hit monthly quota or rate limits:

1. **Release Notes Backfill (`auto_release_notes`)**:
   - Instead of waiting on `auto_release_notes.md`, audit historical or recent GitHub Releases against the repo's `.github/workflows/auto_release_notes.md` template and backfill non-conforming releases manually using `gh release edit <tag> --notes-file <file>`.
2. **PR Review & Main-Sync (`sync_open_prs_with_main`)**:
   - Perform cross-repo PR status audits, `origin/main` merge-ups in isolated worktrees (`<workspace_root>/wt-<repo>-sync-<pr>`), CI/Codecov checks, and Copilot/reviewer thread replies (`gh api repos/{owner}/{repo}/pulls/{pull_number}/comments -F in_reply_to=...`) directly via local scripts or an agent swarm.
   - Never use `gh pr merge`; leave merging and release publishing to the maintainer (`@carlkidcrypto`).

---

## Issue & PR Screenshot Anonymization Hygiene

- **Redact Before Hosting**: Before attaching user screenshots to public GitHub issues or PRs, redact device serial numbers, home/Wi-Fi names, profile avatars, sensor MAC suffixes, and room names. On Windows 11 when `Pillow` is unavailable in the WSL venv, use built-in PowerShell `System.Drawing` (`FillRectangle` sampled from background/card pixels).
- **Mandatory Visual Verification**: Always inspect every anonymized PNG via `read_file` before pushing — card/row pitch drift can leave partial text visible on lower rows.
- **Orphan Branch Hosting**: Push anonymized screenshots to an orphan `ci-screenshots` branch (decoupled from `main`) and embed them in GitHub issues/PRs via pinned 40-char commit SHA `raw.githubusercontent.com` URLs.
