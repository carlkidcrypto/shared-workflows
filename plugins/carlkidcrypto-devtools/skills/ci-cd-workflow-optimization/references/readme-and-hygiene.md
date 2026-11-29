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

---

## 2. Public-Repo PII & Personal-Path Hygiene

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

## 3. Copilot / `gh-aw` Quota-Exhaustion Fallback

When GitHub Copilot or `gh-aw` agentic workflows hit monthly quota or rate limits:

1. **Release Notes Backfill (`auto_release_notes`)**:
   - Instead of waiting on `auto_release_notes.md`, audit historical or recent GitHub Releases against the repo's `.github/workflows/auto_release_notes.md` template and backfill non-conforming releases manually using `gh release edit <tag> --notes-file <file>`.
2. **PR Review & Main-Sync (`sync_open_prs_with_main`)**:
   - Perform cross-repo PR status audits, `origin/main` merge-ups in isolated worktrees (`<workspace_root>/wt-<repo>-sync-<pr>`), CI/Codecov checks, and Copilot/reviewer thread replies (`gh api repos/{owner}/{repo}/pulls/{pull_number}/comments -F in_reply_to=...`) directly via local scripts or an agent swarm.
   - Never use `gh pr merge`; leave merging and release publishing to the maintainer (`@carlkidcrypto`).
