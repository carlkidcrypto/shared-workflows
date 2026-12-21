#!/usr/bin/env python3
"""Cross-reference open issues against merged & open PRs since the previous release tag.

Categorizes open non-PR issues for release-prep triage:
- EXCLUDED: Explicitly protected via `--exclude <num>`.
- AW_429: GitHub Agentic Workflow (gh-aw) Copilot HTTP 429 rate-limit failure issues.
- RESOLVED: Referenced by at least one merged PR since `--from-tag` with no open follow-up PR.
- PARTIAL: Referenced by both merged and open PRs, or only by an open PR (defer/in-flight candidate).
- UNTOUCHED: No merged or open PR references the issue since `--from-tag`.

Strictly read-only: never closes, edits, or comments on issues.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

DEFAULT_OWNER = "carlkidcrypto"
REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
TAG_RE = re.compile(r"^[A-Za-z0-9._+\-/]+$")
PRERELEASE_RE = re.compile(r"(a\d+|b\d+|rc\d+|-alpha|-beta|-rc)", re.IGNORECASE)
ISSUE_REF_RE = re.compile(r"(?:^|[^A-Za-z0-9_])#(\d+)\b")
PARTIAL_HINT_RE = re.compile(
    r"\b(partial|part\s+\d+|phase\s+\d+|follow-?up|wip)\b", re.IGNORECASE
)
AW_429_RE = re.compile(
    r"(hit engine rate limit \(HTTP 429\)|engine_rate_limit_429|"
    r"Engine HTTP error codes:\s*429|ai_credits_rate_limit_error)",
    re.IGNORECASE,
)
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
UNSAFE_FLAGS = frozenset({"--upload-pack", "--receive-pack", "--exec"})
ALLOWED_PR_STATES = frozenset({"merged", "open"})


def find_gh() -> str:
    """Locate the GitHub CLI binary."""
    for candidate in (
        os.environ.get("GH_BIN"),
        str(Path.home() / ".local" / "bin" / "gh"),
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
        "/usr/bin/gh",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise FileNotFoundError("GitHub CLI (`gh`) not found in PATH or standard locations")


def validate_repo(repo: str, owner: str = DEFAULT_OWNER) -> str:
    """Normalize and validate `repo` or `owner/repo`."""
    candidate = repo.strip()
    if "/" not in candidate:
        candidate = f"{owner}/{candidate}"
    if not REPO_RE.match(candidate) or ".." in candidate:
        raise ValueError(f"Invalid repository identifier: {repo!r}")
    return candidate


def validate_tag(tag: str) -> str:
    """Validate git tag name."""
    candidate = tag.strip()
    if not TAG_RE.match(candidate) or ".." in candidate or candidate.startswith("-"):
        raise ValueError(f"Invalid tag: {tag!r}")
    return candidate


def run_gh(gh_bin: str, args: List[str]) -> subprocess.CompletedProcess[str]:
    """Run a `gh` command safely without a shell."""
    if not gh_bin or CONTROL_CHARS_RE.search(gh_bin):
        raise ValueError(f"Invalid gh binary path: {gh_bin!r}")
    for arg in args:
        if CONTROL_CHARS_RE.search(arg):
            raise ValueError(f"Unsafe gh argument: {arg!r}")
        if arg.split("=", 1)[0] in UNSAFE_FLAGS:
            raise ValueError(f"Disallowed gh flag: {arg!r}")
    return subprocess.run([gh_bin, *args], text=True, capture_output=True, shell=False)


def resolve_previous_tag(
    gh_bin: str, full_repo: str, stable_only: bool = False
) -> Optional[str]:
    """Resolve the latest tag (or latest stable tag) from GitHub."""
    res = run_gh(gh_bin, ["api", f"repos/{full_repo}/tags?per_page=50"])
    if res.returncode != 0 or not res.stdout.strip():
        return None
    tags = json.loads(res.stdout)
    for item in tags:
        name = item.get("name", "")
        if not name:
            continue
        if stable_only and PRERELEASE_RE.search(name):
            continue
        return name
    return None


def get_tag_date(gh_bin: str, full_repo: str, tag: str) -> Optional[str]:
    """Return ISO-8601 committer date for a git tag."""
    safe_tag = validate_tag(tag)
    res = run_gh(
        gh_bin,
        [
            "api",
            f"repos/{full_repo}/commits/{safe_tag}",
            "--jq",
            ".commit.committer.date",
        ],
    )
    if res.returncode != 0:
        return None
    date_str = res.stdout.strip()
    return date_str or None


def fetch_open_issues(gh_bin: str, full_repo: str) -> List[Dict[str, Any]]:
    """Fetch all open non-PR issues in `full_repo`."""
    res = run_gh(
        gh_bin,
        [
            "issue",
            "list",
            "--repo",
            full_repo,
            "--state",
            "open",
            "--limit",
            "300",
            "--json",
            "number,title,body,author,labels,url,createdAt",
        ],
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    return json.loads(res.stdout)


def fetch_prs(
    gh_bin: str, full_repo: str, state: str, limit: int = 200
) -> List[Dict[str, Any]]:
    """Fetch pull requests (`merged` or `open`) for cross-referencing."""
    safe_repo = validate_repo(full_repo)
    if state not in ALLOWED_PR_STATES:
        raise ValueError(f"Invalid PR state: {state!r}")
    safe_limit = max(1, min(int(limit), 300))
    res = run_gh(
        gh_bin,
        [
            "pr",
            "list",
            "--repo",
            safe_repo,
            "--state",
            state,
            "--limit",
            str(safe_limit),
            "--json",
            "number,title,body,mergedAt,url,state",
        ],
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    return json.loads(res.stdout)


def extract_referenced_issues(pr: Dict[str, Any]) -> Set[int]:
    """Extract all `#<num>` issue numbers referenced in a PR title or body."""
    text = f"{pr.get('title') or ''}\n{pr.get('body') or ''}"
    return {int(m.group(1)) for m in ISSUE_REF_RE.finditer(text)}


def is_aw_429_issue(issue: Dict[str, Any]) -> bool:
    """Return True if an open issue is a gh-aw Copilot HTTP 429 rate-limit failure."""
    title = issue.get("title") or ""
    body = issue.get("body") or ""
    if "[aw] Detection Runs" in title or "[aw] No-Op Runs" in title:
        return False
    return bool(AW_429_RE.search(f"{title}\n{body}"))


def triage_issues(
    issues: List[Dict[str, Any]],
    merged_prs: List[Dict[str, Any]],
    open_prs: List[Dict[str, Any]],
    since_date: Optional[str] = None,
    excluded: Optional[Set[int]] = None,
) -> Dict[str, Any]:
    """Categorize open issues against merged & open PRs."""
    excluded_set = excluded or set()

    filtered_merged = [
        pr
        for pr in merged_prs
        if not since_date or (pr.get("mergedAt") or "") >= since_date
    ]

    merged_map: Dict[int, List[Dict[str, Any]]] = {}
    for pr in filtered_merged:
        for num in extract_referenced_issues(pr):
            merged_map.setdefault(num, []).append(pr)

    open_map: Dict[int, List[Dict[str, Any]]] = {}
    for pr in open_prs:
        for num in extract_referenced_issues(pr):
            open_map.setdefault(num, []).append(pr)

    categories: Dict[str, List[Dict[str, Any]]] = {
        "RESOLVED": [],
        "PARTIAL": [],
        "AW_429": [],
        "UNTOUCHED": [],
        "EXCLUDED": [],
    }

    for issue in issues:
        num = int(issue["number"])
        linked_merged = merged_map.get(num, [])
        linked_open = open_map.get(num, [])
        entry = {
            "number": num,
            "title": issue.get("title", ""),
            "url": issue.get("url", ""),
            "merged_prs": [
                {"number": p["number"], "title": p.get("title", "")}
                for p in linked_merged
            ],
            "open_prs": [
                {"number": p["number"], "title": p.get("title", "")}
                for p in linked_open
            ],
        }

        if num in excluded_set:
            categories["EXCLUDED"].append(entry)
        elif is_aw_429_issue(issue):
            categories["AW_429"].append(entry)
        elif linked_merged and not linked_open:
            has_partial_hint = any(
                PARTIAL_HINT_RE.search(p.get("title") or "") for p in linked_merged
            )
            bucket = "PARTIAL" if has_partial_hint else "RESOLVED"
            categories[bucket].append(entry)
        elif linked_merged or linked_open:
            categories["PARTIAL"].append(entry)
        else:
            categories["UNTOUCHED"].append(entry)

    return {
        "counts": {k: len(v) for k, v in categories.items()},
        "categories": categories,
    }


def format_report(
    full_repo: str,
    from_tag: Optional[str],
    since_date: Optional[str],
    result: Dict[str, Any],
) -> str:
    """Format triage output for human reading."""
    counts = result["counts"]
    tag_note = f"{from_tag} ({since_date})" if from_tag else "all time"
    lines = [
        f"=== Release Issue Triage: {full_repo} (since {tag_note}) ===",
        (
            f"Summary: RESOLVED={counts['RESOLVED']} | PARTIAL={counts['PARTIAL']} | "
            f"AW_429={counts['AW_429']} | UNTOUCHED={counts['UNTOUCHED']} | "
            f"EXCLUDED={counts['EXCLUDED']}"
        ),
    ]
    for bucket in ("RESOLVED", "PARTIAL", "AW_429", "EXCLUDED", "UNTOUCHED"):
        items = result["categories"][bucket]
        if not items:
            continue
        lines.append(f"\n{bucket} ({len(items)}):")
        for item in items:
            pr_parts: List[str] = []
            if item["merged_prs"]:
                pr_parts.append(
                    "merged=" + ",".join(f"#{p['number']}" for p in item["merged_prs"])
                )
            if item["open_prs"]:
                pr_parts.append(
                    "open=" + ",".join(f"#{p['number']}" for p in item["open_prs"])
                )
            suffix = f" [{' | '.join(pr_parts)}]" if pr_parts else ""
            lines.append(f"  - #{item['number']}: {item['title']}{suffix}")
    return "\n".join(lines)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Triage open issues against merged & open PRs since the previous release tag."
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="Repository name or owner/repo.",
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help=f"Default GitHub owner when --repo omits owner (default: {DEFAULT_OWNER}).",
    )
    parser.add_argument(
        "--from-tag",
        help="Baseline release tag (auto-resolved to latest tag if omitted).",
    )
    parser.add_argument(
        "--stable-only",
        action="store_true",
        help="Skip prerelease tags (aN/bN/rcN) when auto-resolving --from-tag.",
    )
    parser.add_argument(
        "--exclude",
        type=int,
        action="append",
        default=[],
        help="Issue number to protect/exclude from closing (repeatable).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    try:
        full_repo = validate_repo(args.repo, args.owner)
        from_tag = validate_tag(args.from_tag) if args.from_tag else None
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    gh_bin = find_gh()
    if not from_tag:
        from_tag = resolve_previous_tag(gh_bin, full_repo, stable_only=args.stable_only)
    since_date = get_tag_date(gh_bin, full_repo, from_tag) if from_tag else None

    issues = fetch_open_issues(gh_bin, full_repo)
    merged_prs = fetch_prs(gh_bin, full_repo, state="merged")
    open_prs = fetch_prs(gh_bin, full_repo, state="open")

    triage = triage_issues(
        issues=issues,
        merged_prs=merged_prs,
        open_prs=open_prs,
        since_date=since_date,
        excluded=set(args.exclude),
    )

    payload = {
        "repo": full_repo,
        "from_tag": from_tag,
        "since_date": since_date,
        **triage,
    }
    if args.json_output:
        print(json.dumps(payload, indent=2))
    else:
        print(format_report(full_repo, from_tag, since_date, triage))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
