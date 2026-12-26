#!/usr/bin/env python3
"""Bundle and relocate native shared libraries so SWIG language packages are self-contained.

Supports Python, JavaScript (Node.js N-API), C# (.NET), and Go (cgo) native artifacts across:
- Linux: ``$ORIGIN`` RPATH rewriting via ``patchelf``
- macOS: ``@loader_path`` install-name rewriting via ``install_name_tool`` + ad-hoc ``codesign``
- Windows: transitive side-by-side DLL bundling and PE import verification

Can be invoked directly with CLI flags or wrapped in a minimal per-repository shim using
``--project`` presets and/or explicit ``--search-dir``, ``--env-var``, and ``--lib-name`` options.
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

MACOS_SYSTEM_PREFIXES = (
    "/usr/lib/",
    "/System/Library/",
    "/Library/Frameworks/Python.framework/",
    "/Applications/Xcode.app/",
)

LINUX_SYSTEM_LIB_PREFIXES = (
    "linux-vdso.so",
    "ld-linux",
    "ld-musl",
    "libc.so",
    "libm.so",
    "libdl.so",
    "libpthread.so",
    "librt.so",
    "libresolv.so",
    "libutil.so",
    "libnsl.so",
    "libgcc_s.so",
    "libstdc++.so",
    "libpython",
)

WINDOWS_SYSTEM_DLL_PREFIXES = (
    "kernel32.dll",
    "user32.dll",
    "advapi32.dll",
    "ws2_32.dll",
    "iphlpapi.dll",
    "crypt32.dll",
    "bcrypt.dll",
    "secur32.dll",
    "shell32.dll",
    "ole32.dll",
    "ucrtbase.dll",
    "vcruntime",
    "msvcp",
    "api-ms-win-",
    "python3",
    "node.exe",
)

COMMON_ENV_VARS = ("DYLD_LIBRARY_PATH", "LD_LIBRARY_PATH")

COMMON_UNIX_STD_DIRS = (
    Path("/opt/homebrew/lib"),
    Path("/opt/homebrew/opt/openssl@3/lib"),
    Path("/usr/local/lib"),
)

COMMON_WINDOWS_STD_DIRS = (
    Path("C:/vcpkg/installed/x64-windows/bin"),
    Path("C:/vcpkg/installed/arm64-windows/bin"),
    Path("C:/vcpkg/installed/x86-windows/bin"),
    Path(r"C:\Program Files\OpenSSL\bin"),
    Path(r"C:\Program Files\OpenSSL-Win64\bin"),
    Path(r"C:\OpenSSL-Win64\bin"),
)


@dataclass(frozen=True)
class ProjectPreset:
    """Per-project defaults for runtime library discovery."""

    env_vars: tuple[str, ...] = ()
    homebrew_libs: tuple[str, ...] = ()
    windows_std_dirs: tuple[Path, ...] = ()


PROJECT_PRESETS: dict[str, ProjectPreset] = {
    "ezsnmp_data_logger": ProjectPreset(
        env_vars=("EZSNMP_NETSNMP_BIN_DIR", "EZSNMP_OPENSSL_BIN_DIR"),
        homebrew_libs=("net-snmp", "openssl@3"),
        windows_std_dirs=(
            Path("C:/ezsnmp-netsnmp-dist/x64/bin/release"),
            Path("C:/ezsnmp-netsnmp-dist/AMD64/bin/release"),
            Path("C:/ezsnmp-netsnmp-dist/ARM64/bin/release"),
            Path("C:/ezsnmp-netsnmp-dist/x86/bin/release"),
        ),
    ),
    "purpleair_data_logger": ProjectPreset(
        env_vars=("PURPLEAIR_CURL_BIN_DIR",),
        homebrew_libs=("curl", "openssl@3"),
        windows_std_dirs=(),
    ),
}


def _macos_list_deps(binary: Path) -> list[str]:
    res = subprocess.run(
        ["otool", "-L", str(binary)],
        capture_output=True,
        text=True,
        check=True,
    )
    deps: list[str] = []
    for idx, line in enumerate(res.stdout.splitlines()):
        if idx == 0:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        deps.append(stripped.split(" (", 1)[0].strip())
    return deps


def _macos_is_external_dep(dep: str, own_path: Path) -> bool:
    if dep == str(own_path) or (
        Path(dep).name == own_path.name and not dep.startswith("/")
    ):
        return False
    if dep.startswith(("@loader_path", "@executable_path", "@rpath/Python")):
        return False
    if dep.startswith(MACOS_SYSTEM_PREFIXES):
        return False
    return dep.startswith("/") or dep.startswith("@rpath/")


def _macos_resolve_dep(dep: str, search_dirs: list[Path]) -> Path | None:
    if dep.startswith("/"):
        candidate = Path(dep)
        if candidate.is_file():
            return candidate.resolve()
    name = Path(dep).name
    for directory in search_dirs:
        candidate = directory / name
        if candidate.is_file():
            return candidate.resolve()
    return None


def _codesign_adhoc(target: Path) -> None:
    codesign_bin = shutil.which("codesign")
    if codesign_bin:
        subprocess.run(
            [codesign_bin, "--force", "--sign", "-", str(target)],
            capture_output=True,
            text=True,
            check=False,
        )


def _macos_discover_and_copy(
    artifact: Path,
    libs_dir: Path,
    search_dirs: list[Path],
) -> None:
    queue: deque[Path] = deque([artifact])
    visited: set[Path] = set()

    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)

        for dep in _macos_list_deps(current):
            if not _macos_is_external_dep(dep, current):
                continue
            resolved = _macos_resolve_dep(dep, search_dirs)
            if resolved is None:
                continue
            dest_path = libs_dir / Path(dep).name
            if not dest_path.exists():
                shutil.copy2(resolved, dest_path)
                dest_path.chmod(dest_path.stat().st_mode | stat.S_IWUSR | stat.S_IXUSR)
                queue.append(dest_path)


def _macos_rewrite_deps(binary: Path, libs_dir: Path, loader_prefix: str) -> None:
    binary.chmod(binary.stat().st_mode | stat.S_IWUSR)
    for dep in _macos_list_deps(binary):
        cand = libs_dir / Path(dep).name
        if _macos_is_external_dep(dep, binary) and cand.is_file():
            subprocess.run(
                [
                    "install_name_tool",
                    "-change",
                    dep,
                    f"{loader_prefix}/{cand.name}",
                    str(binary),
                ],
                check=True,
            )


def _bundle_macos(
    artifact: Path,
    libs_dir: Path,
    search_dirs: list[Path],
) -> list[str]:
    libs_dir.mkdir(parents=True, exist_ok=True)
    rel_libs = os.path.relpath(libs_dir, artifact.parent)
    loader_prefix = "@loader_path" if rel_libs == "." else f"@loader_path/{rel_libs}"

    _macos_discover_and_copy(artifact, libs_dir, search_dirs)

    for bundled_lib in sorted(libs_dir.glob("*.dylib")):
        bundled_lib.chmod(bundled_lib.stat().st_mode | stat.S_IWUSR)
        subprocess.run(
            [
                "install_name_tool",
                "-id",
                f"@loader_path/{bundled_lib.name}",
                str(bundled_lib),
            ],
            check=True,
        )
        _macos_rewrite_deps(bundled_lib, libs_dir, "@loader_path")
        _codesign_adhoc(bundled_lib)

    _macos_rewrite_deps(artifact, libs_dir, loader_prefix)
    _codesign_adhoc(artifact)

    return sorted(p.name for p in libs_dir.glob("*.dylib"))


def _linux_list_deps(binary: Path, clean_env: bool = False) -> list[tuple[str, str]]:
    env = dict(os.environ)
    if clean_env:
        env.pop("LD_LIBRARY_PATH", None)
    res = subprocess.run(
        ["ldd", str(binary)],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    pairs: list[tuple[str, str]] = []
    for line in res.stdout.splitlines():
        stripped = line.strip()
        if "=>" in stripped:
            left, right = stripped.split("=>", 1)
            soname = left.strip()
            resolved = right.strip().split(" (", 1)[0].strip()
            pairs.append((soname, resolved))
    return pairs


def _linux_is_system_lib(soname: str) -> bool:
    return any(soname.startswith(prefix) for prefix in LINUX_SYSTEM_LIB_PREFIXES)


def _bundle_linux(artifact: Path, libs_dir: Path) -> list[str]:
    libs_dir.mkdir(parents=True, exist_ok=True)
    rel_libs = os.path.relpath(libs_dir, artifact.parent)
    rpath_expr = "$ORIGIN" if rel_libs == "." else f"$ORIGIN/{rel_libs}"

    for soname, resolved in _linux_list_deps(artifact):
        if _linux_is_system_lib(soname) or not resolved or resolved == "not found":
            continue
        src = Path(resolved)
        if src.is_file():
            dest = libs_dir / soname
            if not dest.exists():
                shutil.copy2(src.resolve(), dest)
                dest.chmod(0o755)

    patchelf_bin = shutil.which("patchelf")
    if patchelf_bin:
        for bundled in sorted(libs_dir.glob("*.so*")):
            subprocess.run(
                [patchelf_bin, "--set-rpath", "$ORIGIN", str(bundled)],
                check=True,
            )
        subprocess.run(
            [patchelf_bin, "--set-rpath", rpath_expr, str(artifact)],
            check=True,
        )

    return sorted(p.name for p in libs_dir.glob("*.so*"))


def _pe_extract_dll_imports(binary: Path) -> list[str]:
    data = binary.read_bytes()
    valid_chars = set(
        b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-"
    )
    matches: set[str] = set()
    offset = 0
    lower_data = data.lower()
    needle = b".dll"
    while True:
        idx = lower_data.find(needle, offset)
        if idx == -1:
            break
        start = idx
        while start > 0 and data[start - 1] in valid_chars:
            start -= 1
        raw_name = data[start : idx + 4]
        if len(raw_name) > 4:
            matches.add(raw_name.decode("ascii", errors="ignore"))
        offset = idx + 4

    names: list[str] = []
    own_lower = binary.name.lower()
    for name in sorted(matches):
        low = name.lower()
        if low == own_lower:
            continue
        if any(low.startswith(prefix) for prefix in WINDOWS_SYSTEM_DLL_PREFIXES):
            continue
        names.append(name)
    return names


def _windows_resolve_dll(dll_name: str, search_dirs: list[Path]) -> Path | None:
    low = dll_name.lower()
    for sdir in search_dirs:
        if not sdir.is_dir():
            continue
        cand = sdir / dll_name
        if cand.is_file():
            return cand.resolve()
        for entry in sdir.iterdir():
            if entry.is_file() and entry.name.lower() == low:
                return entry.resolve()
    return None


def _dedupe_dirs(dirs: list[Path]) -> list[Path]:
    deduped: list[Path] = []
    seen: set[Path] = set()
    for directory in dirs:
        key = directory.resolve() if directory.exists() else directory
        if key not in seen:
            seen.add(key)
            deduped.append(directory)
    return deduped


def _bundle_windows(
    artifact: Path,
    libs_dir: Path,
    search_dirs: list[Path],
) -> list[str]:
    libs_dir.mkdir(parents=True, exist_ok=True)
    effective_search_dirs = _dedupe_dirs([libs_dir, artifact.parent, *search_dirs])

    copied: set[str] = set()
    queue: deque[Path] = deque([artifact])
    visited: set[Path] = set()

    while queue:
        current = queue.popleft()
        current_key = current.resolve() if current.exists() else current
        if current_key in visited:
            continue
        visited.add(current_key)

        for dll_name in _pe_extract_dll_imports(current):
            resolved = _windows_resolve_dll(dll_name, effective_search_dirs)
            if resolved is None:
                continue
            dest = libs_dir / resolved.name
            if not dest.exists():
                shutil.copy2(resolved, dest)
            copied.add(dest.name)
            dest_key = dest.resolve()
            if dest_key not in visited:
                queue.append(dest)

    return sorted(copied)


def _collect_verify_targets(artifact: Path, libs_dir: Path | None) -> list[Path]:
    targets = [artifact]
    if libs_dir and libs_dir.is_dir():
        for entry in sorted(libs_dir.iterdir()):
            if entry.is_file() and (
                entry.suffix in (".dylib", ".dll", ".so") or ".so." in entry.name
            ):
                targets.append(entry)
    return targets


def _verify_macos(
    targets: list[Path],
) -> tuple[list[dict[str, str]], dict[str, list[str]]]:
    external: list[dict[str, str]] = []
    inspected: dict[str, list[str]] = {}
    for target in targets:
        deps = _macos_list_deps(target)
        inspected[target.name] = deps
        for dep in deps:
            if _macos_is_external_dep(dep, target):
                external.append({"binary": target.name, "dependency": dep})
    return external, inspected


def _verify_linux(
    targets: list[Path],
    libs_dir: Path | None,
) -> tuple[list[dict[str, str]], dict[str, list[str]]]:
    external: list[dict[str, str]] = []
    inspected: dict[str, list[str]] = {}
    resolved_libs_dir = libs_dir.resolve() if libs_dir else None
    for target in targets:
        deps_pairs = _linux_list_deps(target, clean_env=True)
        inspected[target.name] = [f"{k} => {v}" for k, v in deps_pairs]
        for soname, resolved in deps_pairs:
            if _linux_is_system_lib(soname):
                continue
            if resolved == "not found":
                external.append({"binary": target.name, "dependency": soname})
            elif resolved_libs_dir and not Path(resolved).resolve().is_relative_to(
                resolved_libs_dir
            ):
                external.append({"binary": target.name, "dependency": resolved})
    return external, inspected


def _verify_windows(
    targets: list[Path],
    artifact: Path,
    libs_dir: Path | None,
) -> tuple[list[dict[str, str]], dict[str, list[str]]]:
    external: list[dict[str, str]] = []
    inspected: dict[str, list[str]] = {}
    available_dlls: set[str] = set()
    for directory in (libs_dir, artifact.parent):
        if directory and directory.is_dir():
            for entry in directory.iterdir():
                if entry.is_file() and entry.suffix.lower() == ".dll":
                    available_dlls.add(entry.name.lower())
    for target in targets:
        dlls = _pe_extract_dll_imports(target)
        inspected[target.name] = dlls
        for dll in dlls:
            if dll.lower() not in available_dlls:
                external.append({"binary": target.name, "dependency": dll})
    return external, inspected


def verify_self_contained(
    artifact: Path,
    libs_dir: Path | None = None,
) -> dict[str, object]:
    """Verify that artifact and all bundled runtime libraries have zero external non-OS deps."""
    targets = _collect_verify_targets(artifact, libs_dir)

    if sys.platform == "darwin":
        external, inspected = _verify_macos(targets)
    elif sys.platform.startswith("linux"):
        external, inspected = _verify_linux(targets, libs_dir)
    else:
        external, inspected = _verify_windows(targets, artifact, libs_dir)

    return {
        "ok": len(external) == 0,
        "artifact": str(artifact),
        "libs_dir": str(libs_dir) if libs_dir else "",
        "external_dependencies": external,
        "inspected": inspected,
    }


def collect_search_dirs(
    extra_search_dirs: list[Path] | None = None,
    project: str | None = None,
    lib_names: list[str] | None = None,
    extra_env_vars: list[str] | None = None,
) -> list[Path]:
    """Collect deduplicated runtime library search directories for the current platform."""
    preset = PROJECT_PRESETS.get(project or "", ProjectPreset())
    search_dirs: list[Path] = list(extra_search_dirs or [])

    env_vars = (*preset.env_vars, *(extra_env_vars or ()), *COMMON_ENV_VARS)
    for env_key in env_vars:
        raw = os.environ.get(env_key, "")
        for part in raw.split(os.pathsep):
            if part and Path(part).is_dir():
                search_dirs.append(Path(part).resolve())

    unix_candidates: list[Path] = list(COMMON_UNIX_STD_DIRS)
    for lib_name in (*preset.homebrew_libs, *(lib_names or ())):
        unix_candidates.append(Path(f"/opt/homebrew/opt/{lib_name}/lib"))
        unix_candidates.append(Path(f"/usr/local/opt/{lib_name}/lib"))
    for std_dir in unix_candidates:
        if std_dir.is_dir():
            search_dirs.append(std_dir)

    if sys.platform == "win32":
        win_candidates: list[Path] = []
        vcpkg_root = os.environ.get("VCPKG_ROOT", "").strip()
        if vcpkg_root:
            for triplet in ("x64-windows", "arm64-windows", "x86-windows"):
                win_candidates.append(Path(vcpkg_root) / "installed" / triplet / "bin")
        win_candidates.extend(preset.windows_std_dirs)
        win_candidates.extend(COMMON_WINDOWS_STD_DIRS)
        for std_dir in win_candidates:
            if std_dir.is_dir():
                search_dirs.append(std_dir.resolve())

    return _dedupe_dirs(search_dirs)


def _default_libs_dir(artifact: Path) -> Path:
    if sys.platform == "darwin":
        return artifact.parent / ".dylibs"
    if sys.platform.startswith("linux"):
        return artifact.parent / "libs"
    return artifact.parent


def bundle_artifact(
    artifact: Path,
    libs_dir: Path | None = None,
    extra_search_dirs: list[Path] | None = None,
    project: str | None = None,
    lib_names: list[str] | None = None,
    extra_env_vars: list[str] | None = None,
) -> dict[str, object]:
    """Bundle non-OS native libraries for artifact and verify self-containment."""
    artifact = artifact.resolve()
    if not artifact.is_file():
        raise FileNotFoundError(f"Native artifact not found: {artifact}")

    resolved_libs_dir = (libs_dir or _default_libs_dir(artifact)).resolve()
    search_dirs = collect_search_dirs(
        extra_search_dirs=extra_search_dirs,
        project=project,
        lib_names=lib_names,
        extra_env_vars=extra_env_vars,
    )

    if sys.platform == "darwin":
        bundled = _bundle_macos(artifact, resolved_libs_dir, search_dirs)
    elif sys.platform.startswith("linux"):
        bundled = _bundle_linux(artifact, resolved_libs_dir)
    else:
        bundled = _bundle_windows(artifact, resolved_libs_dir, search_dirs)

    report = verify_self_contained(artifact, resolved_libs_dir)
    report["bundled_libraries"] = bundled
    return report


def _resolve_cli_path(raw: str, repo_root: Path | None) -> Path:
    path = Path(raw)
    if not path.is_absolute() and repo_root is not None:
        return (repo_root / path).resolve()
    return path.resolve()


def main(
    argv: list[str] | None = None,
    default_project: str | None = None,
) -> int:
    """CLI entrypoint for bundling and verifying self-contained native artifacts."""
    parser = argparse.ArgumentParser(
        description="Bundle and verify self-contained native libraries for SWIG packages."
    )
    parser.add_argument(
        "artifact", help="Path to compiled native binary (.so/.dylib/.dll/.node)"
    )
    parser.add_argument(
        "--project",
        default=default_project or "",
        help="Optional project preset (e.g. ezsnmp_data_logger, purpleair_data_logger)",
    )
    parser.add_argument(
        "--package-name",
        default="",
        help="Optional package name label included in report metadata",
    )
    parser.add_argument(
        "--lib-name",
        action="append",
        default=[],
        help="Additional Homebrew/system library formula name to search (repeatable)",
    )
    parser.add_argument(
        "--env-var",
        action="append",
        default=[],
        help="Additional environment variable name containing library directories (repeatable)",
    )
    parser.add_argument(
        "--repo-root",
        default="",
        help="Optional repository root used to resolve relative CLI paths",
    )
    parser.add_argument(
        "--libs-dir", default="", help="Directory to store bundled shared libs"
    )
    parser.add_argument(
        "--search-dir",
        action="append",
        default=[],
        help="Additional directory to search for runtime libraries (repeatable)",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Only verify self-containment without modifying files",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON report")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve() if args.repo_root else None
    artifact = _resolve_cli_path(args.artifact, repo_root)
    libs_dir = _resolve_cli_path(args.libs_dir, repo_root) if args.libs_dir else None
    extra_dirs = [_resolve_cli_path(p, repo_root) for p in args.search_dir]
    project_key = args.project or args.package_name or None

    if args.verify_only:
        report = verify_self_contained(artifact, libs_dir)
    else:
        report = bundle_artifact(
            artifact,
            libs_dir=libs_dir,
            extra_search_dirs=extra_dirs,
            project=project_key,
            lib_names=args.lib_name,
            extra_env_vars=args.env_var,
        )

    if args.package_name:
        report["package_name"] = args.package_name

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        status = "SELF-CONTAINED" if report["ok"] else "EXTERNAL-DEPS-FOUND"
        print(f"[{status}] {artifact}")
        for bundled_name in report.get("bundled_libraries", []):
            print(f"  bundled: {bundled_name}")
        for ext in report.get("external_dependencies", []):
            print(
                f"  EXTERNAL: {ext['binary']} -> {ext['dependency']}",
                file=sys.stderr,
            )

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
