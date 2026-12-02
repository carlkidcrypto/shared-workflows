#!/usr/bin/env python3
"""Download and inspect raw Valgrind workflow artifacts for native leak verification.

Downloads ``valgrind-report_*`` artifacts from a GitHub Actions run (or the
latest completed run for a PR branch), extracts ``LEAK SUMMARY:`` lines, runs
``check_valgrind_leaks.py`` when supplied, and groups ``definitely lost`` stack
traces by top non-allocator caller frame.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

DEF_HEADER_RE = re.compile(r"^==\d+== \d[\d,]* .*are definitely lost")
EMPTY_PID_RE = re.compile(r"^==\d+==\s*$")
FRAME_PREFIX_RE = re.compile(r"^==\d+==\s+(at|by)\s+0x[0-9A-Fa-f]+:\s+")
LEAK_SUMMARY_RE = re.compile(
    r"(definitely lost|indirectly lost|possibly lost|still reachable|suppressed):\s*([0-9,]+)\s+bytes",
    re.IGNORECASE,
)


def parse_valgrind_log(
    text: str,
    frame_filter: str = r"ezsnmp|netsnmp|snmp_|Result|SWIG|_sessionbase|_datatypes|_exceptionsbase|purpleair|curl_",
) -> dict[str, Any]:
    """Parse LEAK SUMMARY bytes and group definitely-lost records by caller frame."""
    summary: dict[str, int] = {}
    for match in LEAK_SUMMARY_RE.finditer(text):
        key = match.group(1).lower().replace(" ", "_")
        summary[key] = int(match.group(2).replace(",", ""))

    def_records: list[str] = []
    cur: list[str] = []
    in_def = False
    for line in text.splitlines():
        if DEF_HEADER_RE.match(line):
            if cur:
                def_records.append("\n".join(cur))
            cur = [line]
            in_def = True
        elif in_def:
            if EMPTY_PID_RE.match(line):
                def_records.append("\n".join(cur))
                cur = []
                in_def = False
            else:
                cur.append(line)
    if cur:
        def_records.append("\n".join(cur))

    filter_re = re.compile(frame_filter, re.IGNORECASE)
    matching_records = [r for r in def_records if filter_re.search(r)]

    callers: Counter[str] = Counter()
    for rec in def_records:
        frames = [l for l in rec.splitlines()[1:] if "by 0x" in l or "at 0x" in l]
        top = (
            frames[1].strip()
            if len(frames) > 1
            else (frames[0].strip() if frames else "unknown")
        )
        callers[FRAME_PREFIX_RE.sub("", top)] += 1

    return {
        "leak_summary_bytes": summary,
        "definitely_lost_records": len(def_records),
        "matching_native_records": len(matching_records),
        "top_callers": callers.most_common(5),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect raw Valgrind logs from a GitHub Actions run or local files."
    )
    parser.add_argument(
        "--repo",
        default="carlkidcrypto/ezsnmp",
        help="GitHub repository (owner/repo) when downloading via --run-id.",
    )
    parser.add_argument(
        "--run-id",
        default="",
        help="GitHub Actions run ID to download valgrind-report_* artifacts from.",
    )
    parser.add_argument(
        "--pattern",
        default="valgrind-report_*",
        help="Artifact glob pattern for gh run download (default: valgrind-report_*).",
    )
    parser.add_argument(
        "--check-script",
        type=Path,
        default=None,
        help="Optional path to check_valgrind_leaks.py to run on each downloaded .out file.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON.",
    )
    parser.add_argument(
        "files",
        nargs="*",
        type=Path,
        help="Optional local Valgrind .out files to inspect directly without downloading.",
    )
    args = parser.parse_args(argv)

    tmp_dir: Path | None = None
    target_files: list[Path] = list(args.files)
    try:
        if args.run_id:
            tmp_dir = Path(tempfile.mkdtemp(prefix="valgrind-inspect-"))
            gh_bin = shutil.which("gh") or "/opt/homebrew/bin/gh"
            subprocess.run(
                [
                    gh_bin,
                    "run",
                    "download",
                    args.run_id,
                    "--repo",
                    args.repo,
                    "--pattern",
                    args.pattern,
                    "--dir",
                    str(tmp_dir),
                ],
                check=True,
            )
            target_files.extend(sorted(tmp_dir.rglob("*.out")))

        if not target_files:
            print(
                "Error: supply --run-id or one or more local .out files.",
                file=sys.stderr,
            )
            return 2

        results: list[dict[str, Any]] = []
        failed = False
        for path in target_files:
            text = path.read_text(encoding="utf-8", errors="replace")
            parsed = parse_valgrind_log(text)
            parsed["file"] = path.name
            if args.check_script and args.check_script.is_file():
                proc = subprocess.run(
                    [sys.executable, str(args.check_script), str(path)],
                    text=True,
                    capture_output=True,
                )
                parsed["check_exit_code"] = proc.returncode
                parsed["check_output"] = (proc.stdout or proc.stderr or "").strip()
                if proc.returncode != 0:
                    failed = True
            results.append(parsed)

        if args.json_output:
            print(json.dumps(results, indent=2))
        else:
            for r in results:
                s = r["leak_summary_bytes"]
                print(f"=== {r['file']} ===")
                if "check_output" in r:
                    print(f"  check_valgrind_leaks: {r['check_output']}")
                print(
                    f"  definitely_lost={s.get('definitely_lost', 0)}B, "
                    f"indirectly_lost={s.get('indirectly_lost', 0)}B, "
                    f"possibly_lost={s.get('possibly_lost', 0)}B "
                    f"(records={r['definitely_lost_records']}, native_matches={r['matching_native_records']})"
                )
                for caller, count in r["top_callers"]:
                    print(f"    {count:4d}x  {caller}")
        return 1 if failed else 0
    finally:
        if tmp_dir is not None:
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
