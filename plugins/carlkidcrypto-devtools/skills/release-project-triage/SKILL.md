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

## 1. Prerequisites (`gh` Project Scope)

GitHub Projects V2 commands require the `project` token scope. If `gh project`
reports missing scopes, run:

```bash
gh auth refresh -s project
```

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
- `--include-open`: Also include currently open PRs and issues.
- `--project <number>`: Explicit GitHub Project V2 number (auto-detects the open
  project matching the repository name when omitted).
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
