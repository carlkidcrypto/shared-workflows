#!/usr/bin/env python3
"""Fleet-wide GitHub Agentic Workflows (gh-aw) upgrade & compile helper.

Scans carlkidcrypto repositories for `.github/workflows/*.md` agentic workflows,
optionally upgrades the local `gh-aw` CLI extension, and in `--apply` mode runs
`gh aw upgrade && gh aw compile --validate` inside isolated sibling worktrees
(`wt-<repo>-upgrade-gh-aw`), committing updated lockfiles and opening draft PRs
without ever merging.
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
from typing import Any

DEFAULT_OWNER = "carlkidcrypto"
DEFAULT_REPOS = [
    "ezsnmp",
    "ezsnmp_data_logger",
    "purpleair_api",
    "purpleair_data_logger",
    "purpleair-matterbridge",
    "carlkidcrypto.github.io",
    "os-specific-runner",
]
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SAFE_BRANCH_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")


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


def _safe_args(args: list[str]) -> list[str]:
    safe: list[str] = []
    for arg in args:
        if not isinstance(arg, str) or _CONTROL_CHARS_RE.search(arg):
            raise ValueError(f"Unsafe CLI argument: {arg!r}")
        safe.append(arg)
    return safe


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


def list_aw_markdown_workflows(repo_dir: Path, ref: str = "origin/main") -> list[str]:
    """Return `.github/workflows/*.md` files tracked on *ref*."""
    proc = run_cmd(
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
        return []
    return sorted(
        f".github/workflows/{line.strip()}"
        for line in proc.stdout.splitlines()
        if line.strip().endswith(".md")
    )


def get_gh_aw_version(gh_bin: str) -> str:
    """Return the installed `gh aw --version` string."""
    proc = run_cmd([gh_bin, "aw", "--version"])
    return (proc.stdout or proc.stderr or "").strip()


def process_repo(
    repo_name: str,
    owner: str,
    root: Path,
    gh_bin: str,
    apply: bool = False,
    open_prs: bool = False,
    branch_name: str = "chore/upgrade-gh-aw",
) -> dict[str, Any]:
    """Inspect or upgrade/recompile gh-aw workflows for a single repository."""
    if not _SAFE_NAME_RE.fullmatch(repo_name) or not _SAFE_NAME_RE.fullmatch(owner):
        raise ValueError(f"Invalid owner/repo: {owner!r}/{repo_name!r}")
    if not _SAFE_BRANCH_RE.fullmatch(branch_name) or ".." in branch_name:
        raise ValueError(f"Invalid branch name: {branch_name!r}")
    repo_dir = root / repo_name
    result: dict[str, Any] = {
        "repo": f"{owner}/{repo_name}",
        "exists": repo_dir.is_dir(),
        "workflows": [],
        "status": "skipped",
        "changed_files": [],
        "pr_url": "",
        "error": "",
    }
    if not repo_dir.is_dir():
        result["status"] = "missing-local-clone"
        return result

    run_cmd(["git", "-C", str(repo_dir), "fetch", "origin", "main"])
    workflows = list_aw_markdown_workflows(repo_dir)
    result["workflows"] = workflows
    if not workflows:
        result["status"] = "no-aw-workflows"
        return result

    if not apply:
        result["status"] = "would-compile"
        return result

    wt_dir = root / f"wt-{repo_name}-upgrade-gh-aw"
    try:
        run_cmd(
            [
                "git",
                "-C",
                str(repo_dir),
                "worktree",
                "add",
                "-B",
                branch_name,
                str(wt_dir),
                "origin/main",
            ],
            check=True,
        )
        run_cmd([gh_bin, "aw", "upgrade"], cwd=wt_dir)
        compile_proc = run_cmd([gh_bin, "aw", "compile", "--validate"], cwd=wt_dir)
        if compile_proc.returncode != 0:
            result["status"] = "compile-failed"
            result["error"] = (compile_proc.stderr or compile_proc.stdout).strip()
            return result

        status_proc = run_cmd(["git", "-C", str(wt_dir), "status", "--porcelain"])
        changed = [
            line[3:].strip()
            for line in status_proc.stdout.splitlines()
            if len(line) > 3
            and (
                line[3:].strip().startswith(".github/workflows/")
                or line[3:].strip().startswith(".github/aw/")
            )
        ]
        result["changed_files"] = changed
        if not changed:
            result["status"] = "up-to-date"
            return result

        run_cmd(["git", "-C", str(wt_dir), "add", "--", *changed], check=True)
        aw_ver = get_gh_aw_version(gh_bin) or "latest"
        run_cmd(
            [
                "git",
                "-C",
                str(wt_dir),
                "commit",
                "-m",
                f"chore(aw): upgrade gh-aw ({aw_ver}) and recompile workflows",
            ],
            check=True,
        )
        run_cmd(
            [
                "git",
                "-C",
                str(wt_dir),
                "-c",
                f"credential.helper=!{gh_bin} auth git-credential",
                "push",
                "-u",
                "origin",
                branch_name,
            ],
            check=True,
        )
        result["status"] = "pushed"

        if open_prs:
            pr_proc = run_cmd(
                [
                    gh_bin,
                    "pr",
                    "create",
                    "--repo",
                    f"{owner}/{repo_name}",
                    "--base",
                    "main",
                    "--head",
                    branch_name,
                    "--draft",
                    "--title",
                    f"chore(aw): upgrade gh-aw ({aw_ver}) and recompile workflows",
                    "--body",
                    "Automated local `gh aw upgrade && gh aw compile --validate` run.",
                ]
            )
            if pr_proc.returncode == 0:
                result["pr_url"] = pr_proc.stdout.strip()
                result["status"] = "pr-opened"
            else:
                result["error"] = pr_proc.stderr.strip()
    except Exception as exc:
        result["status"] = "error"
        result["error"] = str(exc)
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

    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Upgrade gh-aw and recompile agentic workflows across repositories."
    )
    parser.add_argument("--owner", default=DEFAULT_OWNER)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(os.environ.get("WORKSPACE_ROOT", str(Path.home() / "Github"))),
        help="Workspace directory containing repository clones.",
    )
    parser.add_argument("--repo", "-r", action="append", dest="repos")
    parser.add_argument(
        "--upgrade-extension",
        action="store_true",
        help="Run `gh extension upgrade github/gh-aw` before processing repos.",
    )
    parser.add_argument(
        "--apply", action="store_true", help="Execute upgrade & compile."
    )
    parser.add_argument(
        "--open-prs", action="store_true", help="Open draft PRs after push."
    )
    parser.add_argument("--branch", default="chore/upgrade-gh-aw")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    gh_bin = find_gh()
    if args.upgrade_extension and args.apply:
        run_cmd([gh_bin, "extension", "upgrade", "github/gh-aw"])

    repos = args.repos if args.repos else DEFAULT_REPOS
    results = [
        process_repo(
            repo_name=r.split("/")[-1],
            owner=r.split("/")[0] if "/" in r else args.owner,
            root=args.root.expanduser().resolve(),
            gh_bin=gh_bin,
            apply=args.apply,
            open_prs=args.open_prs,
            branch_name=args.branch,
        )
        for r in repos
    ]
    if args.json_output:
        print(
            json.dumps(
                {"gh_aw_version": get_gh_aw_version(gh_bin), "repos": results}, indent=2
            )
        )
    else:
        print(f"gh-aw: {get_gh_aw_version(gh_bin)}")
        for item in results:
            extra = f" -> {item['pr_url']}" if item["pr_url"] else ""
            err = f" ({item['error']})" if item["error"] else ""
            print(
                f"  {item['repo']:<34} workflows={len(item['workflows']):<2} "
                f"status={item['status']}{extra}{err}"
            )
    return 1 if any(r["status"] in ("error", "compile-failed") for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
