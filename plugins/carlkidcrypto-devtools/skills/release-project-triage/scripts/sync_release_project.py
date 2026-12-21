#!/usr/bin/env python3
"""Discover issues/PRs between releases, categorize/label them, and add to an open GitHub Project.

Dry-run by default; pass `--apply` to apply labels and add items to a GitHub Project V2.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

DEFAULT_OWNER = "carlkidcrypto"
REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
OWNER_RE = re.compile(r"^[A-Za-z0-9._-]+$")
TAG_RE = re.compile(r"^[A-Za-z0-9._+\-/]+$")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
ALLOWED_GH_SUBCOMMANDS = frozenset(
    {"release", "api", "issue", "pr", "project", "label"}
)

# Standard searchable label catalog (name -> (hex_color, description))
LABEL_CATALOG: Dict[str, Tuple[str, str]] = {
    "enhancement": ("a2eeef", "New feature or request"),
    "bug": ("d73a4a", "Something isn't working"),
    "performance": ("fbca04", "Performance optimization or benchmark"),
    "documentation": ("0075ca", "Documentation improvements or additions"),
    "tests": ("bfd4f2", "Unit, integration, or regression tests"),
    "ci": ("ededed", "CI/CD workflows and automation"),
    "dependencies": ("0366d6", "Dependency updates"),
    "automated-pr": ("c5def5", "Automated or agentic workflow pull request"),
    "area:cpp": ("5319e7", "C++ core sources or tests"),
    "area:python": ("3572a5", "Python bindings, modules, or tests"),
    "area:swig": ("1d76db", "SWIG interface files and typemaps"),
    "area:integration": ("0e8a16", "Integration tests and harnesses"),
    "area:packaging": ("f9d0c4", "Build, packaging, wheels, Docker, or Homebrew"),
}

CONVENTIONAL_PREFIX_RE = re.compile(
    r"^(feat|fix|perf|docs|ci|test|tests|chore|build|refactor)(?:\(([^)]+)\))?!?:\s*",
    re.IGNORECASE,
)
PR_NUMBER_RE = re.compile(r"(?:Merge pull request #|\(#)(\d+)\)?")
ISSUE_REF_RE = re.compile(
    r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|refs?|related\s+to|tracked\s+in)\s+#(\d+)",
    re.IGNORECASE,
)


def find_gh() -> str:
    """Locate the GitHub CLI executable."""
    for candidate in (
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
    ):
        if candidate:
            return candidate
    raise FileNotFoundError("GitHub CLI (`gh`) not found in PATH or standard locations")


def _validate_gh_args(gh_bin: str, args: Sequence[str]) -> List[str]:
    """Validate `gh` binary path and subcommand arguments before subprocess execution."""
    if not gh_bin or CONTROL_CHAR_RE.search(gh_bin) or not Path(gh_bin).is_file():
        raise ValueError(f"Invalid gh binary path: {gh_bin!r}")
    if not args or args[0] not in ALLOWED_GH_SUBCOMMANDS:
        raise ValueError(f"Disallowed gh subcommand: {list(args[:1])!r}")
    validated: List[str] = []
    for arg in args:
        if not isinstance(arg, str) or CONTROL_CHAR_RE.search(arg):
            raise ValueError(f"Invalid gh argument: {arg!r}")
        validated.append(arg)
    return validated


def run_gh(gh_bin: str, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run a `gh` subcommand and return the completed process."""
    safe_args = _validate_gh_args(gh_bin, args)
    return subprocess.run([gh_bin, *safe_args], text=True, capture_output=True)


def normalize_repo(owner: str, repo: str) -> str:
    """Normalize and validate repo argument into `owner/repo`."""
    clean_owner = owner.strip()
    clean_repo = repo.strip()
    if not OWNER_RE.match(clean_owner) or ".." in clean_owner:
        raise ValueError(f"Invalid repository owner: {owner!r}")
    full_repo = clean_repo if "/" in clean_repo else f"{clean_owner}/{clean_repo}"
    if not REPO_RE.match(full_repo) or ".." in full_repo:
        raise ValueError(f"Invalid repository identifier: {repo!r}")
    return full_repo


