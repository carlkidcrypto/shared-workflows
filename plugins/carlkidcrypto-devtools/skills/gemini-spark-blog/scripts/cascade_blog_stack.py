#!/usr/bin/env python3
"""Cascade origin/main merge-ups through a stacked blog PR chain.

Discovers the open stacked PR chain in ``carlkidcrypto/carlkidcrypto.github.io``
(``main`` <- root PR <- child PR <- ...), merges ``origin/main`` into the root
PR inside a disposable detached sibling worktree, auto-resolves deterministic
``source/blog/index.rst`` and ``source/blog/category-*.rst`` squash-merge
conflicts, cascades ``git merge --no-edit`` bottom-up through every child PR,
validates with ``audit_blog_posts.py`` and ``sphinx-build -W``, and prunes the
temporary worktree.

Runs in ``--dry-run`` mode by default; pass ``--apply`` to execute merges and
push updated branches.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

DEFAULT_REPO = "carlkidcrypto/carlkidcrypto.github.io"
DEFAULT_BASE = "main"

_CONFLICT_BLOCK_RE = re.compile(
    r"<<<<<<< HEAD\n(.*?)\n=======\n>>>>>>> origin/main\n",
    re.DOTALL,
)
_CONFLICT_MARKER_RE = re.compile(r"^(<<<<<<< |=======$|>>>>>>> )", re.MULTILINE)
_AUTO_RESOLVABLE_RE = re.compile(r"^source/blog/(index|category-[a-z0-9-]+)\.rst$")


@dataclass(frozen=True)
class PullRequestNode:
    number: int
    head_ref: str
    base_ref: str
    mergeable: str
    title: str
    url: str


def find_gh() -> str:
    """Locate ``gh`` preferring ``$HOME/.local/bin/gh`` on Linux/WSL2."""
    home_gh = str(Path.home() / ".local" / "bin" / "gh")
    for candidate in (
        os.environ.get("GH_BIN"),
        home_gh,
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
        "/usr/bin/gh",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise FileNotFoundError("GitHub CLI (`gh`) not found in PATH or standard locations")


def _run(
    cmd: Sequence[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    merged_env["GIT_TERMINAL_PROMPT"] = "0"
    if env:
        merged_env.update(env)
    return subprocess.run(
        list(cmd),
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
        check=check,
        env=merged_env,
    )


def fetch_open_prs(gh_bin: str, repo: str) -> list[PullRequestNode]:
    """Return all open PRs for *repo*."""
    res = _run(
        [
            gh_bin,
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "open",
            "--limit",
            "100",
            "--json",
            "number,headRefName,baseRefName,mergeable,title,url",
        ]
    )
    raw: list[dict[str, Any]] = json.loads(res.stdout or "[]")
    return [
        PullRequestNode(
            number=int(item["number"]),
            head_ref=str(item["headRefName"]),
            base_ref=str(item["baseRefName"]),
            mergeable=str(item.get("mergeable") or "UNKNOWN"),
            title=str(item.get("title") or ""),
            url=str(item.get("url") or ""),
        )
        for item in raw
    ]


def build_stack_chain(
    prs: Sequence[PullRequestNode],
    *,
    base_branch: str = DEFAULT_BASE,
    root_pr: int | None = None,
    branch_prefix: str = "feature/blog-",
) -> list[PullRequestNode]:
    """Order the stacked PR chain bottom-up starting at *base_branch*.

    When *root_pr* is omitted, selects the lowest-numbered PR targeting
    *base_branch* whose ``head_ref`` starts with *branch_prefix*.
    """
    by_base: dict[str, list[PullRequestNode]] = {}
    for pr in prs:
        by_base.setdefault(pr.base_ref, []).append(pr)
    for children in by_base.values():
        children.sort(key=lambda item: item.number)

    if root_pr is not None:
        matches = [pr for pr in prs if pr.number == root_pr]
        if not matches:
            raise ValueError(f"Root PR #{root_pr} not found among open PRs")
        root = matches[0]
    else:
        candidates = [
            pr
            for pr in by_base.get(base_branch, [])
            if pr.head_ref.startswith(branch_prefix)
        ]
        if not candidates:
            return []
        root = candidates[0]

    chain: list[PullRequestNode] = [root]
    visited = {root.head_ref}
    current = root
    while True:
        children = [
            child
            for child in by_base.get(current.head_ref, [])
            if child.head_ref not in visited
        ]
        if not children:
            break
        if len(children) > 1:
            nums = ", ".join(f"#{c.number}" for c in children)
            raise ValueError(
                f"Branching stack detected on {current.head_ref}: multiple children ({nums})"
            )
        nxt = children[0]
        chain.append(nxt)
        visited.add(nxt.head_ref)
        current = nxt

    return chain


def is_auto_resolvable_rst(rel_path: str) -> bool:
    """Return True if *rel_path* is a blog index or category hub RST file."""
    return bool(_AUTO_RESOLVABLE_RE.match(rel_path.replace("\\", "/")))


def resolve_squash_merge_rst_conflict(content: str) -> str:
    """Resolve deterministic ``HEAD``-above-``origin/main`` RST conflict blocks.

    Raises ``ValueError`` if any non-standard conflict block or leftover
    conflict marker remains.
    """
    resolved = _CONFLICT_BLOCK_RE.sub(r"\1\n", content)
    if resolved == content:
        raise ValueError("No standard HEAD-over-origin/main conflict block found")
    if _CONFLICT_MARKER_RE.search(resolved):
        raise ValueError("Unresolved conflict markers remain after auto-resolution")
    return resolved


def _git_push(worktree: Path, gh_bin: str, head_ref: str) -> None:
    _run(
        [
            "git",
            "-c",
            f"credential.helper=!{gh_bin} auth git-credential",
            "push",
            "origin",
            f"HEAD:refs/heads/{head_ref}",
        ],
        cwd=worktree,
    )


def _merge_and_resolve(worktree: Path, target_ref: str) -> list[str]:
    """Merge *target_ref* into HEAD; auto-resolve known blog RST conflicts."""
    res = _run(["git", "merge", "--no-edit", target_ref], cwd=worktree, check=False)
    if res.returncode == 0:
        return []

    diff_res = _run(
        ["git", "diff", "--name-only", "--diff-filter=U"], cwd=worktree, check=True
    )
    conflicted = [line.strip() for line in diff_res.stdout.splitlines() if line.strip()]
    if not conflicted:
        raise RuntimeError(
            f"git merge {target_ref} failed without unmerged files: {res.stderr.strip()}"
        )

    resolved_files: list[str] = []
    for rel_path in conflicted:
        if not is_auto_resolvable_rst(rel_path):
            raise RuntimeError(
                f"Refusing to auto-resolve unexpected conflict in {rel_path}"
            )
        file_path = worktree / rel_path
        updated = resolve_squash_merge_rst_conflict(
            file_path.read_text(encoding="utf-8")
        )
        file_path.write_text(updated, encoding="utf-8")
        _run(["git", "add", rel_path], cwd=worktree)
        resolved_files.append(rel_path)

    _run(["git", "commit", "--no-edit"], cwd=worktree)
    return resolved_files


def _validate_top_of_stack(repo_dir: Path, worktree: Path) -> None:
    venv_bin = repo_dir / ".venv" / "bin"
    venv_py = venv_bin / "python3"
    venv_sphinx = venv_bin / "sphinx-build"
    if not venv_py.is_file() or not venv_sphinx.is_file():
        raise FileNotFoundError(
            f"Expected blog venv tools under {venv_bin} (python3, sphinx-build)"
        )

    _run([str(venv_py), ".github/scripts/audit_blog_posts.py"], cwd=worktree)
    with tempfile.TemporaryDirectory(prefix="blog-stack-sphinx-") as tmp_out:
        _run(
            [str(venv_sphinx), "-b", "html", "source", tmp_out, "-W"],
            cwd=worktree,
        )


def cascade_stack(
    *,
    repo: str,
    repo_dir: Path,
    chain: Sequence[PullRequestNode],
    gh_bin: str,
    base_branch: str = DEFAULT_BASE,
    skip_validate: bool = False,
) -> list[dict[str, Any]]:
    """Execute the bottom-up merge cascade in a disposable sibling worktree."""
    if not chain:
        return []

    _run(["git", "fetch", "origin", "--quiet"], cwd=repo_dir)
    worktree = repo_dir.parent / f"wt-{repo_dir.name}-stack-cascade"
    if worktree.exists():
        _run(
            ["git", "worktree", "remove", "--force", str(worktree)],
            cwd=repo_dir,
            check=False,
        )
    _run(["git", "worktree", "prune"], cwd=repo_dir)

    results: list[dict[str, Any]] = []
    try:
        root = chain[0]
        _run(
            [
                "git",
                "worktree",
                "add",
                "--detach",
                str(worktree),
                f"origin/{root.head_ref}",
            ],
            cwd=repo_dir,
        )

        resolved = _merge_and_resolve(worktree, f"origin/{base_branch}")
        _git_push(worktree, gh_bin, root.head_ref)
        head_sha = _run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=worktree
        ).stdout.strip()
        results.append(
            {
                "pr": root.number,
                "branch": root.head_ref,
                "merged": f"origin/{base_branch}",
                "resolved_conflicts": resolved,
                "sha": head_sha,
            }
        )

        for child in chain[1:]:
            parent_sha = _run(["git", "rev-parse", "HEAD"], cwd=worktree).stdout.strip()
            _run(
                ["git", "checkout", "--detach", f"origin/{child.head_ref}"],
                cwd=worktree,
            )
            child_resolved = _merge_and_resolve(worktree, parent_sha)
            _git_push(worktree, gh_bin, child.head_ref)
            child_sha = _run(
                ["git", "rev-parse", "--short", "HEAD"], cwd=worktree
            ).stdout.strip()
            results.append(
                {
                    "pr": child.number,
                    "branch": child.head_ref,
                    "merged": parent_sha[:7],
                    "resolved_conflicts": child_resolved,
                    "sha": child_sha,
                }
            )

        if not skip_validate:
            _validate_top_of_stack(repo_dir, worktree)
    finally:
        if worktree.exists():
            _run(
                ["git", "worktree", "remove", "--force", str(worktree)],
                cwd=repo_dir,
                check=False,
            )
        _run(["git", "worktree", "prune"], cwd=repo_dir, check=False)

    return results


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cascade origin/main merge-ups through a stacked blog PR chain."
    )
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub owner/repo")
    parser.add_argument(
        "--repo-dir",
        type=Path,
        default=Path(os.environ.get("WORKSPACE_ROOT", str(Path.home() / "Github")))
        / "carlkidcrypto.github.io",
        help="Path to primary local clone of carlkidcrypto.github.io",
    )
    parser.add_argument(
        "--base", default=DEFAULT_BASE, help="Base branch (default: main)"
    )
    parser.add_argument(
        "--root-pr",
        type=int,
        default=None,
        help="Explicit root PR number to start the stack cascade from",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Perform merges, resolve RST conflicts, push, and validate (default: dry-run)",
    )
    parser.add_argument(
        "--skip-validate",
        action="store_true",
        help="Skip audit_blog_posts.py and sphinx-build -W validation after cascade",
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    gh_bin = find_gh()
    prs = fetch_open_prs(gh_bin, args.repo)
    chain = build_stack_chain(prs, base_branch=args.base, root_pr=args.root_pr)

    if not args.apply:
        payload = {
            "mode": "dry-run",
            "repo": args.repo,
            "base": args.base,
            "stack": [asdict(node) for node in chain],
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        elif not chain:
            print(f"No open stacked blog PR chain found targeting {args.base}.")
        else:
            print(f"Dry-run stack cascade for {args.repo} (base={args.base}):")
            for idx, node in enumerate(chain, start=1):
                print(
                    f"  {idx}. #{node.number} [{node.head_ref} -> {node.base_ref}] "
                    f"mergeable={node.mergeable}"
                )
            print(
                "Pass --apply to execute merge-up, resolve RST conflicts, push, and validate."
            )
        return 0

    if not args.repo_dir.is_dir():
        print(
            f"ERROR: Repository directory not found: {args.repo_dir}", file=sys.stderr
        )
        return 2

    results = cascade_stack(
        repo=args.repo,
        repo_dir=args.repo_dir,
        chain=chain,
        gh_bin=gh_bin,
        base_branch=args.base,
        skip_validate=args.skip_validate,
    )
    if args.json:
        print(
            json.dumps(
                {"mode": "apply", "repo": args.repo, "results": results}, indent=2
            )
        )
    else:
        for item in results:
            conflicts = (
                f" (resolved: {', '.join(item['resolved_conflicts'])})"
                if item["resolved_conflicts"]
                else ""
            )
            print(
                f"Updated #{item['pr']} ({item['branch']}) -> {item['sha']}"
                f" [merged {item['merged']}]{conflicts}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
