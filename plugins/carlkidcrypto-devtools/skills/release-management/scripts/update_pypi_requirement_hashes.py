#!/usr/bin/env python3
"""Update pinned PyPI package versions and SHA-256 hashes in requirements files.

Zero-dependency helper for `--require-hashes` files (such as
`purpleair-matterbridge/docker/requirements.txt`). Fetches official release
metadata from PyPI, optionally verifies that a required wheel tag (for example
`cp314` + `manylinux`) is published before modifying the file, and rewrites the
sorted `--hash=sha256:...` block cleanly in place.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

PYPI_JSON_TEMPLATE = "https://pypi.org/pypi/{package}/{version}/json"
PACKAGE_SPEC_RE = re.compile(r"^([A-Za-z0-9._-]+)==([A-Za-z0-9._+-]+)$")


def normalize_package_name(name: str) -> str:
    """Normalize a PyPI distribution name to lowercase hyphenated form."""
    return re.sub(r"[-_.]+", "-", name.strip()).lower()


def parse_package_specs(specs: list[str]) -> list[tuple[str, str]]:
    """Parse `package==version` CLI arguments into normalized `(name, version)` pairs."""
    parsed: list[tuple[str, str]] = []
    for raw in specs:
        match = PACKAGE_SPEC_RE.match(raw.strip())
        if not match:
            raise ValueError(
                f"Invalid package spec {raw!r}; expected 'package==version'"
            )
        parsed.append((normalize_package_name(match.group(1)), match.group(2)))
    return parsed


def fetch_pypi_release(package: str, version: str, timeout: int = 15) -> dict[str, Any]:
    """Fetch JSON metadata for `package==version` from PyPI."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", package):
        raise ValueError(f"Unsafe PyPI package name: {package!r}")
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", version):
        raise ValueError(f"Unsafe PyPI version: {version!r}")
    url = PYPI_JSON_TEMPLATE.format(package=package, version=version)
    if not url.startswith("https://pypi.org/pypi/"):
        raise ValueError(f"Unexpected PyPI URL: {url!r}")
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "carlkidcrypto-devtools-update-pypi-hashes",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise RuntimeError(
            f"PyPI returned HTTP {exc.code} for {package}=={version} ({url})"
        ) from exc


def extract_hashes_and_wheels(
    release_data: dict[str, Any],
) -> tuple[list[str], list[str], list[str]]:
    """Return `(sorted_sha256_hashes, filenames, requires_dist)` from PyPI JSON."""
    urls = release_data.get("urls") or []
    hashes = sorted(
        {
            item["digests"]["sha256"]
            for item in urls
            if isinstance(item.get("digests"), dict) and item["digests"].get("sha256")
        }
    )
    filenames = [str(item.get("filename", "")) for item in urls]
    requires_dist = list((release_data.get("info") or {}).get("requires_dist") or [])
    return hashes, filenames, requires_dist


def verify_required_wheel_substrings(
    package: str,
    version: str,
    filenames: list[str],
    required_substrings: list[str],
) -> None:
    """Raise ValueError if no published wheel matches all required substrings."""
    if not required_substrings:
        return
    wheels = [name for name in filenames if name.endswith(".whl")]
    for wheel in wheels:
        if all(sub in wheel for sub in required_substrings):
            return
    raise ValueError(
        f"{package}=={version} has no published wheel matching all of "
        f"{required_substrings!r} (available wheels: {wheels})"
    )


def format_requirement_block(
    package: str,
    version: str,
    hashes: list[str],
    trailing_comments: list[str] | None = None,
) -> str:
    """Format a `package==version` block with sorted `--hash=sha256:...` lines."""
    if not hashes:
        raise ValueError(f"No SHA-256 hashes found for {package}=={version}")
    lines = [f"{package}=={version} \\"]
    for idx, digest in enumerate(hashes):
        suffix = " \\" if idx < len(hashes) - 1 else ""
        lines.append(f"    --hash=sha256:{digest}{suffix}")
    if trailing_comments:
        lines.extend(trailing_comments)
    return "\n".join(lines) + "\n"


def update_requirements_text(
    text: str,
    package: str,
    version: str,
    hashes: list[str],
) -> str:
    """Replace an existing `package==...` block (preserving `# via` comments)."""
    name_variants = re.escape(package).replace(r"\-", r"[-_.]")
    pattern = re.compile(
        rf"^(?P<head>{name_variants})==[^\n]*\n"
        rf"(?P<hashes>(?:    --hash=sha256:[0-9a-f]+(?: \\)?\n)*)"
        rf"(?P<via>(?:    # via[^\n]*\n(?:    #   [^\n]*\n)*)*)",
        re.IGNORECASE | re.MULTILINE,
    )
    match = pattern.search(text)
    if match is None:
        raise ValueError(f"Package {package!r} not found in requirements file")

    via_lines = [line for line in match.group("via").splitlines() if line]
    replacement = format_requirement_block(package, version, hashes, via_lines)
    return text[: match.start()] + replacement + text[match.end() :]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Update pinned PyPI versions and SHA-256 hashes in requirements.txt."
    )
    parser.add_argument(
        "--requirements",
        required=True,
        type=Path,
        help="Path to the --require-hashes requirements.txt file",
    )
    parser.add_argument(
        "--pkg",
        action="append",
        required=True,
        help="Package pin to update in 'name==version' format (repeatable)",
    )
    parser.add_argument(
        "--require-wheel",
        action="append",
        default=[],
        help="Substring that at least one published .whl filename must contain (repeatable, e.g. --require-wheel cp314 --require-wheel manylinux)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Verify PyPI metadata and hashes without writing to disk",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON summary",
    )
    args = parser.parse_args(argv)

    req_path = args.requirements.resolve()
    if not req_path.is_file():
        print(f"ERROR: requirements file not found: {req_path}", file=sys.stderr)
        return 2

    specs = parse_package_specs(args.pkg)
    text = req_path.read_text(encoding="utf-8")
    summary: list[dict[str, Any]] = []

    for pkg, ver in specs:
        release_data = fetch_pypi_release(pkg, ver)
        hashes, filenames, requires_dist = extract_hashes_and_wheels(release_data)
        verify_required_wheel_substrings(pkg, ver, filenames, args.require_wheel)
        text = update_requirements_text(text, pkg, ver, hashes)
        summary.append(
            {
                "package": pkg,
                "version": ver,
                "hash_count": len(hashes),
                "file_count": len(filenames),
                "requires_dist": requires_dist,
            }
        )

    if not args.dry_run:
        req_path.write_text(text, encoding="utf-8")

    if args.json:
        print(
            json.dumps(
                {
                    "requirements": str(req_path),
                    "dry_run": args.dry_run,
                    "updated": summary,
                },
                indent=2,
            )
        )
    else:
        mode = "[DRY-RUN] " if args.dry_run else ""
        for item in summary:
            print(
                f"{mode}{item['package']}=={item['version']}: "
                f"{item['hash_count']} SHA-256 hashes ({item['file_count']} files)"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
