#!/usr/bin/env python3
"""Extract Valgrind LEAK SUMMARY + ERROR SUMMARY lines into a compact stripped log."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def _resolve_within_allowed_dirs(path: Path, allowed_dirs: tuple[Path, ...]) -> Path:
    """Resolve *path* and ensure it stays within one of *allowed_dirs*."""
    resolved = os.path.realpath(path)
    for base_dir in allowed_dirs:
        base = os.path.realpath(base_dir)
        if resolved == base or resolved.startswith(base + os.sep):
            return Path(resolved)
    raise ValueError(f"Path {path} escapes allowed directories")


def _extract_summary_lines(lines: list[str], tail_lines: int) -> list[str]:
    """Return lines from the last LEAK SUMMARY header to EOF, or trailing *tail_lines*."""
    for idx in range(len(lines) - 1, -1, -1):
        if "LEAK SUMMARY:" in lines[idx]:
            return lines[idx:]
    return lines[-tail_lines:] if tail_lines > 0 else []


def _run_check_script(check_script: Path, input_path: Path) -> str:
    """Invoke a leak-check script and return its single-line summary verdict."""
    safe_script = os.path.realpath(check_script)
    safe_input = os.path.realpath(input_path)
    if safe_script.startswith("-") or safe_input.startswith("-"):
        raise ValueError("Resolved path must not start with '-'")
    proc = subprocess.run(
        [sys.executable, "--", safe_script, safe_input],
        text=True,
        capture_output=True,
    )
    output = (proc.stdout or proc.stderr or "").strip()
    first_line = output.splitlines()[0] if output else ""
    if proc.returncode == 0:
        return first_line or "Native leak check: PASS"
    return first_line or f"Native leak check: FAIL (exit {proc.returncode})"


def strip_valgrind_log(
    input_path: Path,
    output_path: Path,
    tail_lines: int = 15,
    verdict: str = "",
    check_script: Path | None = None,
    allowed_dirs: tuple[Path, ...] | None = None,
) -> str:
    """Read *input_path* and write the LEAK SUMMARY + ERROR SUMMARY to *output_path*."""
    safe_input = (
        _resolve_within_allowed_dirs(input_path, allowed_dirs)
        if allowed_dirs is not None
        else Path(os.path.realpath(input_path))
    )
    safe_output = (
        _resolve_within_allowed_dirs(output_path, allowed_dirs)
        if allowed_dirs is not None
        else Path(os.path.realpath(output_path))
    )
    safe_check_script = (
        (
            _resolve_within_allowed_dirs(check_script, allowed_dirs)
            if allowed_dirs is not None
            else Path(os.path.realpath(check_script))
        )
        if check_script is not None
        else None
    )
    try:
        lines = safe_input.read_text(encoding="utf-8", errors="replace").splitlines(
            keepends=True
        )
        selected = _extract_summary_lines(lines, tail_lines)
        body = "".join(selected) if selected else "valgrind report empty\n"
        resolved_verdict = verdict.strip()
        if (
            not resolved_verdict
            and safe_check_script is not None
            and safe_check_script.is_file()
        ):
            resolved_verdict = _run_check_script(safe_check_script, safe_input)
        content = f"{resolved_verdict}\n{body}" if resolved_verdict else body
    except OSError as exc:
        content = f"valgrind report unavailable: {exc}\n"

    safe_output.parent.mkdir(parents=True, exist_ok=True)
    safe_output.write_text(content, encoding="utf-8")
    return content


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Strip a Valgrind memcheck report down to its LEAK SUMMARY and ERROR SUMMARY."
    )
    parser.add_argument(
        "--input", required=True, type=Path, help="Input Valgrind .out file"
    )
    parser.add_argument(
        "--output", required=True, type=Path, help="Output stripped .log file"
    )
    parser.add_argument(
        "--tail-lines",
        type=int,
        default=15,
        help="Fallback number of trailing lines when LEAK SUMMARY is absent (default: 15)",
    )
    parser.add_argument(
        "--verdict",
        default="",
        help="Optional pre-computed leak-check pass/fail line to prepend.",
    )
    parser.add_argument(
        "--check-script",
        type=Path,
        default=None,
        help="Optional path to check_valgrind_leaks.py to compute and prepend verdict.",
    )
    args = parser.parse_args(argv)
    strip_valgrind_log(
        args.input,
        args.output,
        tail_lines=args.tail_lines,
        verdict=args.verdict,
        check_script=args.check_script,
        allowed_dirs=(Path.cwd(), Path(tempfile.gettempdir())),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
