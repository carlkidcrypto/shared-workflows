#!/usr/bin/env python3
"""Verify ezsnmp static vendored Net-SNMP & custom-prefix builds in Docker.

Automates three Debian trixie (Net-SNMP 5.9.x distro) Docker test suites:
  - Case A: Multi-stage Docker build triggering automatic static PIC vendored
    Net-SNMP 5.10, copying only /opt/venv into a fresh runtime image, verifying
    zero dynamic libnetsnmp.so NEEDED and zero RPATH/RUNPATH on all compiled
    _*.so extensions, and running live snmpd Session.get / Session.walk.
  - Case B: Wheel-cache portability (pip wheel in an ephemeral build directory,
    deleting the build directory, installing only the .whl in a fresh runtime
    stage, checking ldd/readelf -d, and running live snmpd).
  - Case C: Non-vendored EZSNMP_NETSNMP_CONFIG pointing at /opt/net-snmp (NOT
    on PATH) with EZSNMP_AUTO_BUILD_NETSNMP=0, verifying third_party/net-snmp-install
    is not created, checking RUNPATH [/opt/net-snmp/lib], and running live snmpd.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Dict, List, Optional

DEFAULT_IMAGE = "python:3.13-slim-trixie"
ALL_CASES = ("a", "b", "c")

LIVE_SNMP_SCRIPT = r"""
import os, subprocess, time, sys
from ezsnmp import Session

label = sys.argv[1]
conf = f'''
rocommunity public 127.0.0.1
agentaddress udp:127.0.0.1:16199
sysDescr {label}
'''
with open('/tmp/snmpd_verify.conf', 'w', encoding='utf-8') as f:
    f.write(conf)