def validate_tag(tag: Optional[str]) -> Optional[str]:
    """Validate an optional release tag or git ref."""
    if tag is None:
        return None
    candidate = tag.strip()
    if (
        not candidate
        or not TAG_RE.match(candidate)
        or ".." in candidate
        or candidate.startswith("-")
    ):
        raise ValueError(f"Invalid release tag or ref: {tag!r}")
    return candidate


def extract_numbers_from_commits(
    commits: Iterable[Dict[str, Any]],
) -> Tuple[Set[int], Set[int]]:
    """Extract (pr_numbers, referenced_issue_numbers) from GitHub compare commit objects."""
    pr_numbers: Set[int] = set()
    issue_numbers: Set[int] = set()
    for commit_obj in commits:
        msg = ((commit_obj.get("commit") or {}).get("message")) or ""
        headline = msg.splitlines()[0] if msg else ""
        for match in PR_NUMBER_RE.finditer(headline):
            pr_numbers.add(int(match.group(1)))
        for match in ISSUE_REF_RE.finditer(msg):
            issue_numbers.add(int(match.group(1)))
    return pr_numbers, issue_numbers


def categorize_item(
    title: str,
    body: str = "",
    file_paths: Optional[Sequence[str]] = None,
    existing_labels: Optional[Sequence[str]] = None,
) -> List[str]:
    """Deterministically infer searchable type and area labels for an issue or PR."""
    labels: Set[str] = set()
    lowered_title = (title or "").strip().lower()
    lowered_body = (body or "").lower()
    files = list(file_paths or [])

    # 1. Conventional Commit prefix
    m = CONVENTIONAL_PREFIX_RE.match(title or "")
    if m:
        ctype = m.group(1).lower()
        scope = (m.group(2) or "").lower()
        if ctype == "feat":
            labels.add("enhancement")
        elif ctype == "fix":
            labels.add("bug")
        elif ctype == "perf":
            labels.add("performance")
        elif ctype == "docs":
            labels.add("documentation")
        elif ctype == "ci":
            labels.add("ci")
        elif ctype in ("test", "tests"):
            labels.add("tests")
        elif ctype == "build":
            labels.add("area:packaging")

        if "deps" in scope or "dependabot" in scope:
            labels.add("dependencies")
        if "swig" in scope:
            labels.add("area:swig")
        if "cpp" in scope or "c++" in scope:
            labels.add("area:cpp")
        if "python" in scope or "py" == scope:
            labels.add("area:python")
        if "integration" in scope or "fd" == scope:
            labels.add("area:integration")
        if "docker" in scope or "wheel" in scope or "release" in scope:
            labels.add("area:packaging")

    # 2. Title keyword heuristics
    if lowered_title.startswith("[aw]") or "gh-aw" in lowered_title:
        labels.add("automated-pr")
        labels.add("ci")
    if "dependabot" in lowered_title or "bump " in lowered_title:
        labels.add("dependencies")
    if "[bug]" in lowered_title or "crash" in lowered_title or "leak" in lowered_title:
        labels.add("bug")
    if "benchmark" in lowered_title or "performance" in lowered_title:
        labels.add("performance")
    if "readme" in lowered_title or "sphinx" in lowered_title or "doc" in lowered_title:
        labels.add("documentation")

    # 3. Changed file path heuristics (for PRs)
    for path in files:
        lp = path.lower()
        if lp.startswith(".github/workflows/") or lp.startswith(".github/scripts/"):
            labels.add("ci")
        if lp.startswith("integration_tests/"):
            labels.add("tests")
            labels.add("area:integration")
        if lp.startswith("cpp_tests/") or lp.endswith((".cpp", ".cc", ".h", ".hpp")):
            labels.add("area:cpp")
            if lp.startswith("cpp_tests/"):
                labels.add("tests")
        if lp.startswith("python_tests/") or lp.endswith(".py"):
            if lp.startswith("python_tests/"):
                labels.add("tests")
            if not lp.startswith(".github/"):
                labels.add("area:python")
        if lp.endswith(".i"):
            labels.add("area:swig")
        if (
            lp.startswith("sphinx_docs_build/")
            or lp.startswith("docs/")
            or lp.endswith((".rst", ".md"))
        ):
            if not lp.startswith(".github/"):
                labels.add("documentation")
        if lp in (
            "setup.py",
            "setup.cfg",
            "pyproject.toml",
            "cmakelists.txt",
        ) or lp.startswith(("formula/", "docker/", "release_tools/")):
            labels.add("area:packaging")

    # Fallback: if body clearly marks a bug report without conventional prefix
    if not labels and "steps to reproduce" in lowered_body:
        labels.add("bug")

    # Preserve existing labels from being duplicated in return value by returning sorted desired set
    _ = existing_labels
    return sorted(labels)


