#!/usr/bin/env python3
"""Read-only fleet-wide DRY audit across carlkidcrypto repositories.

Scans ``origin/main`` of local clones via ``git ls-tree`` and ``git show``
(never mutating working trees) and reports:
1. ``shared-workflows`` 40-char SHA pin drift per consumer repository.
2. Inline ``.github/workflows/*.yml`` repeated across 2+ repos or large inline
   workflows alongside ``reusable_*.yml`` callers.
3. Local ``.github/actions/*/action.yml`` wrappers duplicating ``shared-workflows/actions/*``.
4. ``gh-aw`` ``.github/workflows/*.md`` files across 2+ repos missing ``shared-workflows/shared/`` imports.
5. Repeated helper scripts across ``.github/scripts/``, ``tools/``, ``release_tools/``,
   and ``scripts/`` grouped by SHA-256 content hash.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _cmd_security import validate_cmd_arg

ALLOWED_GIT_FLAGS = frozenset({"-C", "-r", "--name-only", "--short", "--quiet"})

DEFAULT_OWNER = "carlkidcrypto"
DEFAULT_SHARED_REPO = "shared-workflows"
DEFAULT_CONSUMER_REPOS = (
    "ezsnmp",
    "ezsnmp_data_logger",
    "purpleair_api",
    "purpleair_data_logger",
    "purpleair-matterbridge",
    "os-specific-runner",
    "carlkidcrypto.github.io",
)
SCRIPT_PREFIXES = (".github/scripts/", "tools/", "release_tools/", "scripts/")
SCRIPT_SUFFIXES = (".py", ".sh", ".ps1")
DEFAULT_MIN_INLINE_LINES = 120


def _compile_sha_pattern(owner: str, shared_repo: str) -> re.Pattern[str]:
    return re.compile(
        rf"{re.escape(owner)}/{re.escape(shared_repo)}/[^\s@]+@([0-9a-f]{{40}})"
    )


def default_workspace_root() -> Path:
    """Resolve workspace root from WORKSPACE_ROOT or ~/Github."""
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root:
        return Path(env_root).expanduser()
    return Path.home() / "Github"


def run_git(repo_dir: Path, *args: str) -> str:
    """Execute a read-only git command and return stdout (empty string on failure)."""
    safe_repo_dir = validate_cmd_arg(str(repo_dir), ALLOWED_GIT_FLAGS)
    safe_args = [validate_cmd_arg(arg, ALLOWED_GIT_FLAGS) for arg in args]
    res = subprocess.run(
        ["git", "-C", safe_repo_dir, *safe_args],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout if res.returncode == 0 else ""


def fetch_origin_main(repo_dir: Path) -> bool:
    """Fetch origin/main quietly without mutating the working tree."""
    safe_repo_dir = validate_cmd_arg(str(repo_dir), ALLOWED_GIT_FLAGS)
    res = subprocess.run(
        ["git", "-C", safe_repo_dir, "fetch", "origin", "main", "--quiet"],
        capture_output=True,
        text=True,
        check=False,
    )
    return res.returncode == 0


def list_tree(repo_dir: Path, ref: str, path: str = "") -> List[str]:
    """List tracked files under a git ref (optionally scoped to a path)."""
    args = ["ls-tree", "-r", "--name-only", ref]
    if path:
        args.append(path)
    return [line for line in run_git(repo_dir, *args).splitlines() if line.strip()]


def read_blob(repo_dir: Path, ref: str, path: str) -> str:
    """Read a blob from a git ref."""
    return run_git(repo_dir, "show", f"{ref}:{path}")


def _inspect_shared_workflows(sw_repo: Path, ref: str) -> Dict[str, Any]:
    """Discover canonical reusable workflows, actions, scripts, and gh-aw fragments."""
    sw_head = run_git(sw_repo, "rev-parse", "--short", ref).strip()
    sw_full = run_git(sw_repo, "rev-parse", ref).strip()
    reusables = sorted(
        Path(f).name
        for f in list_tree(sw_repo, ref, ".github/workflows")
        if Path(f).name.startswith("reusable_")
    )
    actions = sorted(
        {f.split("/")[1] for f in list_tree(sw_repo, ref, "actions") if "/" in f}
    )
    scripts = sorted(
        Path(f).name
        for f in list_tree(sw_repo, ref, "scripts")
        if "/tests/" not in f and f.endswith((".py", ".sh"))
    )
    shared_md = sorted(Path(f).name for f in list_tree(sw_repo, ref, "shared"))
    return {
        "head_short": sw_head,
        "head_full": sw_full,
        "reusable_workflows": reusables,
        "composite_actions": actions,
        "shared_scripts": scripts,
        "gh_aw_fragments": shared_md,
    }


def _scan_consumer_repo(
    repo_name: str,
    repo_dir: Path,
    ref: str,
    owner: str,
    shared_repo: str,
    sha_re: re.Pattern[str],
    wf_by_name: Dict[str, List[Tuple[str, int, bool]]],
    md_by_name: Dict[str, List[Tuple[str, int, bool]]],
    action_by_name: Dict[str, List[str]],
    script_by_name: Dict[str, List[Tuple[str, str, int, str]]],
    sha_pins: Dict[str, Set[str]],
) -> None:
    """Scan a single consumer repository's tracked files on ``ref``."""
    reusable_prefix = f"{owner}/{shared_repo}/.github/workflows/reusable_"
    shared_md_prefix = f"{owner}/{shared_repo}/shared/"

    for rel_path in list_tree(repo_dir, ref):
        if (
            rel_path.startswith(".github/workflows/")
            and rel_path.endswith(".yml")
            and not rel_path.endswith(".lock.yml")
        ):
            content = read_blob(repo_dir, ref, rel_path)
            lines = len(content.splitlines())
            uses_reusable = reusable_prefix in content
            for match in sha_re.finditer(content):
                sha_pins[repo_name].add(match.group(1)[:7])
            wf_by_name[Path(rel_path).name].append((repo_name, lines, uses_reusable))
        elif rel_path.startswith(".github/workflows/") and rel_path.endswith(".md"):
            content = read_blob(repo_dir, ref, rel_path)
            lines = len(content.splitlines())
            uses_import = shared_md_prefix in content
            for match in sha_re.finditer(content):
                sha_pins[repo_name].add(match.group(1)[:7])
            md_by_name[Path(rel_path).name].append((repo_name, lines, uses_import))
        elif rel_path.startswith(".github/actions/") and rel_path.endswith(
            "/action.yml"
        ):
            parts = rel_path.split("/")
            if len(parts) >= 4:
                action_by_name[parts[2]].append(repo_name)
            content = read_blob(repo_dir, ref, rel_path)
            for match in sha_re.finditer(content):
                sha_pins[repo_name].add(match.group(1)[:7])
        elif (
            rel_path.startswith(SCRIPT_PREFIXES)
            and rel_path.endswith(SCRIPT_SUFFIXES)
            and "/tests/" not in rel_path
        ):
            content = read_blob(repo_dir, ref, rel_path)
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:8]
            script_by_name[Path(rel_path).name].append(
                (repo_name, rel_path, len(content.splitlines()), digest)
            )


