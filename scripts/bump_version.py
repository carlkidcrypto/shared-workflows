#!/usr/bin/env python3
"""Unified, data-driven version bump engine for carlkidcrypto repositories.

Replaces duplicated per-repository `release_tools/bump_version.sh` scripts with
one shared, tested Python 3.11+ engine configured by an optional per-repository
`release_tools/release_config.json`.

Supports:
- CalSemVer (PEP 440 `YYYY.M.D[a|b|rc]N`, same-day `YYYY.M.D.N`) and SemVer 2.0.0
  (`YYYY.M.D-alpha.N`, `YYYY.M.D-beta.N`, `YYYY.M.D-rc.N`, `YYYY.M.D-N`, `X.Y.Z`).
- Automatic current-version detection from `pyproject.toml`, `setup.cfg`,
  `python/setup.cfg`, or `package.json` (or explicit `version_source` in config).
- Multi-language manifest synchronization (Python, Meson, CMake, npm `package.json`
  / `package-lock.json`, C# `*.csproj`, Sphinx `conf.py`, Inno Setup, workflows).
- External specification collision exclusions (e.g. Matter 1.5.1 files).
- `--dry-run` (`-n`), `--verify` (`-v`), and `--json` modes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_EXCLUDES: Tuple[str, ...] = (
    "CHANGELOG.md",
    "docs/**",
    "sphinx_docs_build/landing/**",
    "build/**",
    "dist/**",
    "node_modules/**",
    "coverage/**",
    "*.venv/**",
    "third_party/**",
    "release_tools/**",
    ".github/workflows/*.lock.yml",
    ".github/scripts/**",
)

PEP440_PRE_RE = re.compile(r"^(\d+\.\d+\.\d+)(?:\.(\d+))?(?:(a|b|rc)(\d+))?$")
SEMVER_PRE_RE = re.compile(r"^(\d+\.\d+\.\d+)(?:-(alpha|beta|rc)\.(\d+)|-(\d+))?$")
CALSEMVER_YEAR_RE = re.compile(r"^(20\d{2})\.(\d+)\.(\d+)")


def validate_version(version: str) -> None:
    """Validate version syntax and reject CalSemVer leading zeroes (e.g. 2026.01.05)."""
    v = version.strip()
    if not v:
        raise ValueError("Version string must not be empty.")
    if not (PEP440_PRE_RE.match(v) or SEMVER_PRE_RE.match(v)):
        raise ValueError(f"Unsupported version format: '{v}'")
    m = CALSEMVER_YEAR_RE.match(v)
    if m:
        _, month_s, day_s = m.groups()
        if (len(month_s) > 1 and month_s.startswith("0")) or (
            len(day_s) > 1 and day_s.startswith("0")
        ):
            raise ValueError(f"CalSemVer month/day must not have leading zeroes: '{v}'")


def to_semver(version: str) -> str:
    """Convert PEP 440 version (`2026.11.28b0`, `2026.11.28.1`) to SemVer 2.0.0."""
    v = version.strip()
    if "-" in v:
        return v
    m = PEP440_PRE_RE.match(v)
    if not m:
        return v
    base, patch, pre_kind, pre_num = m.groups()
    if pre_kind:
        label = {"a": "alpha", "b": "beta", "rc": "rc"}[pre_kind]
        return f"{base}-{label}.{pre_num}"
    if patch is not None:
        return f"{base}-{patch}"
    return base


def to_pep440(version: str) -> str:
    """Convert SemVer 2.0.0 version (`2026.11.28-beta.0`, `2026.11.28-1`) to PEP 440."""
    v = version.strip()
    if "-" not in v:
        return v
    m = SEMVER_PRE_RE.match(v)
    if not m:
        return v
    base, pre_label, pre_num, numeric_pre = m.groups()
    if pre_label:
        short = {"alpha": "a", "beta": "b", "rc": "rc"}[pre_label]
        return f"{base}{short}{pre_num}"
    if numeric_pre is not None:
        return f"{base}.{numeric_pre}"
    return base


def load_config(repo_root: Path, config_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load optional `release_tools/release_config.json` from `repo_root`."""
    path = config_path or (repo_root / "release_tools" / "release_config.json")
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def detect_current_version(repo_root: Path, config: Dict[str, Any]) -> Tuple[str, str]:
    """Detect current version string and the file it was read from."""
    candidates: List[str] = []
    if config.get("version_source"):
        candidates.append(str(config["version_source"]))
    candidates.extend(
        ["pyproject.toml", "setup.cfg", "python/setup.cfg", "package.json"]
    )

    for rel in candidates:
        fpath = repo_root / rel
        if not fpath.is_file():
            continue
        text = fpath.read_text(encoding="utf-8")
        if rel.endswith(".json"):
            data = json.loads(text)
            ver = str(data.get("version") or "").strip()
            if ver:
                return ver, rel
        elif rel.endswith(".toml"):
            m = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
            if m:
                return m.group(1).strip(), rel
        elif rel.endswith(".cfg"):
            m = re.search(r"^version\s*=\s*(\S+)", text, re.MULTILINE)
            if m:
                return m.group(1).strip(), rel

    raise RuntimeError(
        "Could not detect current version from pyproject.toml, setup.cfg, or package.json."
    )


