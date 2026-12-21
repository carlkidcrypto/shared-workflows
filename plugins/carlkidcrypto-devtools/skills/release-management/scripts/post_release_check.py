#!/usr/bin/env python3
"""Post-release verification and optional release-notes update helper.

For a published GitHub Release tag on a carlkidcrypto repository:
1. Optionally refreshes release notes via `shared-workflows/scripts/generate_release_notes.py --publish`
   (after `git fetch origin --tags` in the local clone) when `Auto Update Release Notes` hit HTTP 429.
2. Lists all `release`-event GitHub Actions workflow runs for the tag.
3. Checks live package registry status (PyPI, npm dist-tags, NuGet, and GitHub Release assets)
   via `curl` (macOS SSL-safe).

Read-only on registries and releases unless `--update-notes` is explicitly passed.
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
REPO_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
TAG_RE = re.compile(r"^[A-Za-z0-9._+\-/]+$")
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
POST_CLEANUP_RE = re.compile(
    r"(##\[group\]Post\s|Post job cleanup|Post Checkout|Post Set up|Cleaning up orphan processes)",
    re.IGNORECASE,
)
FAILING_CONCLUSIONS = {"failure", "cancelled", "timed_out", "startup_failure"}

REPO_REGISTRY_MAP: Dict[str, Dict[str, str]] = {
    "ezsnmp": {"pypi": "ezsnmp"},
    "ezsnmp_data_logger": {
        "pypi": "ezsnmp-data-logger",
        "npm": "ezsnmp-data-logger",
        "nuget": "EzSnmpDataLogger",
    },
    "purpleair_api": {
        "pypi": "purpleair-api",
        "npm": "purpleair-api",
        "nuget": "PurpleAirApi",
    },
    "purpleair_data_logger": {
        "pypi": "purpleair-data-logger",
        "npm": "purpleair-data-logger",
        "nuget": "PurpleAirDataLogger",
    },
    "purpleair-matterbridge": {"npm": "purpleair-matterbridge"},
}


def validate_repo(full_repo: str) -> str:
    """Validate repository identifier as `owner/repo`."""
    candidate = full_repo.strip()
    if not REPO_RE.match(candidate) or ".." in candidate:
        raise ValueError(f"Invalid repository identifier: {full_repo!r}")
    return candidate


def validate_tag(tag: str) -> str:
    """Validate release tag format."""
    candidate = tag.strip()
    if not TAG_RE.match(candidate) or ".." in candidate or candidate.startswith("-"):
        raise ValueError(f"Invalid release tag: {tag!r}")
    return candidate


def default_workspace_root() -> Path:
    """Resolve workspace root directory."""
    override = os.environ.get("WORKSPACE_ROOT")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Documents" / "GitHub"


def resolve_gh() -> str:
    """Locate GitHub CLI binary."""
    for candidate in (
        os.environ.get("GH_BIN"),
        str(Path.home() / ".local" / "bin" / "gh"),
        shutil.which("gh"),
        "/opt/homebrew/bin/gh",
        "/usr/local/bin/gh",
        "/usr/bin/gh",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    raise RuntimeError("gh CLI not found in PATH")


def curl_json(url: str, timeout: int = 10) -> Optional[Dict[str, Any]]:
    """Fetch JSON from a URL via curl (avoids macOS Framework Python SSL issues)."""
    curl_bin = shutil.which("curl")
    if not curl_bin:
        return None
    res = subprocess.run(
        [curl_bin, "-sSL", "--fail", "--max-time", str(timeout), url],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return None
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return None


def get_release_workflow_runs(
    gh_bin: str, full_repo: str, tag: str
) -> List[Dict[str, Any]]:
    """Return release-event workflow runs matching `tag`."""
    safe_repo = validate_repo(full_repo)
    safe_tag = validate_tag(tag)
    res = subprocess.run(
        [
            gh_bin,
            "run",
            "list",
            "--repo",
            safe_repo,
            "--event",
            "release",
            "-L",
            "20",
            "--json",
            "databaseId,workflowName,status,conclusion,url,headBranch",
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return []
    runs = json.loads(res.stdout or "[]")
    return [r for r in runs if r.get("headBranch") == safe_tag]


def get_release_assets(gh_bin: str, full_repo: str, tag: str) -> List[str]:
    """Return asset filenames attached to the GitHub Release."""
    safe_repo = validate_repo(full_repo)
    safe_tag = validate_tag(tag)
    res = subprocess.run(
        [
            gh_bin,
            "release",
            "view",
            safe_tag,
            "--repo",
            safe_repo,
            "--json",
            "assets",
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return []
    data = json.loads(res.stdout or "{}")
    return [a.get("name", "") for a in data.get("assets") or []]


def get_run_jobs(gh_bin: str, full_repo: str, run_id: int) -> List[Dict[str, Any]]:
    """Return per-job status and failed steps for a workflow run."""
    safe_repo = validate_repo(full_repo)
    res = subprocess.run(
        [
            gh_bin,
            "api",
            f"repos/{safe_repo}/actions/runs/{run_id}/jobs?per_page=100",
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    jobs = json.loads(res.stdout).get("jobs", [])
    summaries: List[Dict[str, Any]] = []
    for job in jobs:
        failed_steps = [
            s.get("name")
            for s in (job.get("steps") or [])
            if s.get("conclusion") in FAILING_CONCLUSIONS
        ]
        summaries.append(
            {
                "id": job.get("id"),
                "name": job.get("name"),
                "status": job.get("status"),
                "conclusion": job.get("conclusion"),
                "failed_steps": failed_steps,
            }
        )
    return summaries


def fetch_failed_job_tail(
    gh_bin: str, full_repo: str, job_id: int, max_lines: int = 20
) -> List[str]:
    """Fetch stripped tail log lines for a failed Actions job using --allow-escape-sequences."""
    if max_lines <= 0:
        return []
    safe_repo = validate_repo(full_repo)
    res = subprocess.run(
        [
            gh_bin,
            "api",
            "--allow-escape-sequences",
            f"repos/{safe_repo}/actions/jobs/{job_id}/logs",
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not res.stdout:
        return []
    cleaned: List[str] = []
    for raw_line in res.stdout.splitlines():
        line = ANSI_RE.sub("", raw_line).rstrip()
        if POST_CLEANUP_RE.search(line):
            break
        if line:
            cleaned.append(line)
    return cleaned[-max_lines:]


def check_live_registries(repo_name: str, tag: Optional[str] = None) -> Dict[str, Any]:
    """Query live PyPI, npm, and NuGet versions for known ecosystem packages."""
    spec = REPO_REGISTRY_MAP.get(repo_name, {})
    results: Dict[str, Any] = {}
    target_version = tag.lstrip("v") if tag else None
    if "pypi" in spec:
        pypi_data = curl_json(f"https://pypi.org/pypi/{spec['pypi']}/json")
        results["pypi"] = (
            pypi_data.get("info", {}).get("version") if pypi_data else None
        )
        if target_version is not None:
            releases = (pypi_data or {}).get("releases") or {}
            tag_files = releases.get(target_version)
            results["pypi_tag_files"] = (
                len(tag_files) if isinstance(tag_files, list) else 0
            )
    if "npm" in spec:
        npm_tags = curl_json(
            f"https://registry.npmjs.org/-/package/{spec['npm']}/dist-tags"
        )
        results["npm_dist_tags"] = npm_tags
    if "nuget" in spec:
        pkg_lower = spec["nuget"].lower()
        nuget_data = curl_json(
            f"https://api.nuget.org/v3-flatcontainer/{pkg_lower}/index.json"
        )
        versions = nuget_data.get("versions", []) if nuget_data else []
        results["nuget_latest"] = versions[-1] if versions else None
    return results


def verify_release_notes_conformance(
    workspace_root: Path, full_repo: str, tag: str
) -> Dict[str, Any]:
    """Run audit_release_notes.py against `full_repo` @ `tag` to confirm release-notes conformance."""
    safe_repo = validate_repo(full_repo)
    safe_tag = validate_tag(tag)
    candidates = [
        Path(__file__).resolve().parents[2]
        / "repo-fleet-ops"
        / "scripts"
        / "audit_release_notes.py",
        workspace_root
        / "shared-workflows"
        / "plugins"
        / "carlkidcrypto-devtools"
        / "skills"
        / "repo-fleet-ops"
        / "scripts"
        / "audit_release_notes.py",
    ]
    audit_script = next((p for p in candidates if p.is_file()), None)
    if audit_script is None:
        return {"ok": False, "error": "audit_release_notes.py not found"}
    res = subprocess.run(
        [
            sys.executable,
            str(audit_script),
            "--repo",
            safe_repo,
            "--tag",
            safe_tag,
            "--json",
        ],
        capture_output=True,
        text=True,
    )
    return {
        "ok": res.returncode == 0,
        "stdout": res.stdout.strip(),
        "stderr": res.stderr.strip(),
    }


def update_release_notes(
    workspace_root: Path, full_repo: str, repo_name: str, tag: str
) -> Dict[str, Any]:
    """Fetch tags in the local clone and run shared-workflows generate_release_notes.py --publish."""
    safe_repo = validate_repo(full_repo)
    safe_tag = validate_tag(tag)
    safe_repo_name = safe_repo.split("/", 1)[1]
    repo_dir = workspace_root / safe_repo_name
    script = (
        workspace_root / "shared-workflows" / "scripts" / "generate_release_notes.py"
    )
    if not script.is_file():
        return {"ok": False, "error": f"Generator script not found: {script}"}
    cwd = repo_dir if repo_dir.is_dir() else workspace_root
    if repo_dir.is_dir():
        subprocess.run(
            ["git", "-C", str(repo_dir), "fetch", "origin", "--tags"],
            capture_output=True,
            text=True,
        )
    res = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo",
            safe_repo,
            "--tag",
            safe_tag,
            "--package",
            safe_repo_name,
            "--publish",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )
    return {
        "ok": res.returncode == 0,
        "stdout": res.stdout.strip(),
        "stderr": res.stderr.strip(),
    }


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Verify release workflows, live registries, and optionally update release notes."
    )
    parser.add_argument(
        "--repo",
        required=True,
        help="Repository name (`repo` or `owner/repo`).",
    )
    parser.add_argument(
        "--tag",
        required=True,
        help="Published release tag (e.g. `v2026.11.27`).",
    )
    parser.add_argument(
        "--update-notes",
        action="store_true",
        help="Run shared-workflows/scripts/generate_release_notes.py --publish for the tag.",
    )
    parser.add_argument(
        "--verify-notes",
        action="store_true",
        help="Run audit_release_notes.py conformance check against the published release.",
    )
    parser.add_argument(
        "--max-log-lines",
        type=int,
        default=20,
        help="Maximum cleaned error tail lines for failed release jobs (default: 20; 0 disables).",
    )
    parser.add_argument(
        "--no-job-details",
        action="store_true",
        help="Skip per-job breakdown and failed-job log fetching for release workflow runs.",
    )
    parser.add_argument(
        "--workspace-root",
        type=Path,
        default=default_workspace_root(),
        help="Parent directory containing local repo clones.",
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
    raw_repo = args.repo if "/" in args.repo else f"{DEFAULT_OWNER}/{args.repo}"
    try:
        full_repo = validate_repo(raw_repo)
        safe_tag = validate_tag(args.tag)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    repo_name = full_repo.split("/", 1)[1]
    gh_bin = resolve_gh()

    workspace_root = args.workspace_root.expanduser().resolve()
    notes_result = None
    notes_audit = None
    if args.update_notes:
        notes_result = update_release_notes(
            workspace_root, full_repo, repo_name, safe_tag
        )
    if (notes_result and notes_result.get("ok")) or args.verify_notes:
        notes_audit = verify_release_notes_conformance(
            workspace_root, full_repo, safe_tag
        )

    runs = get_release_workflow_runs(gh_bin, full_repo, safe_tag)
    if not args.no_job_details:
        for run in runs:
            run_id = run.get("databaseId")
            if not run_id:
                continue
            jobs = get_run_jobs(gh_bin, full_repo, int(run_id))
            for job in jobs:
                if (
                    job.get("conclusion") in FAILING_CONCLUSIONS
                    and job.get("id")
                    and args.max_log_lines > 0
                ):
                    job["log_tail"] = fetch_failed_job_tail(
                        gh_bin,
                        full_repo,
                        int(job["id"]),
                        max_lines=args.max_log_lines,
                    )
            run["jobs"] = jobs

    assets = get_release_assets(gh_bin, full_repo, safe_tag)
    registries = check_live_registries(repo_name, tag=safe_tag)

    payload: Dict[str, Any] = {
        "repo": full_repo,
        "tag": safe_tag,
        "notes_update": notes_result,
        "notes_audit": notes_audit,
        "workflow_runs": runs,
        "release_assets": assets,
        "registries": registries,
    }

    if args.json_output:
        print(json.dumps(payload, indent=2))
    else:
        print(f"=== Post-Release Check: {full_repo} @ {safe_tag} ===")
        if notes_result is not None:
            print(
                f"Release notes update: {'OK' if notes_result['ok'] else 'FAILED'}"
                + (
                    f" ({notes_result.get('error') or notes_result.get('stderr')})"
                    if not notes_result["ok"]
                    else ""
                )
            )
        if notes_audit is not None:
            print(
                f"Release notes audit: {'OK' if notes_audit['ok'] else 'FAILED'}"
                + (
                    f" ({notes_audit.get('error') or notes_audit.get('stderr')})"
                    if not notes_audit["ok"]
                    else ""
                )
            )
        print(f"\nRelease Workflows ({len(runs)}):")
        for r in runs:
            state = r.get("conclusion") or r.get("status")
            print(f"  - {r.get('workflowName')}: {state} ({r.get('url')})")
            for job in r.get("jobs") or []:
                jstate = job.get("conclusion") or job.get("status")
                steps = (
                    f" [failed steps: {', '.join(job['failed_steps'])}]"
                    if job.get("failed_steps")
                    else ""
                )
                print(f"      * {job.get('name')}: {jstate}{steps}")
                for line in job.get("log_tail") or []:
                    print(f"          {line}")
        print(
            f"\nRelease Assets ({len(assets)}): {', '.join(assets) if assets else '(none)'}"
        )
        print(f"Live Registries: {json.dumps(registries)}")

    if notes_result is not None and not notes_result["ok"]:
        return 1
    if notes_audit is not None and not notes_audit["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
