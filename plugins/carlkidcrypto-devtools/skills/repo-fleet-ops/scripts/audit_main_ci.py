#!/usr/bin/env python3
"""Audit default-branch CI runs across carlkidcrypto repositories.

Classifies non-success workflow runs into:
- COPILOT_429: GitHub Agentic Workflow (gh-aw) Copilot HTTP 429 rate-limit / quota failures.
- INFRA_CANCELLED: Runner infrastructure cancellations (`conclusion == "cancelled"` with
  `runner_id == 0`/None or zero steps), with optional `--rerun-infra`.
- REAL_FAILURE: Genuine build/test/lint failures with failing job/step names and
  cleaned error log snippets fetched via `gh api --allow-escape-sequences`.

Read-only unless `--rerun-infra` is explicitly passed (and `--dry-run` is not set).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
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

NON_SUCCESS_CONCLUSIONS = {
    "failure",
    "cancelled",
    "timed_out",
    "startup_failure",
    "action_required",
}

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")
UNSAFE_FLAGS = frozenset({"--upload-pack", "--receive-pack", "--exec"})
RATE_LIMIT_RE = re.compile(
    r"(ai_credits_rate_limit_error|errorCodes=\[429\]|errorTypes=\[\"rate_limit\"\]|"
    r"engine_rate_limit_429|HTTP\s+429|hit engine rate limit)",
    re.IGNORECASE,
)
POST_CLEANUP_RE = re.compile(
    r"(##\[group\]Post\s|Post job cleanup|Post Checkout|Post Set up|Cleaning up orphan processes)",
    re.IGNORECASE,
)


def find_gh() -> str:
    """Locate the GitHub CLI binary, preferring ~/.local/bin/gh (WSL2) and PATH."""
    candidates = (
        os.environ.get("GH_BIN"),
        str(Path.home() / ".local" / "bin" / "gh"),
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
        "/usr/bin/gh",
    )
    for candidate in candidates:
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


def validate_branch(branch: str) -> str:
    """Validate git branch name."""
    candidate = branch.strip()
    if not BRANCH_RE.match(candidate) or ".." in candidate or candidate.startswith("-"):
        raise ValueError(f"Invalid branch name: {branch!r}")
    return candidate


def run_gh(gh_bin: str, args: List[str]) -> subprocess.CompletedProcess[str]:
    """Execute a `gh` command safely without a shell."""
    if not gh_bin or CONTROL_CHARS_RE.search(gh_bin):
        raise ValueError(f"Invalid gh binary path: {gh_bin!r}")
    for arg in args:
        if CONTROL_CHARS_RE.search(arg):
            raise ValueError(f"Unsafe gh argument: {arg!r}")
        if arg.split("=", 1)[0] in UNSAFE_FLAGS:
            raise ValueError(f"Disallowed gh flag: {arg!r}")
    return subprocess.run([gh_bin, *args], text=True, capture_output=True, shell=False)


def strip_post_job_noise(raw_log: str, max_lines: int = 20) -> List[str]:
    """Strip ANSI escape sequences and Post-job cleanup noise, returning tail lines."""
    cleaned: List[str] = []
    for raw_line in raw_log.splitlines():
        line = ANSI_RE.sub("", raw_line).rstrip()
        if POST_CLEANUP_RE.search(line):
            break
        if line:
            cleaned.append(line)
    if max_lines <= 0:
        return []
    return cleaned[-max_lines:]


def is_infra_cancelled_job(job: Dict[str, Any]) -> bool:
    """Return True if a job looks like a GitHub Actions runner infrastructure drop."""
    if job.get("conclusion") != "cancelled":
        return False
    steps = job.get("steps") or []
    runner_id = job.get("runner_id")
    return len(steps) == 0 or runner_id in (None, 0)


def fetch_branch_runs(
    gh_bin: str,
    full_repo: str,
    branch: str,
    limit: int,
    include_release_events: bool = False,
) -> List[Dict[str, Any]]:
    """Fetch recent workflow runs for `branch` (and optionally `release` events)."""
    safe_repo = validate_repo(full_repo)
    safe_branch = validate_branch(branch)
    safe_limit = max(1, min(int(limit), 100))
    args = [
        "api",
        f"repos/{safe_repo}/actions/runs?branch={safe_branch}&per_page={safe_limit}",
    ]
    res = run_gh(gh_bin, args)
    runs: List[Dict[str, Any]] = []
    if res.returncode == 0 and res.stdout.strip():
        runs.extend(json.loads(res.stdout).get("workflow_runs", []))

    if include_release_events:
        rel_res = run_gh(
            gh_bin,
            [
                "api",
                f"repos/{safe_repo}/actions/runs?event=release&per_page={safe_limit}",
            ],
        )
        if rel_res.returncode == 0 and rel_res.stdout.strip():
            seen_ids = {r.get("id") for r in runs}
            for run in json.loads(rel_res.stdout).get("workflow_runs", []):
                if run.get("id") not in seen_ids:
                    runs.append(run)
    return runs


def select_target_runs(
    runs: List[Dict[str, Any]], all_runs: bool = False
) -> List[Dict[str, Any]]:
    """Select either all non-success runs or only workflows whose latest completed run failed."""
    completed = [r for r in runs if r.get("status") == "completed"]
    if all_runs:
        return [r for r in completed if r.get("conclusion") in NON_SUCCESS_CONCLUSIONS]

    latest_by_workflow: Dict[str, Dict[str, Any]] = {}
    for run in completed:
        wf_key = str(run.get("workflow_id") or run.get("name") or run.get("id"))
        if wf_key not in latest_by_workflow:
            latest_by_workflow[wf_key] = run
    return [
        r
        for r in latest_by_workflow.values()
        if r.get("conclusion") in NON_SUCCESS_CONCLUSIONS
    ]


def fetch_run_jobs(gh_bin: str, full_repo: str, run_id: int) -> List[Dict[str, Any]]:
    """Fetch jobs for a workflow run."""
    res = run_gh(
        gh_bin,
        ["api", f"repos/{full_repo}/actions/runs/{run_id}/jobs?per_page=100"],
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    return json.loads(res.stdout).get("jobs", [])


def fetch_job_log_raw(gh_bin: str, full_repo: str, job_id: int) -> str:
    """Fetch raw Actions job logs using --allow-escape-sequences (gh v2.102+ safe)."""
    res = run_gh(
        gh_bin,
        [
            "api",
            "--allow-escape-sequences",
            f"repos/{full_repo}/actions/jobs/{job_id}/logs",
        ],
    )
    if res.returncode != 0:
        return ""
    return res.stdout


def classify_run(
    gh_bin: str,
    full_repo: str,
    run: Dict[str, Any],
    max_log_lines: int = 20,
    rerun_infra: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Inspect a non-success workflow run and classify its failure category."""
    run_id = run["id"]
    jobs = fetch_run_jobs(gh_bin, full_repo, run_id)

    infra_jobs = [j for j in jobs if is_infra_cancelled_job(j)]
    failed_jobs = [
        j
        for j in jobs
        if j.get("conclusion") in NON_SUCCESS_CONCLUSIONS
        and not is_infra_cancelled_job(j)
    ]

    category = "REAL_FAILURE"
    log_tail: List[str] = []
    failing_job_summaries: List[Dict[str, Any]] = []
    raw_combined_logs = ""

    for job in failed_jobs:
        failed_steps = [
            s.get("name")
            for s in (job.get("steps") or [])
            if s.get("conclusion") in NON_SUCCESS_CONCLUSIONS
        ]
        failing_job_summaries.append(
            {
                "id": job.get("id"),
                "name": job.get("name"),
                "conclusion": job.get("conclusion"),
                "failed_steps": failed_steps,
            }
        )

    if infra_jobs and not failed_jobs:
        category = "INFRA_CANCELLED"
    elif failed_jobs:
        first_job_id = failed_jobs[0].get("id")
        if first_job_id is not None:
            raw_combined_logs = fetch_job_log_raw(gh_bin, full_repo, first_job_id)
            if RATE_LIMIT_RE.search(raw_combined_logs):
                category = "COPILOT_429"
            log_tail = strip_post_job_noise(raw_combined_logs, max_lines=max_log_lines)

    rerun_status = "not_requested"
    if category == "INFRA_CANCELLED" and rerun_infra:
        if dry_run:
            rerun_status = "dry_run"
        else:
            rerun_res = run_gh(
                gh_bin,
                [
                    "api",
                    f"repos/{full_repo}/actions/runs/{run_id}/rerun-failed-jobs",
                    "-X",
                    "POST",
                ],
            )
            rerun_status = (
                "rerun_triggered" if rerun_res.returncode == 0 else "rerun_failed"
            )

    return {
        "repo": full_repo,
        "run_id": run_id,
        "workflow_name": run.get("name"),
        "event": run.get("event"),
        "head_branch": run.get("head_branch"),
        "conclusion": run.get("conclusion"),
        "html_url": run.get("html_url"),
        "category": category,
        "infra_job_count": len(infra_jobs),
        "failed_jobs": failing_job_summaries,
        "rerun_status": rerun_status,
        "log_tail": log_tail,
    }


