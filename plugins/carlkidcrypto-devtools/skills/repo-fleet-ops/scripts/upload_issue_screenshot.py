#!/usr/bin/env python3
"""Upload anonymized screenshots to an orphan `ci-screenshots` branch.

GitHub's REST/GraphQL API has no public endpoint for uploading binary issue or
PR attachments. This helper copies one or more local image files into a
dedicated orphan branch (`ci-screenshots`) via an isolated temporary git
worktree, commits and pushes them, prints pinned 40-char commit SHA
`raw.githubusercontent.com` Markdown image tags, and cleanly prunes the
worktree.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
DEFAULT_BRANCH = "ci-screenshots"
DEFAULT_SUBDIR = "issue-screenshots"


def validate_branch_name(branch: str) -> str:
    """Validate a git branch name against command/argument injection."""
    cleaned = branch.strip()
    if (
        not cleaned
        or cleaned.startswith("-")
        or ".." in cleaned
        or not SAFE_BRANCH_RE.fullmatch(cleaned)
    ):
        raise ValueError(f"Unsafe git branch name: {branch!r}")
    return cleaned


def validate_commit_message(message: str) -> str:
    """Validate a git commit message has no NUL bytes and is non-empty."""
    cleaned = message.strip()
    if not cleaned or "\x00" in cleaned or cleaned.startswith("-"):
        raise ValueError(f"Unsafe commit message: {message!r}")
    return cleaned


_SAFE_GIT_ARG_RE = re.compile(r"^[\x20-\x7e]+$")
_ALLOWED_GIT_FLAGS = frozenset(
    {
        "-B",
        "-b",
        "-m",
        "-u",
        "--force",
        "--orphan",
        "--porcelain",
        "--prune",
        "--quiet",
        "--verify",
    }
)


def _run_git(
    repo_dir: Path, args: list[str], *, capture: bool = True
) -> subprocess.CompletedProcess[str]:
    safe_args: list[str] = []
    for arg in args:
        if not isinstance(arg, str) or not _SAFE_GIT_ARG_RE.fullmatch(arg):
            raise ValueError(f"Unsafe git argument: {arg!r}")
        if arg.startswith("-") and arg != "--":
            if arg.split("=", 1)[0] not in _ALLOWED_GIT_FLAGS:
                raise ValueError(f"Disallowed git flag: {arg!r}")
        safe_args.append(arg)
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["PATH"] = (
        f"{Path.home() / '.local' / 'bin'}:/usr/local/bin:/usr/bin:/bin:"
        + env.get("PATH", "")
    )
    return subprocess.run(
        ["git", *safe_args],
        cwd=str(repo_dir),
        env=env,
        check=True,
        text=True,
        capture_output=capture,
    )


def infer_github_slug(remote_url: str) -> str:
    """Extract `owner/repo` from an HTTPS or SSH GitHub remote URL."""
    cleaned = remote_url.strip().removesuffix(".git")
    match = re.search(r"github\.com[:/]([^/]+/[^/]+)$", cleaned)
    if not match:
        raise ValueError(f"Could not parse GitHub owner/repo from remote: {remote_url}")
    return match.group(1)


def build_raw_url(repo_slug: str, commit_sha: str, rel_path: str) -> str:
    """Build a pinned raw.githubusercontent.com URL for an uploaded image."""
    clean_rel = rel_path.lstrip("/")
    return f"https://raw.githubusercontent.com/{repo_slug}/{commit_sha}/{clean_rel}"


def validate_safe_subdir(subdir: str) -> Path:
    """Ensure `subdir` contains only safe path segments (no traversal)."""
    parts = [p for p in Path(subdir).parts if p not in ("", ".")]
    if not parts or any(p == ".." or not SAFE_SEGMENT_RE.match(p) for p in parts):
        raise ValueError(f"Unsafe subdirectory path: {subdir!r}")
    return Path(*parts)


def upload_screenshots(
    repo_dir: Path,
    files: list[Path],
    *,
    branch: str = DEFAULT_BRANCH,
    subdir: str = DEFAULT_SUBDIR,
    commit_message: str = "docs(screenshots): add anonymized issue screenshots",
    repo_slug: str | None = None,
    dry_run: bool = False,
) -> dict[str, object]:
    """Copy `files` to `branch` in an isolated worktree and return pinned URLs."""
    resolved_repo = repo_dir.resolve()
    if not (resolved_repo / ".git").exists():
        raise ValueError(f"Not a git repository: {resolved_repo}")

    safe_branch = validate_branch_name(branch)
    safe_message = validate_commit_message(commit_message)
    safe_subdir = validate_safe_subdir(subdir)
    resolved_files = []
    for f in files:
        rf = f.resolve()
        if not rf.is_file():
            raise FileNotFoundError(f"Image file not found: {rf}")
        if not SAFE_SEGMENT_RE.match(rf.name):
            raise ValueError(f"Unsafe filename: {rf.name!r}")
        resolved_files.append(rf)

    if repo_slug is None:
        remote = _run_git(resolved_repo, ["remote", "get-url", "origin"]).stdout
        repo_slug = infer_github_slug(remote)

    if dry_run:
        entries = [
            {
                "file": str(rf),
                "dest": str(safe_subdir / rf.name),
                "url": build_raw_url(
                    repo_slug, "<COMMIT_SHA>", (safe_subdir / rf.name).as_posix()
                ),
            }
            for rf in resolved_files
        ]
        return {
            "repo": repo_slug,
            "branch": safe_branch,
            "commit_sha": None,
            "dry_run": True,
            "images": entries,
        }

    _run_git(resolved_repo, ["fetch", "origin", "--prune"])
    wt_dir = resolved_repo.parent / f"wt-{resolved_repo.name}-{safe_branch}"
    if wt_dir.exists():
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt_dir)],
            cwd=str(resolved_repo),
            check=False,
        )
        _run_git(resolved_repo, ["worktree", "prune"])

    remote_ref = f"refs/remotes/origin/{safe_branch}"
    has_remote = (
        subprocess.run(
            ["git", "show-ref", "--verify", "--quiet", remote_ref],
            cwd=str(resolved_repo),
            check=False,
        ).returncode
        == 0
    )

    try:
        if has_remote:
            _run_git(
                resolved_repo,
                [
                    "worktree",
                    "add",
                    "-B",
                    safe_branch,
                    str(wt_dir),
                    f"origin/{safe_branch}",
                ],
            )
        else:
            _run_git(
                resolved_repo,
                ["worktree", "add", "--orphan", "-b", safe_branch, str(wt_dir)],
            )

        dest_dir = wt_dir / safe_subdir
        dest_dir.mkdir(parents=True, exist_ok=True)
        rel_paths: list[str] = []
        for rf in resolved_files:
            dest_file = (dest_dir / rf.name).resolve()
            if not dest_file.is_relative_to(wt_dir.resolve()):
                raise ValueError(f"Destination escapes worktree: {dest_file}")
            shutil.copy2(rf, dest_file)
            rel_paths.append((safe_subdir / rf.name).as_posix())

        _run_git(wt_dir, ["add", "--", *rel_paths])
        status = _run_git(wt_dir, ["status", "--porcelain", "--", *rel_paths]).stdout
        if status.strip():
            _run_git(wt_dir, ["commit", "-m", safe_message])
            _run_git(wt_dir, ["push", "-u", "origin", safe_branch])

        commit_sha = _run_git(wt_dir, ["rev-parse", "HEAD"]).stdout.strip()
        images = []
        for rf, rel in zip(resolved_files, rel_paths):
            url = build_raw_url(repo_slug, commit_sha, rel)
            images.append(
                {
                    "file": str(rf),
                    "dest": rel,
                    "url": url,
                    "markdown": f"![{rf.stem}]({url})",
                }
            )
        return {
            "repo": repo_slug,
            "branch": safe_branch,
            "commit_sha": commit_sha,
            "dry_run": False,
            "images": images,
        }
    finally:
        subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt_dir)],
            cwd=str(resolved_repo),
            check=False,
        )
        subprocess.run(
            ["git", "worktree", "prune"],
            cwd=str(resolved_repo),
            check=False,
        )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Upload anonymized screenshots to an orphan ci-screenshots branch."
    )
    parser.add_argument(
        "--repo-dir",
        required=True,
        type=Path,
        help="Path to the local git repository checkout",
    )
    parser.add_argument(
        "--files",
        nargs="+",
        required=True,
        type=Path,
        help="One or more anonymized image files to upload",
    )
    parser.add_argument(
        "--branch",
        default=DEFAULT_BRANCH,
        help=f"Target orphan branch name (default: {DEFAULT_BRANCH})",
    )
    parser.add_argument(
        "--subdir",
        default=DEFAULT_SUBDIR,
        help=f"Subdirectory inside the orphan branch (default: {DEFAULT_SUBDIR})",
    )
    parser.add_argument(
        "--message",
        default="docs(screenshots): add anonymized issue screenshots",
        help="Commit message",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate files and print planned URLs without touching git",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output",
    )
    args = parser.parse_args(argv)

    result = upload_screenshots(
        args.repo_dir,
        args.files,
        branch=args.branch,
        subdir=args.subdir,
        commit_message=args.message,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for img in result["images"]:  # type: ignore[index]
            print(img.get("markdown") or img["url"])


if __name__ == "__main__":
    main()
