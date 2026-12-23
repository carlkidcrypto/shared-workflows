#!/usr/bin/env python3
"""Audit open pull requests, CI checks, Codecov status, and unanswered review mail.

Queries GitHub via `gh` across carlkidcrypto repositories and prints a summary
table of PR mergeability, behind-base counts, stacked PR chains, CI pass/fail/
pending counts, Codecov check/comment presence, unanswered pull request review
comment threads (`in_reply_to`), and optional local git worktree collision checks.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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


def find_gh() -> str:
    """Locate the GitHub CLI executable even when Homebrew/local bins are not in PATH."""
    for candidate in (
        os.environ.get("GH_BIN"),
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
        "/usr/bin/gh",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise FileNotFoundError("GitHub CLI (`gh`) not found in PATH or standard locations")


_SAFE_ARG_RE = re.compile(r"^[\x20-\x7e\t\n\r]*$")
_ALLOWED_FLAGS = frozenset(
    {
        "-R",
        "--json",
        "--limit",
        "--paginate",
        "--repo",
        "--state",
    }
)


def _validate_cmd_arg(arg: str) -> str:
    """Validate a subprocess argument against a positive character and flag allowlist."""
    if not isinstance(arg, str) or not _SAFE_ARG_RE.fullmatch(arg):
        raise ValueError(f"Unsafe subprocess argument: {arg!r}")
    if arg.startswith("-") and arg != "--":
        if arg.split("=", 1)[0] not in _ALLOWED_FLAGS:
            raise ValueError(f"Disallowed subprocess flag: {arg!r}")
    return arg


def run_gh(gh_bin: str, args: List[str]) -> subprocess.CompletedProcess[str]:
    """Run a `gh` subcommand and return the completed process."""
    if not isinstance(gh_bin, str) or not gh_bin or not _SAFE_ARG_RE.fullmatch(gh_bin):
        raise ValueError(f"Invalid gh executable path: {gh_bin!r}")
    safe_args = [_validate_cmd_arg(arg) for arg in args]
    return subprocess.run(
        [gh_bin, *safe_args], text=True, capture_output=True, shell=False
    )


def list_all_non_archived_repos(gh_bin: str, owner: str) -> List[str]:
    """Discover all non-archived repositories owned by `owner` via `gh repo list`."""
    res = run_gh(
        gh_bin,
        [
            "repo",
            "list",
            owner,
            "--limit",
            "200",
            "--json",
            "name,isArchived",
        ],
    )
    if res.returncode != 0:
        print(
            f"Warning: failed to list repos for {owner}: {res.stderr.strip()}",
            file=sys.stderr,
        )
        return list(DEFAULT_REPOS)
    repos = json.loads(res.stdout or "[]")
    return sorted(r["name"] for r in repos if not r.get("isArchived") and r.get("name"))


def get_behind_by(
    gh_bin: str, owner: str, repo: str, base_ref: str, head_ref: str
) -> Optional[int]:
    """Return how many commits `head_ref` is behind `base_ref`, or None on error."""
    res = run_gh(
        gh_bin,
        [
            "api",
            f"repos/{owner}/{repo}/compare/{base_ref}...{head_ref}",
            "-q",
            ".behind_by",
        ],
    )
    if res.returncode != 0:
        return None
    val = res.stdout.strip()
    return int(val) if val.isdigit() else None


def get_unanswered_review_comments(
    gh_bin: str, owner: str, repo: str, pr_number: int
) -> List[Dict[str, Any]]:
    """Return root pull request review comments that have no `in_reply_to_id` reply."""
    res = run_gh(
        gh_bin,
        [
            "api",
            "--paginate",
            "--slurp",
            f"repos/{owner}/{repo}/pulls/{pr_number}/comments?per_page=100",
        ],
    )
    if res.returncode != 0:
        return []
    pages = json.loads(res.stdout or "[]")
    comments: List[Dict[str, Any]] = []
    if isinstance(pages, list):
        for page in pages:
            if isinstance(page, list):
                comments.extend(page)
            elif isinstance(page, dict):
                comments.append(page)

    replied_ids = {
        c["in_reply_to_id"] for c in comments if c.get("in_reply_to_id") is not None
    }
    unanswered: List[Dict[str, Any]] = []
    for comment in comments:
        if (
            comment.get("in_reply_to_id") is None
            and comment.get("id") not in replied_ids
        ):
            body_one_line = " ".join((comment.get("body") or "").split())
            unanswered.append(
                {
                    "id": comment.get("id"),
                    "user": (comment.get("user") or {}).get("login", "unknown"),
                    "path": comment.get("path", ""),
                    "line": comment.get("line") or comment.get("original_line"),
                    "preview": body_one_line[:140],
                }
            )
    return unanswered


def get_codecov_comment_status(comments: List[Dict[str, Any]]) -> str:
    """Summarize Codecov PR comment presence from issue comments."""
    for comment in comments:
        author = (comment.get("author") or {}).get("login", "").lower()
        body = (comment.get("body") or "").lower()
        if "codecov" in author or "codecov" in body:
            return "comment"
    return "none"


def resolve_workspace_root(explicit_root: Optional[str]) -> Path:
    """Resolve local workspace root for worktree collision checks."""
    if explicit_root:
        return Path(explicit_root).expanduser()
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root:
        return Path(env_root).expanduser()
    for candidate in (Path.home() / "Documents" / "GitHub", Path.home() / "Github"):
        if candidate.is_dir():
            return candidate
    return Path.home() / "Documents" / "GitHub"


def get_active_worktree_branches(
    workspace_root: Path, repo: str
) -> Dict[str, List[str]]:
    """Map checked-out branch names to active worktree paths for a local clone."""
    repo_dir = workspace_root / repo
    if not (repo_dir / ".git").exists():
        return {}
    res = subprocess.run(
        ["git", "-C", str(repo_dir), "worktree", "list", "--porcelain"],
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        return {}
    branch_map: Dict[str, List[str]] = {}
    current_path: Optional[str] = None
    for line in res.stdout.splitlines():
        if line.startswith("worktree "):
            current_path = line[len("worktree ") :].strip()
        elif line.startswith("branch refs/heads/") and current_path:
            branch = line[len("branch refs/heads/") :].strip()
            branch_map.setdefault(branch, []).append(current_path)
    return branch_map


def annotate_stacks(rows: List[Dict[str, Any]]) -> None:
    """Annotate PRs whose baseRefName matches another open PR's headRefName."""
    head_to_pr: Dict[Tuple[str, str], int] = {
        (r["repo"], r["headRefName"]): r["number"] for r in rows
    }
    for row in rows:
        parent_pr = head_to_pr.get((row["repo"], row["baseRefName"]))
        row["stacked_on_pr"] = parent_pr