def run_audit(
    workspace_root: Path,
    repos: Sequence[str] = DEFAULT_CONSUMER_REPOS,
    *,
    owner: str = DEFAULT_OWNER,
    shared_repo: str = DEFAULT_SHARED_REPO,
    ref: str = "origin/main",
    do_fetch: bool = True,
    min_inline_lines: int = DEFAULT_MIN_INLINE_LINES,
) -> Dict[str, Any]:
    """Run the fleet-wide DRY audit and return a structured report dictionary."""
    sw_dir = workspace_root / shared_repo
    if do_fetch:
        for name in [shared_repo, *repos]:
            repo_dir = workspace_root / name
            if repo_dir.is_dir():
                fetch_origin_main(repo_dir)

    sw_info = (
        _inspect_shared_workflows(sw_dir, ref)
        if sw_dir.is_dir()
        else {
            "head_short": "",
            "head_full": "",
            "reusable_workflows": [],
            "composite_actions": [],
            "shared_scripts": [],
            "gh_aw_fragments": [],
        }
    )
    sw_head = sw_info["head_short"]
    sw_actions_set = set(sw_info["composite_actions"])
    sha_re = _compile_sha_pattern(owner, shared_repo)

    wf_by_name: Dict[str, List[Tuple[str, int, bool]]] = defaultdict(list)
    md_by_name: Dict[str, List[Tuple[str, int, bool]]] = defaultdict(list)
    action_by_name: Dict[str, List[str]] = defaultdict(list)
    script_by_name: Dict[str, List[Tuple[str, str, int, str]]] = defaultdict(list)
    sha_pins: Dict[str, Set[str]] = defaultdict(set)
    scanned_repos: List[str] = []
    missing_repos: List[str] = []

    for repo_name in repos:
        repo_dir = workspace_root / repo_name
        if not repo_dir.is_dir():
            missing_repos.append(repo_name)
            continue
        scanned_repos.append(repo_name)
        _scan_consumer_repo(
            repo_name,
            repo_dir,
            ref,
            owner,
            shared_repo,
            sha_re,
            wf_by_name,
            md_by_name,
            action_by_name,
            script_by_name,
            sha_pins,
        )

    pin_drift: Dict[str, Dict[str, Any]] = {}
    for repo_name in scanned_repos:
        pins = sorted(sha_pins.get(repo_name, set()))
        up_to_date = bool(sw_head) and pins == [sw_head]
        pin_drift[repo_name] = {
            "pins": pins,
            "up_to_date": up_to_date,
        }

    inline_workflows: Dict[str, Dict[str, Any]] = {}
    for name in sorted(wf_by_name):
        entries = wf_by_name[name]
        inline = [{"repo": r, "lines": ln} for r, ln, sw in entries if not sw]
        reused = [{"repo": r, "lines": ln} for r, ln, sw in entries if sw]
        if (
            len(inline) >= 2
            or (len(inline) >= 1 and len(reused) >= 1)
            or (len(inline) == 1 and inline[0]["lines"] >= min_inline_lines)
        ):
            inline_workflows[name] = {
                "inline": inline,
                "reusable_callers": reused,
            }

    local_actions: Dict[str, Dict[str, Any]] = {}
    for name in sorted(action_by_name):
        local_actions[name] = {
            "repos": sorted(action_by_name[name]),
            "in_shared_workflows": name in sw_actions_set,
        }

    agentic_workflows: Dict[str, Dict[str, Any]] = {}
    for name in sorted(md_by_name):
        entries = md_by_name[name]
        if len(entries) >= 2:
            agentic_workflows[name] = {
                "no_shared_import": [
                    {"repo": r, "lines": ln} for r, ln, imp in entries if not imp
                ],
                "with_import": [
                    {"repo": r, "lines": ln} for r, ln, imp in entries if imp
                ],
            }

    repeated_scripts: Dict[str, Dict[str, Any]] = {}
    for name in sorted(script_by_name):
        entries = script_by_name[name]
        if len(entries) >= 2:
            hashes = {digest for _, _, _, digest in entries}
            repeated_scripts[name] = {
                "identical": len(hashes) == 1,
                "variant_count": len(hashes),
                "occurrences": [
                    {"repo": r, "path": p, "lines": ln, "sha8": digest}
                    for r, p, ln, digest in entries
                ],
            }

    return {
        "workspace_root": str(workspace_root),
        "ref": ref,
        "shared_workflows": sw_info,
        "scanned_repos": scanned_repos,
        "missing_repos": missing_repos,
        "sha_pin_drift": pin_drift,
        "inline_workflows": inline_workflows,
        "local_actions": local_actions,
        "agentic_workflows": agentic_workflows,
        "repeated_scripts": repeated_scripts,
    }


