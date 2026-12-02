#!/usr/bin/env python3
"""Unified fleet sweep for Copilot HTTP 429 gh-aw issues.

Runs both:
1. `close_aw_rate_limit_issues.py --all-repos --verify-logs` (direct 429 failure issues)
2. `audit_aw_tracking_issues.py --inspect-runs` (`[aw] Detection Runs` / `[aw] No-Op Runs`)

Dry-run by default; pass `--apply` to close verified issues across both tracks.
"""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SKILLS_ROOT = Path(__file__).resolve().parents[2]
CLOSE_429_SCRIPT = (
    SKILLS_ROOT / "repo-fleet-ops" / "scripts" / "close_aw_rate_limit_issues.py"
)
AUDIT_TRACKING_SCRIPT = Path(__file__).resolve().parent / "audit_aw_tracking_issues.py"


def build_commands(
    repos: Optional[List[str]],
    apply: bool,
    json_output: bool,
) -> Dict[str, List[str]]:
    """Construct subprocess argument lists for both gh-aw audit scripts."""
    direct_cmd = [sys.executable, str(CLOSE_429_SCRIPT), "--verify-logs"]
    if repos:
        for repo in repos:
            direct_cmd.extend(["--repo", repo])
    else:
        direct_cmd.append("--all-repos")
    if apply:
        direct_cmd.append("--apply")
    if json_output:
        direct_cmd.append("--json")

    tracking_cmd = [sys.executable, str(AUDIT_TRACKING_SCRIPT), "--inspect-runs"]
    if repos:
        tracking_cmd.append("--repos")
        tracking_cmd.extend(repos)
    if apply:
        tracking_cmd.append("--apply")
    if json_output:
        tracking_cmd.append("--json")

    return {"direct": direct_cmd, "tracking": tracking_cmd}


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Run unified fleet HTTP 429 gh-aw issue audit (dry-run by default)."
    )
    parser.add_argument(
        "--repos",
        nargs="+",
        help="Optional subset of repository names (defaults to all ecosystem repos).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Close verified HTTP 429 and recovered tracking issues (default is dry-run).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit combined machine-readable JSON.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    cmds = build_commands(args.repos, args.apply, args.json_output)

    direct_res = subprocess.run(cmds["direct"], capture_output=True, text=True)
    tracking_res = subprocess.run(cmds["tracking"], capture_output=True, text=True)

    if args.json_output:
        payload: Dict[str, Any] = {
            "apply": args.apply,
            "direct_429_rc": direct_res.returncode,
            "tracking_rc": tracking_res.returncode,
            "direct_429": (
                json.loads(direct_res.stdout) if direct_res.stdout.strip() else []
            ),
            "tracking": (
                json.loads(tracking_res.stdout) if tracking_res.stdout.strip() else []
            ),
        }
        print(json.dumps(payload, indent=2))
    else:
        print("=== Track 1: Direct HTTP 429 Failure Issues ===")
        print(direct_res.stdout.strip() or "(none)")
        if direct_res.stderr.strip():
            print(direct_res.stderr.strip(), file=sys.stderr)
        print("\n=== Track 2: [aw] Detection Runs & [aw] No-Op Runs ===")
        print(tracking_res.stdout.strip() or "(none)")
        if tracking_res.stderr.strip():
            print(tracking_res.stderr.strip(), file=sys.stderr)

    return 0 if (direct_res.returncode == 0 and tracking_res.returncode == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
