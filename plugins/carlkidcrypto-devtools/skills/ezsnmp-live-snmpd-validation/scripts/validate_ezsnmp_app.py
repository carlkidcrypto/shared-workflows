#!/usr/bin/env python3
"""One-shot local validation for ezsnmp C++/SWIG Net-SNMP app ports.

Automates the full local quality gate inside an isolated ezsnmp worktree:
  1. Format C++ (clang-format-20) and Python (black) files for <app>.
  2. Regenerate ezsnmp/patches/net-snmp-5.10-patches/<app>-5.10.patch, copy to
     ezsnmp/src/net-snmp-5.10-final-patched/<app>.cpp, and clang-format it.
  3. Build & run test_<app> (and test_<app>_shim if present) under Meson with
     -Db_coverage=true -Dwarning_level=3 -Dwerror=true (matching Docker CI).
  4. Run gcov -r from inside the Meson build dir and report line coverage %.
  5. Run Valgrind memcheck (0 definite/indirect leaks, 0 errors).
  6. Build the SWIG Python extension and run pytest on python_tests/test_<app>.py.
  7. Run strict docutils RST validation on software_requirements.rst.
  8. Clean temporary build artifacts, SWIG outputs, and temp symlinks.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

_APP_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def validate_app_name(app: str) -> str:
    """Validate that *app* is a safe Net-SNMP app identifier (e.g. snmpping)."""
    if not _APP_NAME_RE.fullmatch(app):
        raise ValueError(f"Invalid Net-SNMP app name: {app!r}")
    return app


def _safe_args(cmd: list[str]) -> list[str]:
    for arg in cmd:
        if not isinstance(arg, str) or _CONTROL_CHARS_RE.search(arg):
            raise ValueError(f"Unsafe CLI argument: {arg!r}")
    return cmd


def run_cmd(
    cmd: list[str],
    cwd: Path,
    env: dict[str, str] | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Run *cmd* non-interactively with shell=False."""
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    return subprocess.run(
        _safe_args(cmd),
        cwd=str(cwd),
        env=run_env,
        text=True,
        capture_output=False,
        check=check,
    )


def parse_gcov_summary(stdout: str) -> list[str]:
    """Extract File and Lines executed summary lines from gcov output."""
    return [
        line.strip()
        for line in stdout.splitlines()
        if line.startswith("File ") or line.startswith("Lines executed:")
    ]


def extract_uncovered_lines(gcov_text: str, limit: int = 60) -> list[str]:
    """Return up to *limit* uncovered (#####:) lines from a .gcov file."""
    return [line for line in gcov_text.splitlines() if "#####:" in line][:limit]


def has_shim_target(meson_build_text: str, app: str) -> bool:
    """Return True if cpp_tests/meson.build defines a test_<app>_shim target."""
    return f"test_{app}_shim" in meson_build_text


