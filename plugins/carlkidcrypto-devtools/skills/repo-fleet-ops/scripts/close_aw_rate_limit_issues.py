#!/usr/bin/env python3
"""Close open GitHub Agentic Workflows (gh-aw) Copilot HTTP 429 rate-limit issues.

Scans open issues across carlkidcrypto repositories for genuine `gh-aw` Copilot
HTTP 429 rate-limit / credit-exhaustion failure issues, optionally verifies the
associated GitHub Actions failed logs, and closes them as `not_planned` with an
explanatory comment when `--apply` is passed (dry-run by default).
"""

import argparse
import json
import re
import shutil
import subprocess
from typing import Any, Dict, List, Optional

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
DEFAULT_COMMENT = (
    "Closing because Copilot credits / engine rate limit (HTTP 429) were "
    "exhausted. Will re-run once credits reset."
)
DEFAULT_STARTUP_COMMENT = (
    "Closing because this gh-aw run hit a transient agent startup/download "
    "network failure before agent execution started (verified in run logs). "
    "Will re-run on the next scheduled trigger."
)

ALLOWED_AUTHORS = {"app/github-actions", "github-actions[bot]"}
EXCLUDED_TITLE_MARKERS = (
    "[aw] detection runs",
    "[aw] no-op runs",
    "activation failed",
)
RUN_ID_RE = re.compile(r"https://github\.com/[^/\s]+/[^/\s]+/actions/runs/(\d+)")


def _has_engine_http_429(text: str) -> bool:
    """Return True if any line reports HTTP 429 in Engine HTTP error codes."""
    for line in (text or "").splitlines():
        low = line.lower()
        idx = low.find("engine http error codes:")
        if idx != -1:
            codes_part = low[idx + len("engine http error codes:") :]
            tokens = [
                tok.strip(" ,;[]()") for tok in codes_part.replace(",", " ").split()
            ]
            if "429" in tokens:
                return True
    return False


