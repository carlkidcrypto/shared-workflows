#!/usr/bin/env python3
"""Cascade git merges bottom-up through a GitHub stacked PR chain.

Given a repository and optional `--root-pr`, discovers open PRs stacked on top
of one another (`child.baseRefName == parent.headRefName`), orders them
bottom-up, and in `--apply` mode merges each parent branch into its child
branch inside an isolated sibling worktree (`wt-<repo>-sync-stack`) and pushes.
Dry-run by default; never merges into `main`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path
from typing import Any

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


def find_gh() -> str:
    """Resolve `gh` binary path (prefers ~/.local/bin/gh on WSL2)."""
    local = Path.home() / ".local" / "bin" / "gh"
    resolved = (
        str(local)
        if local.is_file()
        else (shutil.which("gh") or "/opt/homebrew/bin/gh")
    )
    if not Path(resolved).is_file():
        raise FileNotFoundError("GitHub CLI (`gh`) not found")
    return resolved


def _safe_args(args: list[str]) -> list[str]:
    for arg in args:
        if not isinstance(arg, str) or _CONTROL_CHARS_RE.search(arg):
            raise ValueError(f"Unsafe CLI argument: {arg!r}")
    return args


def run_cmd(
    cmd: list[str], cwd: Path | None = None, check: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run a command non-interactively with shell=False."""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    local_bin = str(Path.home() / ".local" / "bin")
    if local_bin not in env.get("PATH", ""):
        env["PATH"] = f"{local_bin}:{env.get('PATH', '')}"
    proc = subprocess.run(
        _safe_args(cmd),
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
        shell=False,
        env=env,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr.strip()}"
        )
    return proc