def audit_repos(
    gh_bin: str,
    repos: List[str],
    branch: str = "main",
    limit: int = 15,
    all_runs: bool = False,
    include_release_events: bool = False,
    max_log_lines: int = 20,
    rerun_infra: bool = False,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Audit default-branch CI across all target repositories."""
    findings: List[Dict[str, Any]] = []
    counts = {"COPILOT_429": 0, "INFRA_CANCELLED": 0, "REAL_FAILURE": 0}

    for full_repo in repos:
        runs = fetch_branch_runs(
            gh_bin,
            full_repo,
            branch=branch,
            limit=limit,
            include_release_events=include_release_events,
        )
        targets = select_target_runs(runs, all_runs=all_runs)
        for run in targets:
            item = classify_run(
                gh_bin,
                full_repo,
                run,
                max_log_lines=max_log_lines,
                rerun_infra=rerun_infra,
                dry_run=dry_run,
            )
            counts[item["category"]] = counts.get(item["category"], 0) + 1
            findings.append(item)

    return {
        "branch": branch,
        "repos_checked": repos,
        "summary": counts,
        "findings": findings,
    }


def format_report(data: Dict[str, Any]) -> str:
    """Format audit results as a concise human-readable report."""
    summary = data["summary"]
    lines = [
        f"=== Main CI Audit (branch={data['branch']}, repos={len(data['repos_checked'])}) ===",
        (
            f"Summary: REAL_FAILURE={summary.get('REAL_FAILURE', 0)} | "
            f"INFRA_CANCELLED={summary.get('INFRA_CANCELLED', 0)} | "
            f"COPILOT_429={summary.get('COPILOT_429', 0)}"
        ),
    ]
    findings = data["findings"]
    if not findings:
        lines.append("All checked workflows on default branch are green.")
        return "\n".join(lines)

    for item in findings:
        lines.append(
            f"\n[{item['category']}] {item['repo']} — {item['workflow_name']} "
            f"(run #{item['run_id']}, {item['conclusion']}, event={item['event']})"
        )
        if item.get("html_url"):
            lines.append(f"  URL: {item['html_url']}")
        if item["category"] == "INFRA_CANCELLED":
            lines.append(
                f"  Infra-cancelled jobs: {item['infra_job_count']} "
                f"(rerun={item['rerun_status']})"
            )
        for job in item.get("failed_jobs", []):
            steps = ", ".join(job.get("failed_steps") or []) or "(unknown step)"
            lines.append(f"  Failed job: {job['name']} (id={job['id']}, steps={steps})")
        if item.get("log_tail"):
            lines.append("  Log tail:")
            for log_line in item["log_tail"]:
                lines.append(f"    {log_line}")
    return "\n".join(lines)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Audit default-branch CI runs across carlkidcrypto repositories."
    )
    parser.add_argument(
        "--owner",
        default=DEFAULT_OWNER,
        help=f"GitHub owner/org (default: {DEFAULT_OWNER}).",
    )
    parser.add_argument(
        "--repo",
        action="append",
        dest="repos",
        help="Target repo name or owner/repo (repeatable; defaults to all 8 fleet repos).",
    )
    parser.add_argument(
        "--branch",
        default="main",
        help="Default branch to audit (default: main).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=15,
        help="Recent runs to inspect per repo (default: 15).",
    )
    parser.add_argument(
        "--all-runs",
        action="store_true",
        help="Inspect every non-success run in the window instead of only latest per workflow.",
    )
    parser.add_argument(
        "--include-release-events",
        action="store_true",
        help="Also audit recent `release`-event workflow runs.",
    )
    parser.add_argument(
        "--rerun-infra",
        action="store_true",
        help="Trigger rerun-failed-jobs for INFRA_CANCELLED runs.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview reruns without posting to the GitHub API.",
    )
    parser.add_argument(
        "--max-log-lines",
        type=int,
        default=20,
        help="Maximum cleaned tail lines per failed job (default: 20; 0 disables).",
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
    raw_repos = args.repos if args.repos else DEFAULT_REPOS
    try:
        repos = [validate_repo(r, args.owner) for r in raw_repos]
        safe_branch = validate_branch(args.branch)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    gh_bin = find_gh()
    data = audit_repos(
        gh_bin=gh_bin,
        repos=repos,
        branch=safe_branch,
        limit=args.limit,
        all_runs=args.all_runs,
        include_release_events=args.include_release_events,
        max_log_lines=args.max_log_lines,
        rerun_infra=args.rerun_infra,
        dry_run=args.dry_run,
    )

    if args.json_output:
        print(json.dumps(data, indent=2))
    else:
        print(format_report(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