def inspect_repo(
    gh_bin: str,
    owner: str,
    repo: str,
    limit: int,
    max_sample_fails: int,
    worktree_branches: Optional[Dict[str, List[str]]] = None,
) -> List[Dict[str, Any]]:
    """Return open PR audit records for a single repository."""
    full_repo = f"{owner}/{repo}"
    res = run_gh(
        gh_bin,
        [
            "pr",
            "list",
            "--repo",
            full_repo,
            "--state",
            "open",
            "--limit",
            str(limit),
            "--json",
            "number,headRefName,baseRefName,mergeable,title,url,comments",
        ],
    )
    if res.returncode != 0:
        print(
            f"Warning: failed to list PRs for {full_repo}: {res.stderr.strip()}",
            file=sys.stderr,
        )
        return []

    prs = json.loads(res.stdout or "[]")
    results: List[Dict[str, Any]] = []
    for pr in prs:
        num = pr["number"]
        head_ref = pr["headRefName"]
        base_ref = pr["baseRefName"]
        chk = run_gh(gh_bin, ["pr", "checks", str(num), "--repo", full_repo])
        lines = chk.stdout.splitlines()
        fails = [line.split("\t")[0].strip() for line in lines if "\tfail\t" in line]
        pend = sum(1 for line in lines if "\tpending\t" in line)
        ok = sum(1 for line in lines if "\tpass\t" in line)

        codecov_checks = [
            line.split("\t")[1].strip()
            for line in lines
            if "codecov" in line.lower() and "\t" in line
        ]
        codecov_comment = get_codecov_comment_status(pr.get("comments") or [])
        if codecov_checks:
            codecov_status = f"chk:{codecov_checks[0]}"
            if codecov_comment == "comment":
                codecov_status += "+cmt"
        else:
            codecov_status = codecov_comment

        unanswered = get_unanswered_review_comments(gh_bin, owner, repo, num)
        behind_by = get_behind_by(gh_bin, owner, repo, base_ref, head_ref)
        wt_collisions = (
            worktree_branches.get(head_ref, []) if worktree_branches is not None else []
        )
        results.append(
            {
                "repo": repo,
                "number": num,
                "mergeable": pr.get("mergeable", "UNKNOWN"),
                "behind_by": behind_by,
                "headRefName": head_ref,
                "baseRefName": base_ref,
                "stacked_on_pr": None,
                "title": pr.get("title", ""),
                "url": pr.get("url", ""),
                "pass": ok,
                "fail": len(fails),
                "pending": pend,
                "sample_fails": fails[:max_sample_fails],
                "codecov": codecov_status,
                "unanswered_count": len(unanswered),
                "unanswered_comments": unanswered,
                "worktree_collisions": wt_collisions,
            }
        )
    annotate_stacks(results)
    return results


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Audit open PRs, behind-base counts, stacked PRs, CI checks, Codecov status, unanswered review mail, and worktree collisions."
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help=f"GitHub owner/org (default: {DEFAULT_OWNER})",
    )
    parser.add_argument(
        "--repo",
        "-r",
        action="append",
        dest="repos",
        help="Repository name to scan (repeatable; defaults to ecosystem repos).",
    )
    parser.add_argument(
        "--all-repos",
        action="store_true",
        help="Dynamically scan all non-archived repositories under --owner via `gh repo list`.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=30,
        help="Maximum open PRs to fetch per repository (default: 30).",
    )
    parser.add_argument(
        "--max-sample-fails",
        type=int,
        default=4,
        help="Maximum failing check names to display per PR (default: 4).",
    )
    parser.add_argument(
        "--failing-only",
        action="store_true",
        help="Only show PRs with failing checks or unanswered review comments.",
    )
    parser.add_argument(
        "--unanswered-only",
        action="store_true",
        help="Only show PRs with unanswered review comments.",
    )
    parser.add_argument(
        "--show-threads",
        action="store_true",
        help="Print every unanswered review comment ID, path:line, author, and body preview.",
    )
    parser.add_argument(
        "--check-worktrees",
        action="store_true",
        help="Check local `git worktree list` for active branch collisions against open PR heads.",
    )
    parser.add_argument(
        "--workspace-root",
        default=None,
        help="Local workspace root for --check-worktrees (defaults to $WORKSPACE_ROOT or ~/Documents/GitHub).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON instead of a formatted table.",
    )
    return parser.parse_args(argv)


