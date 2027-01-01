---
# Shared import: core configuration and prompt instructions for docs_continuous_improvement.md workflows.
# Note: Sets tools.github: false (creates fresh draft PRs via safe-outputs); do not import shared/pr-preflight-checklist.md alongside this fragment.
permissions:
  copilot-requests: write
  actions: read
  contents: read
safe-outputs:
  noop:
    report-as-issue: true
  create-pull-request:
    title-prefix: "[docs-improvement] "
    labels: [documentation, automated-pr]
    draft: true
    preserve-branch-name: true
    if-no-changes: "ignore"
engine:
  id: copilot
tools:
  github: false
  edit:
  bash: true
steps:
  - name: Pre-fetch and run docs audit
    run: |
      mkdir -p /tmp/gh-aw/agent
      if ! curl -fsSL --connect-timeout 10 --max-time 30 --retry 3 --retry-delay 2 --retry-max-time 90 --retry-all-errors \
        "https://raw.githubusercontent.com/carlkidcrypto/shared-workflows/75599aad2a535029909b7e47909b9a53e7e028c3/scripts/audit_docs.py" \
        -o /tmp/gh-aw/agent/audit_docs.py; then
        rm -f /tmp/gh-aw/agent/audit_docs.py
        echo "Audit unavailable: failed to fetch audit_docs.py" > /tmp/gh-aw/agent/docs_audit.txt
      fi
      if [ -f /tmp/gh-aw/agent/audit_docs.py ]; then
        python3 /tmp/gh-aw/agent/audit_docs.py > /tmp/gh-aw/agent/docs_audit.txt 2>&1 || true
        if [ -d "sphinx_docs_build/source" ]; then
          python3 -c "import importlib.util, pathlib; spec=importlib.util.spec_from_file_location('audit_docs','/tmp/gh-aw/agent/audit_docs.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); root=pathlib.Path('sphinx_docs_build/source'); [print(f'{f}:{ln}: {desc}') for f in sorted(root.rglob('*.rst')) if f.is_file() for ln,_,desc,_ in m.audit_file(f)]" >> /tmp/gh-aw/agent/docs_audit.txt 2>&1 || true
        fi
      fi
---

## Documentation Continuous Improvement Core Rules

- **Pre-Computed Audit First**: Read `/tmp/gh-aw/agent/docs_audit.txt` first (already generated before the agent started) instead of downloading scripts or running repo-wide scans. Never curl external URLs for `audit_docs.py`.
- **Single-Target Scope**: Limit each run to at most 1–2 documentation files or 1 module's docstrings (1–3 focused improvements maximum). Never attempt a repository-wide rewrite in a single run.
- **Objective Stopping Rubric (`P0`/`P1` Only)**: Only open a PR for objective defects (`P0`: broken links/commands, factual contradictions, RST/Sphinx `-W`/`audit_docs.py` errors, SRS lines `> 80` chars) or concrete coverage/drift gaps (`P1`: stale versions/flags vs. manifests, undocumented public APIs/CLI options/env vars). Do **not** open PRs solely for subjective prose rewording or cosmetic tweaks (`P2`/`P3`); if no `P0`/`P1` items exist, emit `noop`.
- **Bounded File Reads**: Files larger than 20 KB must **not** be read in full; use targeted `grep`, `head`, `tail`, or line-range reads.
- **Turn Budget**: Pick your first objective `P0`/`P1` target within 3–4 turns and complete edits, validation, and PR submission within 8–10 turns. If no clear improvements are found, emit `noop` without modifying files.
- **Constraints**:
  - Do not change runtime logic or public API signatures; documentation and docstring edits only.
  - Do not modify generated build artifacts.
  - If `/tmp/gh-aw/agent/audit_docs.py` is present, re-run it locally after edits to verify zero regressions; if the audit helper was unavailable, run targeted local validation on the modified files (e.g., RST/Sphinx syntax check, linter/formatter, or link/line-length check) before creating the PR.
