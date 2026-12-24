---
name: release-project-triage
description: >-
  Discover all issues and pull requests between two release tags (or from the
  latest release to HEAD), apply standardized searchable type/area labels, and
  sync them into an open GitHub Project V2 across carlkidcrypto repositories.
---

# Release Project Triage & Searchable Labeling

Use this skill when gathering all issues and PRs between releases, categorizing
them with consistent searchable labels, and adding them to an open GitHub
Project V2 board.

---

## 1. Prerequisites (`gh` Project Scope & WSL2 Login Shell)

GitHub Projects V2 commands require the `project` token scope. If `gh project`
reports missing scopes, run:

```bash
gh auth refresh -s project
```

> [!TIP]
> **Windows 11 + WSL2 (`Ubuntu-24.04`) Expiring Token Note**: When switching
> from a non-expiring `gh` token to an expiring token with `project` scope,
> log out first so `gh` does not leave a stale default keyring entry:
> ```bash
> gh auth logout -h github.com -u <user>
> gh auth login -h github.com -s project
> ```
> When invoking `gh` or `sync_release_project.py` from PowerShell via
> `wsl -d Ubuntu-24.04`, always use a **login shell** (`bash -l` / `bash -lc`)
> so `gh` loads `~/.config/gh/hosts.yml` cleanly.
>
> - **Inspecting Personal Projects V2**: If `gh project view <N> --owner <user>` fails with `unknown owner type`, query GraphQL directly:
>   `gh api graphql -f query='query { user(login: "<user>") { projectV2(number: <N>) { id title closed url items(first: 1) { totalCount } } } }'`
> - **WSL2 `GH_BIN` Export**: Invoke `sync_release_project.py` from a scratch `.sh` script via `wsl -d Ubuntu-24.04 -- bash -l <script>` with `export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin"` and `export GH_BIN="$HOME/.local/bin/gh"` so PowerShell quoting never falls back to stale `/usr/bin/gh` (HTTP 401).

*(Labeling still works without `project` scope when `--label-only` is passed.)*

---

## 2. Automated Discovery, Labeling & Project Sync

Run [sync_release_project.py](scripts/sync_release_project.py) (dry-run by
default; pass `--apply` to mutate labels and project items):

```bash
# Preview all PRs/issues since the latest release tag -> HEAD (dry-run):
python3 plugins/carlkidcrypto-devtools/skills/release-project-triage/scripts/sync_release_project.py \
  --repo ezsnmp

# Preview between two specific release tags and include open PRs/issues:
python3 plugins/carlkidcrypto-devtools/skills/release-project-triage/scripts/sync_release_project.py \
  --repo ezsnmp --from-tag v2026.11.28 --to-tag v2026.12.2a0 --include-open

# Apply labels and add discovered items to an open GitHub Project V2:
python3 plugins/carlkidcrypto-devtools/skills/release-project-triage/scripts/sync_release_project.py \
  --repo ezsnmp --project 19 --include-open --apply

# Label-only pass (no project scope required):
python3 plugins/carlkidcrypto-devtools/skills/release-project-triage/scripts/sync_release_project.py \
  --repo ezsnmp --label-only --apply
```

### Key Flags
- `--repo <repo|owner/repo>`: Target repository.
- `--from-tag <tag>`: Start tag (defaults to latest published GitHub Release).
- `--to-tag <tag|ref>`: End tag or ref (defaults to `HEAD`).
- `--stable-only`: Skip prereleases when auto-resolving `--from-tag` (e.g. compare `v2026.11.28..v2026.12.19` instead of `v2026.12.16b0..v2026.12.19`).
- `--include-open`: Also include currently open PRs and issues.
- `--project <number>`: Explicit GitHub Project V2 number (auto-detects the open
  project matching the repository name when omitted; falls back to GraphQL
  `viewer.projectsV2` if `gh project list` returns `unknown owner type`).
- `--allow-closed`: Allow backfilling historical releases into a closed GitHub Project V2.
- `--label-only` / `--project-only`: Run only one stage.
- `--apply`: Apply labels (creating missing standard labels automatically) and
  add missing items to the target project idempotently.
- `--json`: Emit structured JSON for downstream automation.

---

## 3. Standardized Searchable Label Taxonomy

`sync_release_project.py` classifies items deterministically from Conventional
Commit prefixes, title keywords, and PR changed file paths:

| Category | Labels | Typical Signals |
| :--- | :--- | :--- |
| **Type** | `enhancement`, `bug`, `performance`, `documentation`, `tests`, `ci`, `dependencies`, `automated-pr` | `feat:`, `fix:`, `perf:`, `docs:`, `test:`, `ci:`, `dependabot`, `[aw]` |
| **Area** | `area:cpp`, `area:python`, `area:swig`, `area:integration`, `area:packaging` | `*.cpp`/`*.h`, `*.py`, `*.i`, `integration_tests/`, `setup.cfg`/`Formula/`/`docker/` |

### Searching Later on GitHub
Once labeled, filter issues/PRs quickly using combinations such as:
- `label:performance label:area:swig`
- `label:tests label:area:integration`
- `label:bug label:area:cpp`