LOG_429_MARKERS = (
    "ai_credits_rate_limit_error",
    "errorcodes=[429]",
    'errortypes=["rate_limit"]',
    "429 too many requests",
    "quota_exceeded",
    "quota exceeded",
)
TRANSIENT_STARTUP_LOG_MARKERS = (
    "curl: (28)",
    "connection timed out",
    "curl: (56)",
    "curl: (7)",
    "curl: (35)",
    "tls handshake timeout",
    "http/2 502",
    "http/2 503",
    "http/2 504",
    "502 bad gateway",
    "503 service unavailable",
    "504 gateway timeout",
    "could not resolve host",
    "temporary failure in name resolution",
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


_SAFE_ARG_RE = re.compile(r"^[\x20-\x7e\t\n\r]*$")
_ALLOWED_FLAGS = frozenset(
    {
        "-R",
        "--comment",
        "--json",
        "--limit",
        "--log-failed",
        "--reason",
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


def resolve_repos(owner: str, repos: Optional[List[str]]) -> List[str]:
    """Resolve CLI repo arguments into `owner/repo` strings."""
    targets = repos if repos else DEFAULT_REPOS
    validated = []
    for r in targets:
        slug = r if "/" in r else f"{owner}/{r}"
        if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", slug):
            raise ValueError(f"Invalid repository slug: {slug!r}")
        validated.append(slug)
    return validated


def is_excluded_aw_issue(title: str) -> bool:
    """Return True if the issue title is an excluded gh-aw summary/activation issue."""
    lowered = title.lower()
    return any(marker in lowered for marker in EXCLUDED_TITLE_MARKERS)


def is_aw_actor(issue: Dict[str, Any]) -> bool:
    """Return True if the issue was opened by GitHub Actions or has agentic-workflows label."""
    author_login = ((issue.get("author") or {}).get("login") or "").lower()
    if author_login in ALLOWED_AUTHORS:
        return True
    labels = issue.get("labels") or []
    label_names = {
        (lbl.get("name") or "").lower() for lbl in labels if isinstance(lbl, dict)
    }
    return "agentic-workflows" in label_names


def is_copilot_429_issue(issue: Dict[str, Any]) -> bool:
    """Return True only for genuine gh-aw Copilot HTTP 429 rate-limit failure issues."""
    title = issue.get("title") or ""
    body = issue.get("body") or ""
    if is_excluded_aw_issue(title):
        return False
    if not is_aw_actor(issue):
        return False
    if "hit engine rate limit (http 429)" in title.lower():
        return True
    lowered_body = body.lower()
    if (
        "engine_rate_limit_429" in lowered_body
        and "engine: copilot" in lowered_body
        and "gh-aw-failure-issue: true" in lowered_body
    ):
        return True
    # Newer gh-aw failure format: "[aw] <Workflow>: had a request rejected"
    # (often paired with "<!-- gh-aw-threat-engine-error -->" and
    # "Failure classification: request_rejection" / "failure_cause: request_rejection")
    # with "Engine HTTP error codes: 429" (Last engine error type: unknown).
    return _has_engine_http_429(body) and (
        "had a request rejected" in title.lower()
        or "failure_cause: request_rejection" in lowered_body
        or "failure classification: request_rejection" in lowered_body
        or "gh-aw-failure-issue: true" in lowered_body
        or "gh-aw-workflow-id:" in lowered_body
    )


def is_transient_startup_issue(issue: Dict[str, Any]) -> bool:
    """Return True if the issue is a gh-aw `agent_startup_failure` candidate.

    Always requires log verification against `TRANSIENT_STARTUP_LOG_MARKERS`
    before closure so genuine workflow/config errors are never auto-closed.
    """
    title = issue.get("title") or ""
    body = issue.get("body") or ""
    if is_excluded_aw_issue(title):
        return False
    if not is_aw_actor(issue):
        return False
    lowered_title = title.lower()
    lowered_body = body.lower()
    is_startup = (
        "failed before agent execution started" in lowered_title
        or "failure_cause: agent_startup_failure" in lowered_body
        or "failure classification: agent_startup_failure" in lowered_body
    )
    has_aw_marker = (
        "gh-aw-failure-issue: true" in lowered_body
        or "gh-aw-workflow-id:" in lowered_body
    )
    return is_startup and has_aw_marker


def verify_run_logs_transient_startup(gh_bin: str, full_repo: str, run_id: str) -> bool:
    """Return True if failed run logs confirm a transient network/download startup error."""
    res = run_gh(
        gh_bin,
        ["run", "view", run_id, "--repo", full_repo, "--log-failed"],
    )
    if res.returncode != 0:
        return False
    combined = f"{res.stdout or ''}\n{res.stderr or ''}".lower()
    return any(marker in combined for marker in TRANSIENT_STARTUP_LOG_MARKERS)


def extract_run_id(body: str) -> Optional[str]:
    """Extract the GitHub Actions run ID from an issue body, if present."""
    match = RUN_ID_RE.search(body or "")
    return match.group(1) if match else None


def has_structured_429_metadata(body: str) -> bool:
    """Return True if the gh-aw issue body carries verified HTTP 429 runtime evidence."""
    lowered = (body or "").lower()
    return _has_engine_http_429(body or "") and (
        "gh-aw-failure-issue: true" in lowered
        or "gh-aw-workflow-id:" in lowered
        or "failure_cause: request_rejection" in lowered
        or "engine_rate_limit_429" in lowered
    )


def verify_run_logs_429(gh_bin: str, full_repo: str, run_id: str) -> bool:
    """Return True if `gh run view --log-failed` confirms a Copilot 429 rate limit."""
    res = run_gh(
        gh_bin,
        ["run", "view", run_id, "--repo", full_repo, "--log-failed"],
    )
    if res.returncode != 0:
        return False
    combined = f"{res.stdout or ''}\n{res.stderr or ''}".lower()
    return any(marker in combined for marker in LOG_429_MARKERS)


def list_open_issues(gh_bin: str, full_repo: str, limit: int) -> List[Dict[str, Any]]:
    """Fetch open issues for a single `owner/repo` via `gh issue list`."""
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
            str(limit),
            "--json",
            "number,title,body,author,labels,url",
        ],
    )
    if res.returncode != 0:
        return []
    return json.loads(res.stdout or "[]")


def close_issue(
    gh_bin: str, full_repo: str, number: int, comment: str
) -> subprocess.CompletedProcess[str]:
    """Close an issue as `not_planned` with an explanatory comment."""
    return run_gh(
        gh_bin,
        [
            "issue",
            "close",
            str(number),
            "--repo",
            full_repo,
            "--reason",
            "not planned",
            "--comment",
            comment,
        ],
    )


def process_repo(
    gh_bin: str,
    full_repo: str,
    limit: int,
    verify_logs: bool,
    apply: bool,
    comment: str,
) -> List[Dict[str, Any]]:
    """Scan a repository for matching 429 issues and optionally close them."""
    issues = list_open_issues(gh_bin, full_repo, limit)
    results: List[Dict[str, Any]] = []
    for issue in issues:
        is_429 = is_copilot_429_issue(issue)
        is_startup = (not is_429) and is_transient_startup_issue(issue)
        if not is_429 and not is_startup:
            continue
        number = issue.get("number")
        title = issue.get("title") or ""
        body = issue.get("body") or ""
        run_id = extract_run_id(body)
        verified: Optional[bool] = None
        verification_source = ""
        close_comment = comment if is_429 else DEFAULT_STARTUP_COMMENT
        if is_startup:
            # Always verify transient startup failures in run logs to avoid closing config bugs.
            if run_id and verify_run_logs_transient_startup(gh_bin, full_repo, run_id):
                verified = True
                verification_source = "logs-transient-startup"
            else:
                verified = False
        elif verify_logs:
            if run_id and verify_run_logs_429(gh_bin, full_repo, run_id):
                verified = True
                verification_source = "logs"
            elif has_structured_429_metadata(body):
                verified = True
                verification_source = "issue-metadata"
            else:
                verified = False

        require_verified = verify_logs or is_startup
        should_close = apply and (not require_verified or bool(verified))
        action = "would-close"
        error = ""
        if require_verified and not verified:
            action = "skipped-unverified"
        elif should_close:
            res = close_issue(gh_bin, full_repo, int(number), close_comment)
            if res.returncode == 0:
                action = "closed"
            else:
                action = "error"
                error = (res.stderr or "").strip()

        results.append(
            {
                "repo": full_repo,
                "number": number,
                "title": title,
                "url": issue.get("url") or "",
                "run_id": run_id,
                "log_verified": verified,
                "verification_source": verification_source,
                "action": action,
                "error": error,
            }
        )
    return results


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description=(
            "Close open gh-aw Copilot HTTP 429 rate-limit failure issues "
            "(dry-run by default)."
        )
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help=f"GitHub owner/org when --repo omits owner (default: {DEFAULT_OWNER}).",
    )
    parser.add_argument(
        "--repo",
        "-r",
        action="append",
        dest="repos",
        help="Repository to scan (`owner/repo` or `repo`, repeatable).",
    )
    parser.add_argument(
        "--all-repos",
        action="store_true",
        help="Scan all DEFAULT_REPOS (default when --repo is omitted).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum open issues to fetch per repository (default: 100).",
    )
    parser.add_argument(
        "--verify-logs",
        action="store_true",
        help="Verify failed Actions logs contain Copilot 429 markers before closing.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually comment and close matching issues (default is dry-run).",
    )
    parser.add_argument(
        "--comment",
        default=DEFAULT_COMMENT,
        help="Comment posted when closing each matching issue.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON instead of a formatted table.",
    )
    return parser.parse_args(argv)


def format_table(rows: List[Dict[str, Any]]) -> str:
    """Format matched issue records as an aligned text table."""
    if not rows:
        return "No matching gh-aw Copilot HTTP 429 issues found."
    header = f"{'REPO':<34} {'ISSUE':<7} {'RUN_ID':<12} {'ACTION':<19} {'TITLE'}"
    lines = [header, "-" * len(header)]
    for row in rows:
        run_id = row["run_id"] or "-"
        lines.append(
            f"{row['repo']:<34} #{row['number']:<6} {run_id:<12} "
            f"{row['action']:<19} {row['title']}"
        )
        if row["error"]:
            lines.append(f"  error: {row['error']}")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    gh_bin = find_gh()
    repos = resolve_repos(args.owner, None if args.all_repos else args.repos)

    all_rows: List[Dict[str, Any]] = []
    for full_repo in repos:
        all_rows.extend(
            process_repo(
                gh_bin=gh_bin,
                full_repo=full_repo,
                limit=args.limit,
                verify_logs=args.verify_logs,
                apply=args.apply,
                comment=args.comment,
            )
        )

    if args.json_output:
        print(json.dumps(all_rows, indent=2))
    else:
        print(format_table(all_rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