def resolve_release_tags(
    gh_bin: str,
    full_repo: str,
    from_tag: Optional[str],
    to_tag: Optional[str],
    stable_only: bool = False,
) -> Tuple[str, str]:
    """Resolve (from_tag, to_ref) using GitHub Releases when omitted."""
    resolved_to = to_tag or "HEAD"
    if from_tag:
        return from_tag, resolved_to

    res = run_gh(
        gh_bin,
        [
            "release",
            "list",
            "--repo",
            full_repo,
            "--limit",
            "30",
            "--json",
            "tagName,isPrerelease",
        ],
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"Failed to list releases for {full_repo}: {(res.stderr or '').strip()}"
        )
    releases = json.loads(res.stdout or "[]")
    if stable_only:
        releases = [r for r in releases if not r.get("isPrerelease", False)]
    tags = [r["tagName"] for r in releases if r.get("tagName")]
    if not tags:
        raise RuntimeError(
            f"No releases found for {full_repo}; pass --from-tag explicitly."
        )
    if to_tag and to_tag in tags:
        idx = tags.index(to_tag)
        if idx + 1 < len(tags):
            return tags[idx + 1], to_tag
        raise RuntimeError(
            f"No earlier release found before {to_tag}; pass --from-tag explicitly."
        )
    return tags[0], resolved_to


def fetch_compare_commits(
    gh_bin: str, full_repo: str, from_tag: str, to_ref: str
) -> List[Dict[str, Any]]:
    """Fetch commits between `from_tag` and `to_ref` via GitHub Compare API."""
    res = run_gh(
        gh_bin,
        ["api", f"repos/{full_repo}/compare/{from_tag}...{to_ref}"],
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"GitHub compare {from_tag}...{to_ref} failed for {full_repo}: "
            f"{(res.stderr or '').strip()}"
        )
    payload = json.loads(res.stdout or "{}")
    return payload.get("commits") or []


def fetch_item_details(
    gh_bin: str, full_repo: str, number: int
) -> Optional[Dict[str, Any]]:
    """Fetch issue or PR metadata (including PR file paths when applicable)."""
    res = run_gh(
        gh_bin,
        ["api", f"repos/{full_repo}/issues/{number}"],
    )
    if res.returncode != 0:
        return None
    data = json.loads(res.stdout or "{}")
    is_pr = "pull_request" in data
    file_paths: List[str] = []
    if is_pr:
        files_res = run_gh(
            gh_bin,
            ["api", f"repos/{full_repo}/pulls/{number}/files?per_page=100"],
        )
        if files_res.returncode == 0:
            files_data = json.loads(files_res.stdout or "[]")
            if isinstance(files_data, list):
                file_paths = [
                    f["filename"]
                    for f in files_data
                    if isinstance(f, dict) and f.get("filename")
                ]

    existing_labels = sorted(
        {
            lbl["name"]
            for lbl in (data.get("labels") or [])
            if isinstance(lbl, dict) and lbl.get("name")
        }
    )
    return {
        "number": int(data["number"]),
        "kind": "pr" if is_pr else "issue",
        "state": (data.get("state") or "").lower(),
        "title": data.get("title") or "",
        "body": data.get("body") or "",
        "url": data.get("html_url") or "",
        "existing_labels": existing_labels,
        "files": file_paths,
    }


def list_open_repo_items(gh_bin: str, full_repo: str) -> List[int]:
    """Return issue and PR numbers currently open in `full_repo`."""
    numbers: Set[int] = set()
    for subcmd in ("issue", "pr"):
        res = run_gh(
            gh_bin,
            [
                subcmd,
                "list",
                "--repo",
                full_repo,
                "--state",
                "open",
                "--limit",
                "100",
                "--json",
                "number",
            ],
        )
        if res.returncode == 0:
            for item in json.loads(res.stdout or "[]"):
                if isinstance(item, dict) and isinstance(item.get("number"), int):
                    numbers.add(item["number"])
    return sorted(numbers)