def _git_grep_files(
    repo_root: Path, needles: Sequence[str], excludes: Sequence[str]
) -> List[str]:
    """Return sorted unique repo-relative paths containing any literal needle."""
    pathspecs = [f":(exclude){pattern}" for pattern in excludes]
    found: set[str] = set()
    for needle in needles:
        if not needle:
            continue
        res = subprocess.run(
            [
                "git",
                "-C",
                str(repo_root),
                "grep",
                "-Il",
                "-F",
                "--",
                needle,
                "--",
                ".",
                *pathspecs,
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                rel = line.strip()
                if rel:
                    found.add(rel)
    return sorted(found)


def _update_package_json(
    path: Path, old_semver: str, new_semver: str, dry_run: bool
) -> bool:
    """Update top-level and root package version fields in package.json / package-lock.json."""
    original = path.read_text(encoding="utf-8")
    updated = re.sub(
        rf'("version"\s*:\s*"){re.escape(old_semver)}"',
        rf'\g<1>{new_semver}"',
        original,
    )
    if updated == original:
        return False
    if not dry_run:
        path.write_text(updated, encoding="utf-8")
    return True


def _update_csproj(path: Path, old_semver: str, new_semver: str, dry_run: bool) -> bool:
    """Update <Version>...</Version> in a .csproj file."""
    original = path.read_text(encoding="utf-8")
    updated = re.sub(
        rf"(<Version>){re.escape(old_semver)}(</Version>)",
        rf"\g<1>{new_semver}\g<2>",
        original,
    )
    if updated == original:
        return False
    if not dry_run:
        path.write_text(updated, encoding="utf-8")
    return True


def _update_conf_py(path: Path, old_ver: str, new_ver: str, dry_run: bool) -> bool:
    """Update `release = 'v...'` or `version = '...'` in Sphinx conf.py."""
    original = path.read_text(encoding="utf-8")
    updated = original.replace(f"v{old_ver}", f"v{new_ver}").replace(old_ver, new_ver)
    if updated == original:
        return False
    if not dry_run:
        path.write_text(updated, encoding="utf-8")
    return True


def _calsemver_core(ver: str) -> str:
    """Return the numeric YYYY.M.D core from a CalSemVer/SemVer version string."""
    match = re.match(r"^(\d+\.\d+\.\d+)", ver.strip())
    return match.group(1) if match else ver.strip()


def _replace_token_guarded(text: str, old: str, new: str) -> str:
    """Replace `old` with `new` without mangling suffixed prereleases (e.g. `2026.12.21-beta.0`)."""
    return re.sub(
        rf"{re.escape(old)}(?![-][0-9A-Za-z]|(?:a|b|rc)\d)",
        lambda _m: new,
        text,
    )


def _replace_version_tokens(
    text: str,
    old_ver: str,
    new_ver: str,
    old_semver: str,
    new_semver: str,
    use_semver: bool,
) -> str:
    """Replace version tokens in text using PEP 440 or SemVer preferences."""
    updated = text
    if use_semver:
        updated = _replace_token_guarded(updated, f"v{old_semver}", f"v{new_semver}")
        updated = _replace_token_guarded(updated, old_semver, new_semver)
    else:
        updated = _replace_token_guarded(updated, f"v{old_ver}", f"v{new_ver}")
        updated = _replace_token_guarded(updated, old_ver, new_ver)
        if old_semver != old_ver:
            updated = _replace_token_guarded(
                updated, f"v{old_semver}", f"v{new_semver}"
            )
            updated = _replace_token_guarded(updated, old_semver, new_semver)
    return updated


def _update_generic_file(
    path: Path,
    old_ver: str,
    new_ver: str,
    old_semver: str,
    new_semver: str,
    use_semver: bool,
    dry_run: bool,
) -> bool:
    """Replace version strings in a text file."""
    original = path.read_text(encoding="utf-8")
    if path.name in ("pyproject.toml", "setup.cfg"):
        # Preserve external package dependency pins (e.g. "purpleair_api>=2026.12.10b0").
        lines: List[str] = []
        for line in original.splitlines(keepends=True):
            if re.search(
                r"(?:>=|<=|~=|\!=|==)\s*v?(?:"
                + re.escape(old_ver)
                + "|"
                + re.escape(old_semver)
                + ")",
                line,
            ):
                lines.append(line)
            else:
                lines.append(
                    _replace_version_tokens(
                        line, old_ver, new_ver, old_semver, new_semver, use_semver
                    )
                )
        updated = "".join(lines)
    else:
        updated = _replace_version_tokens(
            original, old_ver, new_ver, old_semver, new_semver, use_semver
        )

    old_core = _calsemver_core(old_ver)
    new_core = _calsemver_core(new_ver)
    if path.name == "CMakeLists.txt":
        # CMake `project(... VERSION ...)` only accepts numeric major.minor.patch.
        # Normalize both untouched `old_core` and already-replaced prerelease strings.
        cmake_candidates = "|".join(
            sorted(
                {re.escape(v) for v in (old_core, new_ver, new_semver) if v},
                key=len,
                reverse=True,
            )
        )
        updated = re.sub(
            rf"(project\s*\([^)]*\bVERSION\s+)(?:{cmake_candidates})(\b)",
            rf"\g<1>{new_core}\g<2>",
            updated,
        )
    elif path.name == "test_desktop_packaging.py":
        # MSIX versions are strictly 4 numeric components (`YYYY.M.D.0`), never prerelease-suffixed.
        msix_lines: List[str] = []
        for line in updated.splitlines(keepends=True):
            for candidate in (old_core, new_ver, new_semver):
                if candidate and candidate != new_core:
                    line = line.replace(f'"{candidate}.0"', f'"{new_core}.0"').replace(
                        f"'{candidate}.0'", f"'{new_core}.0'"
                    )
            msix_lines.append(line)
        updated = "".join(msix_lines)
    elif path.name == "purpleair-endpoint.test.ts" and old_core != new_core:
        # Keep Matter uint32 numeric softwareVersion (YYYYMMDD) aligned with CalSemVer core.
        old_parts = old_core.split(".")
        new_parts = new_core.split(".")
        if len(old_parts) == 3 and len(new_parts) == 3:
            old_num = (
                f"{int(old_parts[0]):04d}{int(old_parts[1]):02d}{int(old_parts[2]):02d}"
            )
            new_num = (
                f"{int(new_parts[0]):04d}{int(new_parts[1]):02d}{int(new_parts[2]):02d}"
            )
            if old_num != new_num:
                updated = re.sub(rf"\b{old_num}\b", new_num, updated)

    if updated == original:
        return False
    if not dry_run:
        path.write_text(updated, encoding="utf-8")
    return True


def discover_venv_tool(repo_root: Path, tool_name: str) -> Optional[str]:
    """Locate a Python tool (`black`, `sphinx-build`, `pytest`) across standard venvs."""
    search_roots = [repo_root]
    common_res = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
    )
    if common_res.returncode == 0 and common_res.stdout.strip():
        common_parent = (repo_root / common_res.stdout.strip()).resolve().parent
        if common_parent not in search_roots:
            search_roots.append(common_parent)

    for root in search_roots:
        for vname in ("python3.14.venv", "python3.13.venv", "python3.12.venv", ".venv"):
            candidate = root / vname / "bin" / tool_name
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return shutil.which(tool_name)


def run_verification(
    repo_root: Path, config: Dict[str, Any]
) -> Tuple[bool, List[Dict[str, Any]]]:
    """Run optional post-bump verification (black, sphinx -W, and configured commands)."""
    results: List[Dict[str, Any]] = []
    all_ok = True

    conf_py = repo_root / "sphinx_docs_build" / "source" / "conf.py"
    if conf_py.is_file():
        black_bin = discover_venv_tool(repo_root, "black")
        if black_bin:
            res = subprocess.run(
                [black_bin, "--check", str(conf_py)],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
            )
            ok = res.returncode == 0
            all_ok = all_ok and ok
            results.append(
                {
                    "step": "black --check conf.py",
                    "ok": ok,
                    "stderr": res.stderr.strip(),
                }
            )

    for cmd in config.get("verify_commands") or []:
        resolved = list(cmd)
        if resolved and not Path(resolved[0]).is_absolute():
            tool = discover_venv_tool(repo_root, resolved[0])
            if tool:
                resolved[0] = tool
        res = subprocess.run(
            resolved, cwd=str(repo_root), capture_output=True, text=True
        )
        ok = res.returncode == 0
        all_ok = all_ok and ok
        results.append(
            {
                "step": " ".join(cmd),
                "ok": ok,
                "stderr": (res.stderr or res.stdout).strip()[:400],
            }
        )

    return all_ok, results


def bump_repo_version(
    repo_root: Path,
    new_version: str,
    dry_run: bool = False,
    verify: bool = False,
    config_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Bump version across all matching files in `repo_root`."""
    validate_version(new_version)
    config = load_config(repo_root, config_path=config_path)
    old_version, version_source = detect_current_version(repo_root, config)

    # Preserve native format of version_source (SemVer for package.json repos, PEP 440 for Python)
    source_is_npm = version_source.endswith("package.json")
    old_pep440 = to_pep440(old_version)
    new_pep440 = to_pep440(new_version)
    old_semver = to_semver(old_version)
    new_semver = to_semver(new_version)

    primary_old = old_semver if source_is_npm else old_pep440
    primary_new = new_semver if source_is_npm else new_pep440

    excludes = list(DEFAULT_EXCLUDES) + list(config.get("excludes") or [])
    semver_files = set(config.get("semver_files") or [])
    extra_files = list(config.get("extra_files") or [])

    needles = [primary_old, f"v{primary_old}"]
    if old_semver != primary_old:
        needles.extend([old_semver, f"v{old_semver}"])
    if old_pep440 != primary_old:
        needles.extend([old_pep440, f"v{old_pep440}"])

    candidates = set(_git_grep_files(repo_root, needles, excludes))
    for rel in extra_files + list(semver_files) + ["CMakeLists.txt"]:
        if (repo_root / rel).is_file():
            candidates.add(rel)

    modified: List[str] = []
    for rel in sorted(candidates):
        fpath = repo_root / rel
        if not fpath.is_file():
            continue
        is_semver_target = (
            rel in semver_files
            or rel.endswith("package.json")
            or rel.endswith("package-lock.json")
            or rel.endswith(".csproj")
        )
        changed = False
        if rel.endswith("package.json") or rel.endswith("package-lock.json"):
            changed = _update_package_json(fpath, old_semver, new_semver, dry_run)
        elif rel.endswith(".csproj"):
            changed = _update_csproj(fpath, old_semver, new_semver, dry_run)
        elif rel.endswith("conf.py"):
            changed = _update_conf_py(fpath, primary_old, primary_new, dry_run)
        else:
            changed = _update_generic_file(
                fpath,
                primary_old,
                primary_new,
                old_semver,
                new_semver,
                use_semver=is_semver_target,
                dry_run=dry_run,
            )
        if changed:
            modified.append(rel)

    verify_ok = True
    verify_steps: List[Dict[str, Any]] = []
    if verify and not dry_run:
        verify_ok, verify_steps = run_verification(repo_root, config)

    return {
        "repo_root": str(repo_root),
        "version_source": version_source,
        "old_version": primary_old,
        "new_version": primary_new,
        "old_semver": old_semver,
        "new_semver": new_semver,
        "dry_run": dry_run,
        "modified_files": modified,
        "verify_ok": verify_ok,
        "verify_steps": verify_steps,
    }


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Unified CalSemVer/SemVer version bumper for carlkidcrypto repositories."
    )
    parser.add_argument(
        "new_version", help="Target version (e.g. 2026.12.10 or 2026.12.10b0)."
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Preview files that would be modified without writing changes.",
    )
    parser.add_argument(
        "-v",
        "--verify",
        action="store_true",
        help="Run post-bump verification checks after writing changes.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        help="Repository root directory (defaults to git rev-parse --show-toplevel).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        help="Optional path to release_config.json.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON.",
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    if args.repo_root:
        repo_root = args.repo_root.expanduser().resolve()
    else:
        res = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            print(
                "Error: not inside a git repository; pass --repo-root.", file=sys.stderr
            )
            return 2
        repo_root = Path(res.stdout.strip()).resolve()

    try:
        result = bump_repo_version(
            repo_root=repo_root,
            new_version=args.new_version,
            dry_run=args.dry_run,
            verify=args.verify,
            config_path=args.config,
        )
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json_output:
        print(json.dumps(result, indent=2))
    else:
        verb = "[DRY-RUN] Would bump" if result["dry_run"] else "Bumping"
        print(
            f"{verb} version {result['old_version']} -> {result['new_version']} "
            f"(npm/SemVer {result['old_semver']} -> {result['new_semver']}) "
            f"in {len(result['modified_files'])} file(s):"
        )
        for rel in result["modified_files"]:
            print(f"  - {rel}")
        if not result["dry_run"]:
            print(f"\nSuccessfully updated version to {result['new_version']}.")
        for step in result["verify_steps"]:
            status = "PASS" if step["ok"] else "FAIL"
            print(f"[{status}] {step['step']}")
            if not step["ok"] and step["stderr"]:
                print(f"  {step['stderr']}")

    return 0 if result["verify_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