def format_report(report: Dict[str, Any]) -> str:
    """Format a structured DRY audit report into concise human-readable text."""
    lines: List[str] = []
    sw = report["shared_workflows"]
    sw_head = sw["head_short"] or "unknown"
    sw_full = sw["head_full"] or "unknown"
    lines.append(
        f"=== SHARED-WORKFLOWS {report['ref'].upper()}: {sw_head} ({sw_full}) ==="
    )
    lines.append(
        f"Reusable workflows ({len(sw['reusable_workflows'])}): {sw['reusable_workflows']}"
    )
    lines.append(
        f"Composite actions ({len(sw['composite_actions'])}): {sw['composite_actions']}"
    )
    lines.append(
        f"Shared scripts ({len(sw['shared_scripts'])}): {sw['shared_scripts']}"
    )
    lines.append(
        f"gh-aw shared fragments ({len(sw['gh_aw_fragments'])}): {sw['gh_aw_fragments']}"
    )

    if report["missing_repos"]:
        lines.append(f"Skipped missing clones: {', '.join(report['missing_repos'])}")

    lines.append("\n=== 1. SHARED-WORKFLOWS SHA PIN DRIFT ===")
    for repo_name, info in report["sha_pin_drift"].items():
        if info["up_to_date"]:
            status = "UP-TO-DATE"
        else:
            pins_str = ", ".join(info["pins"]) or "none"
            status = f"DRIFT ({pins_str} vs {sw_head})"
        lines.append(f"  {repo_name:26s}: {status}")

    lines.append(
        "\n=== 2. INLINE / NON-REUSABLE WORKFLOWS REPEATED ACROSS 2+ REPOS ==="
    )
    if not report["inline_workflows"]:
        lines.append("  (none)")
    for name, info in report["inline_workflows"].items():
        inline_fmt = [(e["repo"], e["lines"]) for e in info["inline"]]
        reused_fmt = [(e["repo"], e["lines"]) for e in info["reusable_callers"]]
        lines.append(f"  {name:42s} inline={inline_fmt} | reusable_caller={reused_fmt}")

    lines.append("\n=== 3. LOCAL COMPOSITE ACTIONS (.github/actions/*) ===")
    if not report["local_actions"]:
        lines.append("  (none)")
    for name, info in report["local_actions"].items():
        tag = " [IN SHARED-WORKFLOWS!]" if info["in_shared_workflows"] else ""
        lines.append(f"  {name:35s}: {info['repos']}{tag}")

    lines.append(
        "\n=== 4. AGENTIC WORKFLOWS (.github/workflows/*.md) ACROSS 2+ REPOS ==="
    )
    if not report["agentic_workflows"]:
        lines.append("  (none)")
    for name, info in report["agentic_workflows"].items():
        no_imp = [(e["repo"], e["lines"]) for e in info["no_shared_import"]]
        with_imp = [(e["repo"], e["lines"]) for e in info["with_import"]]
        lines.append(f"  {name:42s} no_shared_import={no_imp} | with_import={with_imp}")

    lines.append(
        "\n=== 5. REPEATED SCRIPTS ACROSS 2+ REPOS (.github/scripts, tools, release_tools, scripts) ==="
    )
    if not report["repeated_scripts"]:
        lines.append("  (none)")
    for name, info in report["repeated_scripts"].items():
        label = (
            "IDENTICAL" if info["identical"] else f"{info['variant_count']} variants"
        )
        summary = ", ".join(
            f"{o['repo']}:{o['path']}({o['lines']}L,{o['sha8']})"
            for o in info["occurrences"]
        )
        lines.append(f"  {name:38s} [{label}] -> {summary}")

    return "\n".join(lines)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Read-only fleet-wide DRY audit across carlkidcrypto repositories."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=default_workspace_root(),
        help="Workspace directory containing repository clones (default: $WORKSPACE_ROOT or ~/Github).",
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help=f"GitHub owner/org (default: {DEFAULT_OWNER}).",
    )
    parser.add_argument(
        "--shared-repo",
        default=DEFAULT_SHARED_REPO,
        help=f"Shared workflows repository directory name (default: {DEFAULT_SHARED_REPO}).",
    )
    parser.add_argument(
        "--repo",
        action="append",
        dest="repos",
        help="Consumer repository name to scan (repeatable; defaults to all 7 ecosystem consumer repos).",
    )
    parser.add_argument(
        "--ref",
        default="origin/main",
        help="Git ref to inspect in each repository (default: origin/main).",
    )
    parser.add_argument(
        "--no-fetch",
        action="store_true",
        help="Skip `git fetch origin main --quiet` before scanning.",
    )
    parser.add_argument(
        "--min-inline-lines",
        type=int,
        default=DEFAULT_MIN_INLINE_LINES,
        help=f"Minimum line count to flag single-repo inline workflows (default: {DEFAULT_MIN_INLINE_LINES}).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON instead of human-readable text.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    repos = tuple(args.repos) if args.repos else DEFAULT_CONSUMER_REPOS
    report = run_audit(
        args.root.expanduser(),
        repos=repos,
        owner=args.owner,
        shared_repo=args.shared_repo,
        ref=args.ref,
        do_fetch=not args.no_fetch,
        min_inline_lines=args.min_inline_lines,
    )
    if args.json_output:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