def build_stack_edges(
    prs: list[dict[str, Any]], root_pr: int | None = None
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Return ordered `(parent_pr, child_pr)` merge edges bottom-up."""
    by_head = {pr["headRefName"]: pr for pr in prs if pr.get("headRefName")}
    children: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for pr in prs:
        base = pr.get("baseRefName", "")
        if base in by_head:
            children[base].append(pr)

    if root_pr is not None:
        roots = [pr for pr in prs if int(pr["number"]) == root_pr]
    else:
        roots = [
            pr
            for pr in prs
            if pr.get("baseRefName") not in by_head
            and children.get(pr.get("headRefName", ""))
        ]

    edges: list[tuple[dict[str, Any], dict[str, Any]]] = []
    visited: set[int] = set()
    queue = list(roots)
    while queue:
        parent = queue.pop(0)
        pnum = int(parent["number"])
        if pnum in visited:
            continue
        visited.add(pnum)
        for child in sorted(
            children.get(parent["headRefName"], []), key=lambda x: int(x["number"])
        ):
            edges.append((parent, child))
            queue.append(child)
    return edges


def list_open_prs(gh_bin: str, full_repo: str) -> list[dict[str, Any]]:
    """Fetch open PRs for *full_repo* via `gh pr list`."""
    if not _REPO_RE.fullmatch(full_repo):
        raise ValueError(f"Invalid repository slug: {full_repo!r}")
    proc = run_cmd(
        [
            gh_bin,
            "pr",
            "list",
            "--repo",
            full_repo,
            "--state",
            "open",
            "--limit",
            "100",
            "--json",
            "number,headRefName,baseRefName,title",
        ],
        check=True,
    )
    return json.loads(proc.stdout or "[]")


def sync_stack(
    full_repo: str,
    root_dir: Path,
    gh_bin: str,
    root_pr: int | None = None,
    apply: bool = False,
) -> list[dict[str, Any]]:
    """Cascade merges along stacked PR edges in an isolated worktree."""
    prs = list_open_prs(gh_bin, full_repo)
    edges = build_stack_edges(prs, root_pr=root_pr)
    repo_name = full_repo.split("/")[-1]
    repo_dir = root_dir / repo_name
    results: list[dict[str, Any]] = []

    if not edges:
        return results

    if not apply:
        for parent, child in edges:
            results.append(
                {
                    "parent_pr": parent["number"],
                    "parent_branch": parent["headRefName"],
                    "child_pr": child["number"],
                    "child_branch": child["headRefName"],
                    "status": "would-merge",
                    "error": "",
                }
            )
        return results

    wt_dir = root_dir / f"wt-{repo_name}-sync-stack"
    try:
        run_cmd(["git", "-C", str(repo_dir), "fetch", "origin"], check=True)
        for parent, child in edges:
            p_branch = parent["headRefName"]
            c_branch = child["headRefName"]
            for b in (p_branch, c_branch):
                if not _BRANCH_RE.fullmatch(b) or ".." in b:
                    raise ValueError(f"Unsafe branch ref: {b!r}")
            entry = {
                "parent_pr": parent["number"],
                "parent_branch": p_branch,
                "child_pr": child["number"],
                "child_branch": c_branch,
                "status": "pending",
                "error": "",
            }
            if wt_dir.exists():
                run_cmd(
                    [
                        "git",
                        "-C",
                        str(repo_dir),
                        "worktree",
                        "remove",
                        "--force",
                        str(wt_dir),
                    ]
                )
            run_cmd(
                [
                    "git",
                    "-C",
                    str(repo_dir),
                    "worktree",
                    "add",
                    "--detach",
                    str(wt_dir),
                    f"origin/{c_branch}",
                ],
                check=True,
            )
            merge_proc = run_cmd(
                ["git", "-C", str(wt_dir), "merge", "--no-edit", f"origin/{p_branch}"]
            )
            if merge_proc.returncode != 0:
                run_cmd(["git", "-C", str(wt_dir), "merge", "--abort"])
                entry["status"] = "conflict"
                entry["error"] = (merge_proc.stderr or merge_proc.stdout).strip()
                results.append(entry)
                break
            push_proc = run_cmd(
                [
                    "git",
                    "-C",
                    str(wt_dir),
                    "-c",
                    f"credential.helper=!{gh_bin} auth git-credential",
                    "push",
                    "origin",
                    f"HEAD:refs/heads/{c_branch}",
                ]
            )
            if push_proc.returncode != 0:
                entry["status"] = "push-failed"
                entry["error"] = (push_proc.stderr or push_proc.stdout).strip()
                results.append(entry)
                break
            run_cmd(["git", "-C", str(repo_dir), "fetch", "origin", c_branch])
            entry["status"] = "merged-and-pushed"
            results.append(entry)
    finally:
        if wt_dir.exists():
            run_cmd(
                [
                    "git",
                    "-C",
                    str(repo_dir),
                    "worktree",
                    "remove",
                    "--force",
                    str(wt_dir),
                ]
            )
            run_cmd(["git", "-C", str(repo_dir), "worktree", "prune"])

    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Cascade merges bottom-up through a stacked PR chain (dry-run by default)."
    )
    parser.add_argument(
        "--repo", required=True, help="Target repository (`owner/repo`)."
    )
    parser.add_argument(
        "--root-pr",
        type=int,
        default=None,
        help="Optional root PR number to start cascading from (default: all stacks).",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("WORKSPACE_ROOT", str(Path.home() / "Github"))),
        help="Workspace directory containing repository clones.",
    )
    parser.add_argument("--apply", action="store_true", help="Actually merge and push.")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    gh_bin = find_gh()
    results = sync_stack(
        full_repo=args.repo,
        root_dir=args.root.expanduser().resolve(),
        gh_bin=gh_bin,
        root_pr=args.root_pr,
        apply=args.apply,
    )
    if args.json_output:
        print(json.dumps(results, indent=2))
    elif not results:
        print(f"No stacked PR edges found in {args.repo}.")
    else:
        for r in results:
            err = f" ({r['error']})" if r["error"] else ""
            print(
                f"  #{r['parent_pr']} ({r['parent_branch']}) -> "
                f"#{r['child_pr']} ({r['child_branch']}): {r['status']}{err}"
            )
    return 1 if any(r["status"] in ("conflict", "push-failed") for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
