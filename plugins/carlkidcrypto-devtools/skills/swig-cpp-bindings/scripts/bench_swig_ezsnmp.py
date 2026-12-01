#!/usr/bin/env python3
"""Reproducible SWIG/C++ microbenchmark for ezsnmp Result and Session hot paths.

Run inside a built ezsnmp repository or worktree (after `setup.py build_ext --inplace`)
to measure:
  - Result.update_converted_value() (C++ numeric/hex parsing)
  - Result field reads (oid, index, type, value, converted_value)
  - Session property reads (hostname)
  - Session.to_dict() serialization
"""

import argparse
import json
import platform
import sys
import time
from typing import Any, Dict, List, Optional


def run_benchmark(iterations: int, dict_iterations: int) -> Dict[str, Any]:
    """Execute in-memory microbenchmarks against the currently importable ezsnmp."""
    from ezsnmp import Result, Session

    r = Result()
    r.oid = "ifInOctets"
    r.index = "1"
    r.type = "Counter32"
    r.value = "up(123456)"

    t0 = time.perf_counter()
    for _ in range(iterations):
        r.update_converted_value()
    t_conv_ms = (time.perf_counter() - t0) * 1000.0

    t0 = time.perf_counter()
    for _ in range(iterations):
        _ = (r.oid, r.index, r.type, r.value, r.converted_value)
    t_fields_ms = (time.perf_counter() - t0) * 1000.0

    s = Session(hostname="localhost", community="public", version=2)
    try:
        t0 = time.perf_counter()
        for _ in range(iterations):
            _ = s.hostname
        t_prop_ms = (time.perf_counter() - t0) * 1000.0

        t0 = time.perf_counter()
        for _ in range(dict_iterations):
            _ = s.to_dict()
        t_dict_ms = (time.perf_counter() - t0) * 1000.0
    finally:
        s.close()

    return {
        "python": platform.python_version(),
        "platform": f"{platform.system()} ({platform.machine()})",
        "iterations": iterations,
        "dict_iterations": dict_iterations,
        "conv_ms": round(t_conv_ms, 2),
        "fields_ms": round(t_fields_ms, 2),
        "prop_ms": round(t_prop_ms, 2),
        "to_dict_ms": round(t_dict_ms, 2),
    }


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Run reproducible SWIG/C++ microbenchmarks against ezsnmp."
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=50000,
        help="Iterations for update_converted_value, Result fields, and Session.hostname (default: 50000)",
    )
    parser.add_argument(
        "--dict-iterations",
        type=int,
        default=10000,
        help="Iterations for Session.to_dict() (default: 10000)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point."""
    args = build_parser().parse_args(argv)
    result = run_benchmark(args.iterations, args.dict_iterations)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(
            f"conv={result['conv_ms']:.1f}ms "
            f"fields={result['fields_ms']:.1f}ms "
            f"prop={result['prop_ms']:.1f}ms "
            f"to_dict={result['to_dict_ms']:.1f}ms "
            f"(N={result['iterations']}, dict_N={result['dict_iterations']}, "
            f"Python {result['python']} on {result['platform']})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
