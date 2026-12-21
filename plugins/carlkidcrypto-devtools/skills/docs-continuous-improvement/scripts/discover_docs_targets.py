#!/usr/bin/env python3
"""Discover repositories eligible for local Docs Continuous Improvement runs.

Scans carlkidcrypto repositories for `.github/workflows/docs_continuous_improvement.md`,
lists existing open docs PRs and their touched files (to avoid collisions), and
reports active worktrees.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

DEFAULT_OWNER = "carlkidcrypto"
DEFAULT_REPOS = [
    "shared-workflows",
    "ezsnmp",
    "ezsnmp_data_logger",
    "purpleair_api",
    "purpleair_data_logger",
    "purpleair-matterbridge",
    "carlkidcrypto.github.io",
    "os-specific-runner",
]
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def find_gh() -> str:
    """Locate the GitHub CLI executable, preferring ~/.local/bin/gh on WSL2."""
    home_gh = Path.home() / ".local" / "bin" / "gh"
    for candidate in (
        str(home_gh) if home_gh.is_file() else None,
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
    ):
        if candidate:
            return candidate
    raise FileNotFoundError("GitHub CLI (`gh`) not found in PATH or standard locations")


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    for arg in cmd:
        if not isinstance(arg, str) or _CONTROL_CHARS_RE.search(arg):
            raise ValueError(f"Unsafe CLI argument: {arg!r}")
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    return subprocess.run(cmd, text=True, capture_output=True, shell=False, env=env)


def has_docs_workflow(repo_dir: Path, ref: str = "origin/main") -> bool:
    """Return True if `.github/workflows/docs_continuous_improvement.md` exists on *ref*."""
    proc = _run(
        [
            "git",
            "-C",
            str(repo_dir),
            "ls-tree",
            "--name-only",
            f"{ref}:.github/workflows",
        ]
    )
    if proc.returncode != 0:
        return False
    return "docs_continuous_improvement.md" in {
        line.strip() for line in proc.stdout.splitlines()
    }


def list_open_docs_prs(gh_bin: str, full_repo: str) -> list[dict[str, Any]]:
    """Return open PRs related to documentation (by title, branch, or label)."""
    proc = _run(
        [
            gh_bin,
            "pr",
            "list",
            "--repo",
            full_repo,
            "--state",
            "open",
            "--limit",
            "50",
            "--json",
            "number,title,headRefName,baseRefName,labels",
        ]
    )
    if proc.returncode != 0:
        return []
    prs = json.loads(proc.stdout or "[]")
    matched: list[dict[str, Any]] = []
    for pr in prs:
        title = (pr.get("title") or "").lower()
        head = (pr.get("headRefName") or "").lower()
        labels = {(lbl.get("name") or "").lower() for lbl in (pr.get("labels") or [])}
        if "docs" in title or "docs" in head or "documentation" in labels:
            matched.append(
                {
                    "number": pr["number"],
                    "title": pr["title"],
                    "headRefName": pr["headRefName"],
                    "baseRefName": pr["baseRefName"],
                }
            )
    return matched


def discover_targets(
    repos: list[str],
    owner: str,
    root: Path,
    gh_bin: str,
    fetch: bool = True,
) -> list[dict[str, Any]]:
    """Discover docs_continuous_improvement.md targets and open docs PRs."""
    rows: list[dict[str, Any]] = []
    for raw in repos:
        repo_owner, repo_name = raw.split("/", 1) if "/" in raw else (owner, raw)
        full_repo = f"{repo_owner}/{repo_name}"
        repo_dir = root / repo_name
        exists = repo_dir.is_dir()
        if exists and fetch:
            _run(["git", "-C", str(repo_dir), "fetch", "origin", "main"])
        has_wf = has_docs_workflow(repo_dir) if exists else False
        open_docs = list_open_docs_prs(gh_bin, full_repo) if has_wf else []
        rows.append(
            {
                "repo": full_repo,
                "local_clone": exists,
                "has_docs_workflow": has_wf,
                "open_docs_prs": open_docs,
            }
        )
    return rows


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Discover repos with docs_continuous_improvement.md and open docs PRs."
    )
    parser.add_argument("--owner", default=DEFAULT_OWNER)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("WORKSPACE_ROOT", str(Path.home() / "Github"))),
    )
    parser.add_argument("--repo", "-r", action="append", dest="repos")
    parser.add_argument(
        "--no-fetch", action="store_true", help="Skip `git fetch origin main`."
    )
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    gh_bin = find_gh()
    rows = discover_targets(
        repos=args.repos if args.repos else DEFAULT_REPOS,
        owner=args.owner,
        root=args.root.expanduser().resolve(),
        gh_bin=gh_bin,
        fetch=not args.no_fetch,
    )
    if args.json_output:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            prs = ", ".join(f"#{p['number']}" for p in row["open_docs_prs"]) or "none"
            print(
                f"{row['repo']:<36} docs_wf={str(row['has_docs_workflow']):<5} "
                f"open_docs_prs={prs}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