def regenerate_patch(worktree: Path, app: str, upstream_source_dir: Path) -> None:
    """Generate <app>-5.10.patch, copy patched C++, and clang-format it."""
    orig_c = upstream_source_dir / "apps" / f"{app}.c"
    master_cpp = worktree / "ezsnmp" / "patches" / "master_src" / f"{app}.cpp"
    patch_file = (
        worktree / "ezsnmp" / "patches" / "net-snmp-5.10-patches" / f"{app}-5.10.patch"
    )
    final_cpp = (
        worktree / "ezsnmp" / "src" / "net-snmp-5.10-final-patched" / f"{app}.cpp"
    )

    if not orig_c.is_file():
        raise FileNotFoundError(f"Upstream Net-SNMP source not found: {orig_c}")
    if not master_cpp.is_file():
        raise FileNotFoundError(f"Canonical master_src C++ not found: {master_cpp}")

    proc = subprocess.run(
        _safe_args(
            [
                "diff",
                "-aurw",
                "--label",
                f"a/net-snmp-5.10/apps/{app}.c",
                "--label",
                f"b/net-snmp-5.10/apps/{app}.cpp",
                str(orig_c),
                str(master_cpp),
            ]
        ),
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(f"diff failed ({proc.returncode}): {proc.stderr}")

    patch_file.parent.mkdir(parents=True, exist_ok=True)
    patch_file.write_text(proc.stdout, encoding="utf-8")

    final_cpp.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(master_cpp, final_cpp)
    run_cmd(
        ["clang-format-20", "-i", "--style=file:.clang-format", str(final_cpp)],
        cwd=worktree,
    )


def format_sources(worktree: Path, app: str, black_bin: str) -> None:
    """Run clang-format-20 and black on target files for *app*."""
    cpp_candidates = [
        worktree / "ezsnmp" / "include" / f"{app}.h",
        worktree / "ezsnmp" / "patches" / "master_src" / f"{app}.cpp",
        worktree / "cpp_tests" / f"test_{app}.cpp",
        worktree / "cpp_tests" / f"test_{app}_shim.cpp",
    ]
    cpp_files = [str(p) for p in cpp_candidates if p.is_file()]
    if cpp_files:
        run_cmd(
            ["clang-format-20", "-i", "--style=file:.clang-format", *cpp_files],
            cwd=worktree,
        )

    py_candidates = [
        worktree / "ezsnmp" / "__init__.py",
        worktree / "ezsnmp" / "netsnmp.py",
        worktree / "setup.py",
        worktree / "python_tests" / f"test_{app}.py",
    ]
    py_files = [str(p) for p in py_candidates if p.is_file()]
    if py_files and shutil.which(black_bin) or Path(black_bin).is_file():
        run_cmd([black_bin, *py_files], cwd=worktree)


def check_rst_file(rst_path: Path) -> None:
    """Validate an RST file strictly using docutils (halt on warnings)."""
    import docutils.core  # pylint: disable=import-outside-toplevel

    err = io.StringIO()
    src = rst_path.read_text(encoding="utf-8")
    docutils.core.publish_parts(
        src,
        writer_name="html",
        settings_overrides={"warning_stream": err, "halt_level": 2},
    )
    warnings_out = err.getvalue().strip()
    if warnings_out:
        raise RuntimeError(f"RST warnings in {rst_path}:\n{warnings_out}")


def cleanup_artifacts(worktree: Path, build_dir: Path, created_symlink: bool) -> None:
    """Remove temporary build directories, SWIG outputs, and temp symlinks."""
    for rel in (
        build_dir,
        worktree / "build",
        worktree / "ezsnmp.egg-info",
        worktree / ".pytest_cache",
        worktree / "python_tests" / "__pycache__",
        worktree / "ezsnmp" / "__pycache__",
    ):
        if rel.is_dir():
            shutil.rmtree(rel, ignore_errors=True)

    for so_file in (worktree / "ezsnmp").glob("_*.so"):
        so_file.unlink(missing_ok=True)
    for swig_cpp in (worktree / "ezsnmp" / "src").glob("ezsnmp_*.cpp"):
        swig_cpp.unlink(missing_ok=True)
    for swig_py in (
        "datatypes.py",
        "exceptionsbase.py",
        "netsnmpbase.py",
        "sessionbase.py",
    ):
        (worktree / "ezsnmp" / swig_py).unlink(missing_ok=True)

    if created_symlink:
        symlink_path = worktree / "third_party" / "net-snmp-install"
        if symlink_path.is_symlink():
            symlink_path.unlink()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Validate an ezsnmp Net-SNMP C++/SWIG app port locally."
    )
    parser.add_argument(
        "--worktree", required=True, type=Path, help="Path to ezsnmp worktree"
    )
    parser.add_argument(
        "--app", required=True, help="Net-SNMP app name (e.g. snmpping)"
    )
    parser.add_argument(
        "--upstream-netsnmp-dir",
        type=Path,
        default=Path("/home/carlkidcrypto/Github/ezsnmp/ezsnmp/patches/net-snmp-5.10"),
        help="Path to clean upstream net-snmp-5.10 directory for patch diffing",
    )
    parser.add_argument(
        "--prebuilt-netsnmp",
        type=Path,
        default=None,
        help="Optional path to prebuilt third_party/net-snmp-install prefix to symlink",
    )
    parser.add_argument(
        "--venv",
        type=Path,
        default=Path("/home/carlkidcrypto/Github/ezsnmp/python3.12.venv"),
        help="Python virtualenv containing black, pytest, and docutils",
    )
    parser.add_argument(
        "--skip-patch", action="store_true", help="Skip 5.10 patch regeneration"
    )
    parser.add_argument(
        "--skip-valgrind", action="store_true", help="Skip Valgrind memcheck"
    )
    parser.add_argument(
        "--skip-python", action="store_true", help="Skip SWIG build and pytest"
    )
    parser.add_argument(
        "--show-uncovered",
        action="store_true",
        help="Print uncovered #####: gcov lines",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    app = validate_app_name(args.app)
    worktree = args.worktree.resolve()
    venv_bin = args.venv / "bin"
    python_bin = (
        str(venv_bin / "python3")
        if (venv_bin / "python3").is_file()
        else sys.executable
    )
    pytest_bin = (
        str(venv_bin / "pytest") if (venv_bin / "pytest").is_file() else "pytest"
    )
    black_bin = str(venv_bin / "black") if (venv_bin / "black").is_file() else "black"

    build_dir = worktree / "cpp_tests" / f"build-validate-{app}"
    created_symlink = False
    extra_env: dict[str, str] = {}

    try:
        format_sources(worktree, app, black_bin)
        if not args.skip_patch:
            regenerate_patch(worktree, app, args.upstream_netsnmp_dir)

        if args.prebuilt_netsnmp and args.prebuilt_netsnmp.is_dir():
            symlink_path = worktree / "third_party" / "net-snmp-install"
            if not symlink_path.exists():
                symlink_path.symlink_to(args.prebuilt_netsnmp.resolve())
                created_symlink = True
            prefix = args.prebuilt_netsnmp.resolve()
            extra_env["PKG_CONFIG_PATH"] = (
                f"{prefix / 'lib' / 'pkgconfig'}:{os.environ.get('PKG_CONFIG_PATH', '')}"
            )
            extra_env["LD_LIBRARY_PATH"] = (
                f"{prefix / 'lib'}:{os.environ.get('LD_LIBRARY_PATH', '')}"
            )
            extra_env["EZSNMP_NETSNMP_CONFIG"] = str(prefix / "bin" / "net-snmp-config")

        if build_dir.exists():
            shutil.rmtree(build_dir)

        run_cmd(
            [
                "meson",
                "setup",
                str(build_dir),
                str(worktree / "cpp_tests"),
                "-Db_coverage=true",
                "-Dwarning_level=3",
                "-Dwerror=true",
            ],
            cwd=worktree,
            env=extra_env,
        )

        meson_text = (worktree / "cpp_tests" / "meson.build").read_text(
            encoding="utf-8"
        )
        targets = [f"test_{app}"]
        if has_shim_target(meson_text, app):
            targets.append(f"test_{app}_shim")

        run_cmd(["ninja", "-C", str(build_dir), *targets], cwd=worktree, env=extra_env)
        for target in targets:
            run_cmd([str(build_dir / target)], cwd=worktree, env=extra_env)

        gcno = (
            build_dir
            / "libezsnmp_shared_objs.a.p"
            / f".._ezsnmp_src_net-snmp-5.10-final-patched_{app}.cpp.gcno"
        )
        if gcno.is_file():
            gcov_proc = subprocess.run(
                _safe_args(["gcov", "-r", str(gcno.relative_to(build_dir))]),
                cwd=str(build_dir),
                text=True,
                capture_output=True,
                check=False,
            )
            print("=== GCOV SUMMARY ===")
            for line in parse_gcov_summary(gcov_proc.stdout):
                print(line)
            gcov_file = build_dir / f"{app}.cpp.gcov"
            if args.show_uncovered and gcov_file.is_file():
                print(f"=== UNCOVERED LINES ({app}.cpp) ===")
                for line in extract_uncovered_lines(
                    gcov_file.read_text(encoding="utf-8")
                ):
                    print(line)

        if not args.skip_valgrind:
            for target in targets:
                run_cmd(
                    [
                        "valgrind",
                        "--tool=memcheck",
                        "--leak-check=full",
                        "--show-leak-kinds=definite,indirect",
                        "--errors-for-leak-kinds=definite,indirect",
                        "--error-exitcode=1",
                        str(build_dir / target),
                    ],
                    cwd=worktree,
                    env=extra_env,
                )

        if not args.skip_python:
            run_cmd(
                [python_bin, "setup.py", "build_ext", "--inplace"],
                cwd=worktree,
                env=extra_env,
            )
            py_test = worktree / "python_tests" / f"test_{app}.py"
            if py_test.is_file():
                run_cmd([pytest_bin, "-v", str(py_test)], cwd=worktree, env=extra_env)

        rst_file = (
            worktree / "sphinx_docs_build" / "source" / "software_requirements.rst"
        )
        if rst_file.is_file():
            check_rst_file(rst_file)
            print("docutils strict RST check OK")
    finally:
        cleanup_artifacts(worktree, build_dir, created_symlink)

    run_cmd(["git", "status", "-sb"], cwd=worktree)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
