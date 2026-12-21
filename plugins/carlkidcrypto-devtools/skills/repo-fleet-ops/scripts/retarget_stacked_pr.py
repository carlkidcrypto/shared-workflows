#!/usr/bin/env python3
"""Retarget (stack/unstack) a GitHub pull request onto a new base branch.

Handles GitHub's stacked-PR lock ("Cannot change the base branch because the
pull request is part of a stack") by automatically detecting `.stack.number`
and calling ``POST /repos/{owner}/{repo}/stacks/{stack_number}/unstack`` before
running ``gh pr edit --base <target>``.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from typing import Any

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNSAFE_FLAGS = frozenset(
    {
        "--upload-pack",
        "--receive-pack",
        "--exec",
        "--config",
        "--ext-diff",
        "--hostname",
    }
)


def _validate_cmd_arg(arg: str) -> str:
    """Validate a subprocess argument against control characters and unsafe flags."""
    if not isinstance(arg, str) or _CONTROL_CHARS_RE.search(arg):
        raise ValueError(f"Unsafe subprocess argument: {arg!r}")
    if arg.split("=", 1)[0] in _UNSAFE_FLAGS:
        raise ValueError(f"Disallowed subprocess flag: {arg!r}")
    return arg


def _run_gh(args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    safe_args = [_validate_cmd_arg(arg) for arg in args]
    return subprocess.run(
        ["gh", *safe_args],
        text=True,
        capture_output=True,
        check=check,
        shell=False,
    )


def get_pr_stack_info(repo: str, pr_number: int) -> dict[str, Any]:
    """Return PR metadata including its ``stack`` object (if any)."""
    proc = _run_gh(["api", f"repos/{repo}/pulls/{pr_number}"])
    return json.loads(proc.stdout)


def unstack_pr(repo: str, stack_number: int) -> dict[str, Any]:
    """Unstack a GitHub PR stack via REST API."""
    proc = _run_gh(["api", "-X", "POST", f"repos/{repo}/stacks/{stack_number}/unstack"])
    return json.loads(proc.stdout)


def retarget_pr(
    repo: str,
    pr_number: int,
    new_base: str,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Unstack *pr_number* if needed and retarget its base branch to *new_base*."""
    pr_info = get_pr_stack_info(repo, pr_number)
    current_base = (pr_info.get("base") or {}).get("ref", "")
    stack = pr_info.get("stack")
    stack_number = stack.get("number") if isinstance(stack, dict) else None

    result: dict[str, Any] = {
        "repo": repo,
        "pr_number": pr_number,
        "previous_base": current_base,
        "new_base": new_base,
        "unstacked_stack_number": stack_number,
        "dry_run": dry_run,
    }

    if not dry_run:
        if stack_number is not None:
            unstack_pr(repo, int(stack_number))

        _run_gh(["pr", "edit", str(pr_number), "--repo", repo, "--base", new_base])
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Retarget a GitHub pull request to a new base branch, automatically "
            "unstacking stale GitHub PR stacks when required."
        )
    )
    parser.add_argument("--repo", required=True, help="GitHub repository (owner/repo)")
    parser.add_argument("--pr", required=True, type=int, help="Pull request number")
    parser.add_argument("--base", required=True, help="Target base branch name")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect stack state without modifying the pull request",
    )
    args = parser.parse_args(argv)

    result = retarget_pr(args.repo, args.pr, args.base, dry_run=args.dry_run)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