proc = subprocess.Popen(
    ['snmpd', '-f', '-C', '-c', '/tmp/snmpd_verify.conf', '-Lo'],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
try:
    time.sleep(1.0)
    with Session(
        hostname='127.0.0.1',
        port_number=16199,
        version=2,
        community='public',
        timeout=2,
        retries=1,
    ) as s:
        res = s.get('.1.3.6.1.2.1.1.1.0')
        assert res and label in str(res[0].value), f'Unexpected get result: {res}'
        walk = s.walk('.1.3.6.1.2.1.1')
        assert len(walk) >= 5, f'Unexpected short walk: {len(walk)}'
        print(f'LIVE_SNMP_OK label={label} walk_count={len(walk)}')
finally:
    proc.terminate()
    proc.wait(timeout=5)
"""

CHECK_STATIC_ELF = r"""
set -euo pipefail
SO_FILES=$(find /opt/venv -name '_*.so' -type f | sort)
test -n "$SO_FILES"
for so in $SO_FILES; do
  echo "=== $so ==="
  ldd "$so"
  if ldd "$so" | grep -q 'libnetsnmp'; then
    echo "ERROR: dynamic libnetsnmp dependency found in $so" >&2
    exit 1
  fi
  if readelf -d "$so" | grep -Eq 'RPATH|RUNPATH'; then
    echo "ERROR: unexpected RPATH/RUNPATH found in $so" >&2
    readelf -d "$so" >&2
    exit 1
  fi
done
echo "ELF_STATIC_OK"
"""


def find_docker() -> str:
    """Locate the docker CLI even when /opt/homebrew/bin or /usr/local/bin is not on PATH."""
    for candidate in (
        os.environ.get("DOCKER_BIN"),
        shutil.which("docker"),
        "/opt/homebrew/bin/docker",
        "/usr/local/bin/docker",
        "/usr/bin/docker",
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    raise FileNotFoundError("docker CLI not found in PATH or standard locations")


def dockerfile_case_a(base_image: str) -> str:
    """Multi-stage static vendored build + fresh slim runtime check."""
    return f"""FROM {base_image} AS builder
RUN apt-get update && apt-get install -y --no-install-recommends \\
    build-essential ca-certificates curl file g++ git libnl-route-3-dev \\
    libsnmp-dev libssl-dev make perl pkg-config swig \\
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/venv
WORKDIR /src/ezsnmp
COPY . /src/ezsnmp
RUN /opt/venv/bin/pip install --no-cache-dir --upgrade pip setuptools wheel \\
    && /opt/venv/bin/pip install --no-cache-dir --no-build-isolation .

FROM {base_image} AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends \\
    binutils libssl3 snmpd \\
    && rm -rf /var/lib/apt/lists/*
COPY --from=builder /opt/venv /opt/venv
COPY _check_static_elf.sh /tmp/_check_static_elf.sh
COPY _live_snmp.py /tmp/_live_snmp.py
RUN bash /tmp/_check_static_elf.sh \\
    && /opt/venv/bin/python /tmp/_live_snmp.py ezsnmp-docker-case-a
"""


def dockerfile_case_b(base_image: str) -> str:
    """Wheel-cache portability after deleting the source/build tree."""
    return f"""FROM {base_image} AS wheelbuilder
RUN apt-get update && apt-get install -y --no-install-recommends \\
    build-essential ca-certificates curl file g++ git libnl-route-3-dev \\
    libsnmp-dev libssl-dev make perl pkg-config swig \\
    && rm -rf /var/lib/apt/lists/*
WORKDIR /tmp/build-src
COPY . /tmp/build-src
RUN pip install --no-cache-dir --upgrade pip setuptools wheel \\
    && pip wheel --no-deps --no-build-isolation -w /wheelhouse . \\
    && rm -rf /tmp/build-src

FROM {base_image} AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends \\
    binutils libssl3 snmpd \\
    && rm -rf /var/lib/apt/lists/*
COPY --from=wheelbuilder /wheelhouse /wheelhouse
RUN python3 -m venv /opt/venv \\
    && /opt/venv/bin/pip install --no-cache-dir /wheelhouse/ezsnmp-*.whl
COPY _check_static_elf.sh /tmp/_check_static_elf.sh
COPY _live_snmp.py /tmp/_live_snmp.py
RUN bash /tmp/_check_static_elf.sh \\
    && /opt/venv/bin/python /tmp/_live_snmp.py ezsnmp-docker-case-b
"""


def dockerfile_case_c(base_image: str) -> str:
    """Non-vendored EZSNMP_NETSNMP_CONFIG off PATH with EZSNMP_AUTO_BUILD_NETSNMP=0."""
    return f"""FROM {base_image} AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends \\
    binutils build-essential ca-certificates curl file g++ git libnl-route-3-dev \\
    libssl-dev make perl pkg-config snmpd swig \\
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src/ezsnmp
COPY . /src/ezsnmp
RUN bash tools/prepare_linux_netsnmp.sh /opt/net-snmp \\
    && rm -rf third_party/net-snmp-install \\
    && ! command -v net-snmp-config
RUN python3 -m venv /opt/venv \\
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip setuptools wheel \\
    && EZSNMP_NETSNMP_CONFIG=/opt/net-snmp/bin/net-snmp-config \\
       EZSNMP_AUTO_BUILD_NETSNMP=0 \\
       /opt/venv/bin/pip install --no-cache-dir --no-build-isolation . \\
    && test ! -d third_party/net-snmp-install
COPY _live_snmp.py /tmp/_live_snmp.py
RUN set -euo pipefail \\
    && SO_FILES=$(find /opt/venv -name '_*.so' -type f | sort) \\
    && test -n "$SO_FILES" \\
    && for so in $SO_FILES; do \\
         readelf -d "$so" | grep -q '/opt/net-snmp/lib'; \\
       done \\
    && /opt/venv/bin/python /tmp/_live_snmp.py ezsnmp-docker-case-c
"""


def run_case(
    docker_bin: str,
    repo_dir: Path,
    base_image: str,
    case: str,
    keep_images: bool,
) -> Dict[str, object]:
    """Build and verify a single Docker test case against repo_dir."""
    builders = {
        "a": dockerfile_case_a,
        "b": dockerfile_case_b,
        "c": dockerfile_case_c,
    }
    tag = f"ezsnmp-verify-{case}-{uuid.uuid4().hex[:8]}"
    result: Dict[str, object] = {
        "case": case,
        "image_tag": tag,
        "base_image": base_image,
        "passed": False,
    }

    with tempfile.TemporaryDirectory(prefix=f"ezsnmp-docker-{case}-") as tmp:
        tmp_path = Path(tmp)
        ctx_dir = tmp_path / "ctx"
        shutil.copytree(
            repo_dir,
            ctx_dir,
            ignore=shutil.ignore_patterns(
                ".git",
                ".venv",
                "__pycache__",
                ".pytest_cache",
                "build",
                "*.egg-info",
                "third_party/net-snmp-install",
            ),
        )
        (ctx_dir / "_live_snmp.py").write_text(LIVE_SNMP_SCRIPT, encoding="utf-8")
        (ctx_dir / "_check_static_elf.sh").write_text(
            CHECK_STATIC_ELF, encoding="utf-8"
        )
        dockerfile_path = ctx_dir / f"Dockerfile.verify_{case}"
        dockerfile_path.write_text(builders[case](base_image), encoding="utf-8")

        cmd = [
            docker_bin,
            "build",
            "--progress=plain",
            "-f",
            str(dockerfile_path),
            "-t",
            tag,
            str(ctx_dir),
        ]
        try:
            proc = subprocess.run(cmd, text=True, capture_output=True)
            result["returncode"] = proc.returncode
            result["passed"] = proc.returncode == 0
            tail = (proc.stdout + "\n" + proc.stderr).splitlines()[-30:]
            result["log_tail"] = "\n".join(tail)
        finally:
            if not keep_images:
                subprocess.run(
                    [docker_bin, "rmi", "-f", tag],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
    return result


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Run Debian trixie Docker verification for ezsnmp static vendored and custom-prefix Net-SNMP builds."
    )
    parser.add_argument(
        "--repo",
        default=".",
        help="Path to the ezsnmp repository or worktree (default: current directory).",
    )
    parser.add_argument(
        "--image",
        default=DEFAULT_IMAGE,
        help=f"Base Python Debian trixie image (default: {DEFAULT_IMAGE}).",
    )
    parser.add_argument(
        "--cases",
        default="a,b,c",
        help="Comma-separated cases to run: a (multi-stage static), b (wheel cache), c (custom prefix off PATH). Default: a,b,c",
    )
    parser.add_argument(
        "--keep-images",
        action="store_true",
        help="Keep temporary verification Docker images after running.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON output.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    cases = [c.strip().lower() for c in args.cases.split(",") if c.strip()]
    invalid = [c for c in cases if c not in ALL_CASES]
    if invalid:
        print(
            f"Error: invalid case(s) {invalid}; choose from {ALL_CASES}",
            file=sys.stderr,
        )
        return 2

    repo_dir = Path(args.repo).resolve()
    if not (repo_dir / "setup.py").is_file():
        print(f"Error: {repo_dir} does not contain setup.py", file=sys.stderr)
        return 2

    docker_bin = find_docker()
    results = [
        run_case(docker_bin, repo_dir, args.image, case, args.keep_images)
        for case in cases
    ]

    if args.json_output:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            status = "PASS" if r["passed"] else "FAIL"
            print(f"[Case {str(r['case']).upper()}] {status} ({r['base_image']})")
            if not r["passed"]:
                print(r.get("log_tail", ""))

    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