def _list_projects_graphql_fallback(gh_bin: str) -> List[Dict[str, Any]]:
    """Fallback to GraphQL viewer.projectsV2 when `gh project list` fails."""
    res = run_gh(
        gh_bin,
        [
            "api",
            "graphql",
            "-f",
            "query=query { viewer { projectsV2(first: 50) { nodes { number title closed url } } } }",
        ],
    )
    if res.returncode != 0:
        return []
    payload = json.loads(res.stdout or "{}")
    nodes = (
        payload.get("data", {}).get("viewer", {}).get("projectsV2", {}).get("nodes")
        or []
    )
    return [n for n in nodes if isinstance(n, dict)]


def discover_open_project(
    gh_bin: str,
    owner: str,
    repo_name: str,
    project_number: Optional[int],
    allow_closed: bool = False,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Resolve a GitHub Project V2, returning (project_dict, error_message)."""
    if project_number is not None:
        res = run_gh(
            gh_bin,
            [
                "project",
                "view",
                str(project_number),
                "--owner",
                owner,
                "--format",
                "json",
            ],
        )
        if res.returncode != 0:
            gql_projects = _list_projects_graphql_fallback(gh_bin)
            matched = next(
                (p for p in gql_projects if p.get("number") == project_number), None
            )
            if matched is None:
                return (
                    None,
                    (res.stderr or res.stdout or "gh project view failed").strip(),
                )
            proj = matched
        else:
            proj = json.loads(res.stdout or "{}")
        if proj.get("closed") and not allow_closed:
            return (
                None,
                f"Project #{project_number} ({proj.get('title')}) is closed (pass --allow-closed to backfill).",
            )
        return proj, ""

    res = run_gh(
        gh_bin,
        ["project", "list", "--owner", owner, "--format", "json"],
    )
    if res.returncode != 0:
        all_projects = _list_projects_graphql_fallback(gh_bin)
        if not all_projects:
            return None, (res.stderr or res.stdout or "gh project list failed").strip()
    else:
        payload = json.loads(res.stdout or "{}")
        all_projects = payload.get("projects") or []

    projects = [p for p in all_projects if allow_closed or not p.get("closed", False)]
    if not projects:
        return None, f"No open GitHub Projects found for owner '{owner}'."
    if len(projects) == 1:
        return projects[0], ""

    # Prefer an open project whose title mentions the repository name
    repo_lower = repo_name.lower()
    matching = [p for p in projects if repo_lower in (p.get("title") or "").lower()]
    if len(matching) == 1:
        return matching[0], ""

    choices = ", ".join(f"#{p.get('number')} ({p.get('title')})" for p in projects)
    return (
        None,
        f"Multiple open projects found for '{owner}' ({choices}); pass --project <number>.",
    )


def fetch_existing_project_urls(
    gh_bin: str, owner: str, project_number: int
) -> Set[str]:
    """Return the set of issue/PR URLs already present in a GitHub Project V2."""
    res = run_gh(
        gh_bin,
        [
            "project",
            "item-list",
            str(project_number),
            "--owner",
            owner,
            "--limit",
            "500",
            "--format",
            "json",
        ],
    )
    if res.returncode != 0:
        return set()
    payload = json.loads(res.stdout or "{}")
    urls: Set[str] = set()
    for item in payload.get("items") or []:
        content = item.get("content") or {}
        url = content.get("url")
        if url:
            urls.add(url)
    return urls


def ensure_repo_labels(
    gh_bin: str, full_repo: str, needed_labels: Iterable[str]
) -> None:
    """Ensure every label in `needed_labels` exists in `full_repo`."""
    res = run_gh(
        gh_bin,
        ["label", "list", "--repo", full_repo, "--limit", "200", "--json", "name"],
    )
    existing: Set[str] = set()
    if res.returncode == 0:
        existing = {
            lbl["name"].lower()
            for lbl in json.loads(res.stdout or "[]")
            if isinstance(lbl, dict) and lbl.get("name")
        }
    for name in sorted(set(needed_labels)):
        if name.lower() in existing:
            continue
        color, desc = LABEL_CATALOG.get(name, ("ededed", f"Category: {name}"))
        run_gh(
            gh_bin,
            [
                "label",
                "create",
                name,
                "--repo",
                full_repo,
                "--color",
                color,
                "--description",
                desc,
                "--force",
            ],
        )


def sync_release_items(
    gh_bin: str,
    full_repo: str,
    owner: str,
    from_tag: Optional[str] = None,
    to_tag: Optional[str] = None,
    include_open: bool = False,
    project_number: Optional[int] = None,
    label_only: bool = False,
    project_only: bool = False,
    apply: bool = False,
    stable_only: bool = False,
    allow_closed: bool = False,
) -> Dict[str, Any]:
    """Run release discovery, categorization/labeling, and project sync."""
    resolved_from, resolved_to = resolve_release_tags(
        gh_bin, full_repo, from_tag, to_tag, stable_only=stable_only
    )
    commits = fetch_compare_commits(gh_bin, full_repo, resolved_from, resolved_to)
    pr_nums, issue_nums = extract_numbers_from_commits(commits)
    all_nums: Set[int] = pr_nums | issue_nums
    if include_open:
        all_nums |= set(list_open_repo_items(gh_bin, full_repo))

    sorted_nums = sorted(all_nums)
    items: List[Dict[str, Any]] = []
    if len(sorted_nums) > 1:
        with ThreadPoolExecutor(max_workers=min(6, len(sorted_nums))) as pool:
            fetched = list(
                pool.map(
                    lambda n: fetch_item_details(gh_bin, full_repo, n), sorted_nums
                )
            )
    else:
        fetched = [fetch_item_details(gh_bin, full_repo, n) for n in sorted_nums]

    for detail in fetched:
        if detail is None:
            continue
        suggested = categorize_item(
            detail["title"],
            detail["body"],
            file_paths=detail["files"],
            existing_labels=detail["existing_labels"],
        )
        existing_lower = {lbl.lower() for lbl in detail["existing_labels"]}
        labels_to_add = [lbl for lbl in suggested if lbl.lower() not in existing_lower]
        detail["suggested_labels"] = suggested
        detail["labels_to_add"] = labels_to_add
        items.append(detail)

    # Apply labels
    if apply and not project_only:
        all_needed = {lbl for item in items for lbl in item["labels_to_add"]}
        if all_needed:
            ensure_repo_labels(gh_bin, full_repo, all_needed)
        for item in items:
            if not item["labels_to_add"]:
                item["label_action"] = "unchanged"
                continue
            # Use the REST issues/{number}/labels endpoint for both issues and PRs.
            # This avoids `gh pr edit` failures on older gh CLI versions (<= 2.46.x)
            # where GitHub removed the deprecated GraphQL `projectCards` field.
            label_args = [
                "api",
                "-X",
                "POST",
                f"repos/{full_repo}/issues/{item['number']}/labels",
            ]
            for lbl in item["labels_to_add"]:
                label_args.extend(["-f", f"labels[]={lbl}"])
            res = run_gh(gh_bin, label_args)
            item["label_action"] = "labeled" if res.returncode == 0 else "label-error"
    else:
        for item in items:
            if project_only or not item["labels_to_add"]:
                item["label_action"] = "unchanged"
            else:
                item["label_action"] = "would-label"

    # Discover and sync to open GitHub Project V2
    project_info: Optional[Dict[str, Any]] = None
    project_error = ""
    if not label_only:
        repo_short = full_repo.split("/")[-1]
        project_info, project_error = discover_open_project(
            gh_bin, owner, repo_short, project_number, allow_closed=allow_closed
        )
        if project_info is not None:
            proj_num = int(project_info["number"])
            existing_urls = fetch_existing_project_urls(gh_bin, owner, proj_num)
            for item in items:
                url = item["url"]
                if not url or url in existing_urls:
                    item["project_action"] = "already-in-project"
                    continue
                if apply:
                    res = run_gh(
                        gh_bin,
                        [
                            "project",
                            "item-add",
                            str(proj_num),
                            "--owner",
                            owner,
                            "--url",
                            url,
                        ],
                    )
                    item["project_action"] = (
                        "added" if res.returncode == 0 else "project-error"
                    )
                else:
                    item["project_action"] = "would-add"
        else:
            for item in items:
                item["project_action"] = "project-skipped"
    else:
        for item in items:
            item["project_action"] = "label-only"

    return {
        "repo": full_repo,
        "from_tag": resolved_from,
        "to_ref": resolved_to,
        "commit_count": len(commits),
        "project": (
            {
                "number": project_info.get("number"),
                "title": project_info.get("title"),
                "url": project_info.get("url"),
            }
            if project_info
            else None
        ),
        "project_error": project_error,
        "apply": apply,
        "items": items,
    }


def format_report(result: Dict[str, Any]) -> str:
    """Format a human-readable summary table."""
    lines = [
        f"Repository : {result['repo']}",
        f"Range      : {result['from_tag']}..{result['to_ref']} ({result['commit_count']} commits)",
    ]
    if result["project"]:
        p = result["project"]
        lines.append(f"Project    : #{p['number']} {p['title']} ({p.get('url') or ''})")
    elif result["project_error"]:
        lines.append(f"Project    : skipped ({result['project_error']})")
    else:
        lines.append("Project    : skipped (--label-only)")
    lines.append("")

    items = result["items"]
    if not items:
        lines.append("No issues or PRs discovered in this release range.")
        return "\n".join(lines)

    header = (
        f"{'NUM':<7} {'KIND':<6} {'LABEL_ACTION':<13} {'PROJECT_ACTION':<19} "
        f"{'ADD_LABELS':<34} {'TITLE'}"
    )
    lines.append(header)
    lines.append("-" * len(header))
    for item in items:
        add_str = ",".join(item["labels_to_add"]) or "-"
        lines.append(
            f"#{item['number']:<6} {item['kind']:<6} {item['label_action']:<13} "
            f"{item['project_action']:<19} {add_str:<34} {item['title']}"
        )
    added_cnt = sum(1 for i in items if i["project_action"] in ("added", "would-add"))
    already_cnt = sum(1 for i in items if i["project_action"] == "already-in-project")
    labeled_cnt = sum(
        1 for i in items if i["label_action"] in ("labeled", "would-label")
    )
    lines.append("")
    lines.append(
        f"Summary: {len(items)} total | {added_cnt} project-add | "
        f"{already_cnt} already-in-project | {labeled_cnt} labeled"
    )
    return "\n".join(lines)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Discover issues/PRs between releases, apply searchable labels, "
            "and add them to an open GitHub Project V2 (dry-run by default)."
        )
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="Target repository (`owner/repo` or `repo`).",
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help=f"GitHub owner/org for project lookup and unqualified --repo (default: {DEFAULT_OWNER}).",
    )
    parser.add_argument(
        "--from-tag",
        default=None,
        help="Start release tag (defaults to latest published release).",
    )
    parser.add_argument(
        "--to-tag",
        default=None,
        help="End release tag or ref (defaults to HEAD).",
    )
    parser.add_argument(
        "--include-open",
        action="store_true",
        help="Also include currently open PRs and issues in the repository.",
    )
    parser.add_argument(
        "--project",
        type=int,
        default=None,
        help="Target GitHub Project V2 number (auto-detects open project if omitted).",
    )
    parser.add_argument(
        "--label-only",
        action="store_true",
        help="Only categorize and apply labels (skip GitHub Project sync).",
    )
    parser.add_argument(
        "--project-only",
        action="store_true",
        help="Only add items to the GitHub Project (skip labeling).",
    )
    parser.add_argument(
        "--stable-only",
        action="store_true",
        help="Skip prereleases when auto-resolving --from-tag from GitHub Releases.",
    )
    parser.add_argument(
        "--allow-closed",
        action="store_true",
        help="Allow backfilling items into a closed GitHub Project V2.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply labels and add items to the project (default is dry-run).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        full_repo = normalize_repo(args.owner, args.repo)
        from_tag = validate_tag(args.from_tag)
        to_tag = validate_tag(args.to_tag)
        if args.project is not None and args.project <= 0:
            raise ValueError(f"Project number must be positive: {args.project!r}")
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    gh_bin = find_gh()
    owner = full_repo.split("/")[0]

    result = sync_release_items(
        gh_bin=gh_bin,
        full_repo=full_repo,
        owner=owner,
        from_tag=from_tag,
        to_tag=to_tag,
        include_open=args.include_open,
        project_number=args.project,
        label_only=args.label_only,
        project_only=args.project_only,
        apply=args.apply,
        stable_only=args.stable_only,
        allow_closed=args.allow_closed,
    )

    if args.json_output:
        print(json.dumps(result, indent=2))
    else:
        print(format_report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