def format_table(rows: List[Dict[str, Any]], show_threads: bool = False) -> str:
    """Format PR audit records as an aligned text table."""
    if not rows:
        return "No matching open PRs found."
    header = (
        f"{'REPO':<23} {'PR':<6} {'MERGEABLE':<11} {'BEHIND':<7} "
        f"{'CI(P/F/W)':<11} {'CODECOV':<13} {'MAIL':<5} {'BRANCHES'}"
    )
    lines = [header, "-" * len(header)]
    for row in rows:
        ci = f"{row['pass']}/{row['fail']}/{row['pending']}"
        behind = (
            f"-{row['behind_by']}" if isinstance(row.get("behind_by"), int) else "?"
        )
        stack_tag = (
            f" [stacked on #{row['stacked_on_pr']}]" if row.get("stacked_on_pr") else ""
        )
        branches = f"{row['baseRefName']} <- {row['headRefName']}{stack_tag}"
        lines.append(
            f"{row['repo']:<23} #{row['number']:<5} {row['mergeable']:<11} {behind:<7} "
            f"{ci:<11} {row['codecov']:<13} {row['unanswered_count']:<5} {branches}"
        )
        if row["sample_fails"]:
            lines.append(f"  fails: {', '.join(row['sample_fails'])}")
        if row.get("worktree_collisions"):
            lines.append(
                f"  [WORKTREE COLLISION]: {', '.join(row['worktree_collisions'])} "
                "(use `git worktree add --detach` + `git push origin HEAD:refs/heads/<branch>`)"
            )
        if row["unanswered_comments"]:
            if show_threads:
                for c in row["unanswered_comments"]:
                    loc = f"{c['path']}:{c['line']}" if c.get("line") else c["path"]
                    lines.append(
                        f"  thread id={c['id']} ({c['user']}) @ {loc}: {c['preview']}"
                    )
            else:
                ids = ", ".join(
                    f"{c['id']}({c['user']})" for c in row["unanswered_comments"][:5]
                )
                lines.append(f"  unanswered: {ids}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    gh_bin = find_gh()
    if args.repos:
        repos = args.repos
    elif args.all_repos:
        repos = list_all_non_archived_repos(gh_bin, args.owner)
    else:
        repos = DEFAULT_REPOS

    workspace_root = (
        resolve_workspace_root(args.workspace_root) if args.check_worktrees else None
    )

    all_rows: List[Dict[str, Any]] = []
    for repo in repos:
        wt_branches = (
            get_active_worktree_branches(workspace_root, repo)
            if workspace_root is not None
            else None
        )
        all_rows.extend(
            inspect_repo(
                gh_bin,
                args.owner,
                repo,
                args.limit,
                args.max_sample_fails,
                worktree_branches=wt_branches,
            )
        )

    if args.unanswered_only:
        all_rows = [r for r in all_rows if r["unanswered_count"] > 0]
    elif args.failing_only:
        all_rows = [r for r in all_rows if r["fail"] > 0 or r["unanswered_count"] > 0]

    if args.json_output:
        print(json.dumps(all_rows, indent=2))
    else:
        print(format_table(all_rows, show_threads=args.show_threads))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
