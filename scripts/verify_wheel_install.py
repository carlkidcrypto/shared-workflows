#!/usr/bin/env python3
"""Verify installed binary wheels in a clean environment without source-tree shadowing.

Supports ``ezsnmp`` and ``ezsnmp-data-logger`` (explicitly via ``--package`` or
auto-detected from ``--repo-root`` / installed distributions).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


def _scrub_sys_path(repo_root: Path | None) -> None:
    """Remove CWD and repo_root entries from sys.path to prevent source shadowing."""
    resolved_cwd = Path.cwd().resolve()
    resolved_root = repo_root.resolve() if repo_root is not None else None
    cleaned: list[str] = []
    for entry in sys.path:
        if entry in ("", "."):
            continue
        try:
            entry_path = Path(entry).resolve()
        except OSError:
            cleaned.append(entry)
            continue
        if entry_path == resolved_cwd:
            continue
        if resolved_root is not None and entry_path == resolved_root:
            continue
        cleaned.append(entry)
    sys.path[:] = cleaned


def assert_installed_from_site_packages(
    module: Any,
    label: str,
    repo_root: Path | None = None,
) -> Path:
    """Assert that *module* was imported from site-packages/dist-packages, not repo_root."""
    module_file = getattr(module, "__file__", None)
    if not module_file:
        raise AssertionError(f"{label} has no __file__; cannot verify install path")
    resolved_file = Path(module_file).resolve()
    if repo_root is not None:
        resolved_root = repo_root.resolve()
        try:
            resolved_file.relative_to(resolved_root)
        except ValueError:
            pass
        else:
            raise AssertionError(
                f"{label} was imported from source tree ({resolved_file}) "
                f"instead of site-packages"
            )
    parts_lower = {part.lower() for part in resolved_file.parts}
    if "site-packages" not in parts_lower and "dist-packages" not in parts_lower:
        raise AssertionError(
            f"{label} was not imported from site-packages/dist-packages: {resolved_file}"
        )
    return resolved_file


def _verify_expected_version(
    dist_name: str,
    expected_version: str | None,
    module_version: str | None = None,
) -> str:
    """Verify installed distribution metadata matches *expected_version* when given."""
    installed_version = importlib.metadata.version(dist_name)
    if expected_version and installed_version != expected_version:
        raise AssertionError(
            f"{dist_name} version mismatch: installed {installed_version!r} != "
            f"expected {expected_version!r}"
        )
    if (
        module_version is not None
        and expected_version
        and module_version != expected_version
    ):
        raise AssertionError(
            f"{dist_name} module version mismatch: {module_version!r} != "
            f"expected {expected_version!r}"
        )
    return installed_version


def _verify_ezsnmp_core(ezsnmp_module: Any, repo_root: Path | None) -> None:
    """Verify ezsnmp SWIG extensions, symbols, ParseError, and unreachable target error."""
    for ext_name in ("_datatypes", "_exceptionsbase", "_netsnmpbase", "_sessionbase"):
        ext_mod = importlib.import_module(f"ezsnmp.{ext_name}")
        assert_installed_from_site_packages(ext_mod, f"ezsnmp.{ext_name}", repo_root)

    for symbol in ("Session", "Result", "ParseError", "TimeoutError"):
        if not hasattr(ezsnmp_module, symbol):
            raise AssertionError(f"ezsnmp missing expected symbol: {symbol}")

    sessionbase_mod = importlib.import_module("ezsnmp.sessionbase")
    if not hasattr(sessionbase_mod, "SessionBase"):
        raise AssertionError("ezsnmp.sessionbase missing expected symbol: SessionBase")

    session = ezsnmp_module.Session(hostname="localhost", version="3")
    if session is None:
        raise AssertionError("ezsnmp.Session returned None")

    parse_error_cls = ezsnmp_module.ParseError
    try:
        ezsnmp_module.Session(hostname="localhost", version="999").get(
            "1.3.6.1.2.1.1.1.0"
        )
    except parse_error_cls:
        pass
    else:
        raise AssertionError("Expected ezsnmp.ParseError for invalid version='999'")

    timeout_errors = tuple(
        cls
        for cls in (
            getattr(ezsnmp_module, "TimeoutError", None),
            getattr(ezsnmp_module, "ConnectionError", None),
        )
        if cls is not None
    )
    try:
        unreachable = ezsnmp_module.Session(
            hostname="127.0.0.1",
            port_number="19999",
            version="2c",
            community="public",
            timeout="0.2",
            retries="0",
        )
        unreachable.get("1.3.6.1.2.1.1.1.0")
    except timeout_errors:
        pass


def verify_ezsnmp(
    expected_version: str | None = None, repo_root: Path | None = None
) -> None:
    """Verify an installed ezsnmp wheel."""
    ezsnmp_mod = importlib.import_module("ezsnmp")
    mod_path = assert_installed_from_site_packages(ezsnmp_mod, "ezsnmp", repo_root)
    installed = _verify_expected_version(
        "ezsnmp",
        expected_version,
        getattr(ezsnmp_mod, "__version__", None),
    )
    _verify_ezsnmp_core(ezsnmp_mod, repo_root)
    print(f"Verified ezsnmp {installed} from {mod_path}")


def _verify_data_logger_gui_assets(pkg_dir: Path) -> None:
    """Verify bundled GUI static assets exist inside the installed package."""
    expected_assets = (
        pkg_dir / "gui" / "locale.json",
        pkg_dir / "gui" / "static" / "index.html",
        pkg_dir / "gui" / "static" / "app.js",
        pkg_dir / "gui" / "static" / "styles.css",
    )
    for asset in expected_assets:
        if not asset.is_file():
            raise AssertionError(f"Missing bundled GUI asset: {asset}")


def _verify_data_logger_sinks(mod: Any) -> None:
    """Verify config generation, validation, parsing, and SQLite3/CSV/JSONL sinks."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        for fmt, ext in (("sqlite3", "db"), ("csv", "csv"), ("jsonl", "jsonl")):
            if hasattr(mod, "generate_template_config_json"):
                cfg_raw = mod.generate_template_config_json()
                cfg = json.loads(cfg_raw) if isinstance(cfg_raw, str) else dict(cfg_raw)
            else:
                cfg = {}
            if fmt == "sqlite3":
                sink: dict[str, Any] = {
                    "type": "sqlite3",
                    "enabled": True,
                    "path": str(tmp_path / f"test_sink.{ext}"),
                }
            else:
                sink_dir = tmp_path / fmt
                sink_dir.mkdir(parents=True, exist_ok=True)
                sink = {
                    "type": fmt,
                    "enabled": True,
                    "dir": str(sink_dir),
                }
            cfg["sinks"] = [sink]
            cfg_json = json.dumps(cfg)
            cfg_path = tmp_path / f"config_{fmt}.json"
            cfg_path.write_text(cfg_json, encoding="utf-8")

            if hasattr(mod, "validate_config"):
                report = mod.validate_config(cfg_json)
                if hasattr(report, "valid") and not report.valid:
                    raise AssertionError(
                        f"validate_config failed for {fmt}: {getattr(report, 'errors', report)}"
                    )
            if hasattr(mod, "validate_config_file"):
                file_report = mod.validate_config_file(str(cfg_path))
                if hasattr(file_report, "valid") and not file_report.valid:
                    raise AssertionError(
                        f"validate_config_file failed for {fmt}: {getattr(file_report, 'errors', file_report)}"
                    )
            parsed_cfg = None
            if hasattr(mod, "parse_config"):
                parsed_cfg = mod.parse_config(cfg_json)
            if hasattr(mod, "parse_config_file"):
                mod.parse_config_file(str(cfg_path))
            if hasattr(mod, "DataLogger"):
                logger = mod.DataLogger(
                    parsed_cfg if parsed_cfg is not None else cfg_json
                )
                if logger is None:
                    raise AssertionError(f"DataLogger returned None for {fmt}")

        if hasattr(mod, "probe_json"):
            try:
                mod.probe_json("127.0.0.1", 19999, "2c", "public", "1.3.6.1.2.1.1.1.0")
            except Exception:
                # Unreachable localhost port is expected to fail/timeout cleanly without crashing.
                pass


def verify_ezsnmp_data_logger(
    expected_version: str | None = None,
    repo_root: Path | None = None,
) -> None:
    """Verify an installed ezsnmp-data-logger wheel and its transitive ezsnmp dependency."""
    dl_mod = importlib.import_module("ezsnmp_data_logger")
    mod_path = assert_installed_from_site_packages(
        dl_mod, "ezsnmp_data_logger", repo_root
    )
    mod_ver = dl_mod.version() if callable(getattr(dl_mod, "version", None)) else None
    installed = _verify_expected_version(
        "ezsnmp-data-logger", expected_version, mod_ver
    )

    native_mod = importlib.import_module("ezsnmp_data_logger._ezsnmp_data_logger")
    assert_installed_from_site_packages(
        native_mod, "ezsnmp_data_logger._ezsnmp_data_logger", repo_root
    )
    for fn_name in (
        "has_sqlite3_support",
        "has_embedded_sqlite3",
        "has_ezsnmp_support",
        "build_info_json",
    ):
        fn = getattr(dl_mod, fn_name, None) or getattr(native_mod, fn_name, None)
        if not callable(fn):
            raise AssertionError(f"ezsnmp_data_logger missing {fn_name}()")
        _ = fn()

    ezsnmp_mod = importlib.import_module("ezsnmp")
    assert_installed_from_site_packages(ezsnmp_mod, "ezsnmp", repo_root)
    _verify_ezsnmp_core(ezsnmp_mod, repo_root)

    _verify_data_logger_sinks(dl_mod)
    _verify_data_logger_gui_assets(mod_path.parent)

    proc = subprocess.run(
        [sys.executable, "-m", "ezsnmp_data_logger", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"python -m ezsnmp_data_logger --version failed ({proc.returncode}): {proc.stderr}"
        )

    print(f"Verified ezsnmp-data-logger {installed} from {mod_path}")


def detect_package(repo_root: Path | None = None) -> str:
    """Detect whether to verify ezsnmp-data-logger or ezsnmp."""
    if repo_root is not None:
        pyproject = repo_root / "pyproject.toml"
        if pyproject.is_file():
            text = pyproject.read_text(encoding="utf-8", errors="ignore")
            if "ezsnmp-data-logger" in text or "ezsnmp_data_logger" in text:
                return "ezsnmp-data-logger"
            if 'name = "ezsnmp"' in text or "name = 'ezsnmp'" in text:
                return "ezsnmp"

    for dist_name in ("ezsnmp-data-logger", "ezsnmp"):
        try:
            importlib.metadata.version(dist_name)
            return dist_name
        except importlib.metadata.PackageNotFoundError:
            continue
    raise RuntimeError(
        "Could not detect installed ezsnmp or ezsnmp-data-logger distribution"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Verify installed ezsnmp / ezsnmp-data-logger wheel."
    )
    parser.add_argument(
        "--package",
        choices=("auto", "ezsnmp", "ezsnmp-data-logger"),
        default="auto",
        help="Target package to verify (default: auto).",
    )
    parser.add_argument(
        "--expected-version",
        default=None,
        help="Expected installed package version.",
    )
    parser.add_argument(
        "--repo-root",
        default=None,
        help="Repository root path to ensure is not shadowed on sys.path.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    args = parse_args(argv)
    repo_root = Path(args.repo_root).resolve() if args.repo_root else None
    _scrub_sys_path(repo_root)

    package = detect_package(repo_root) if args.package == "auto" else args.package
    if package == "ezsnmp-data-logger":
        verify_ezsnmp_data_logger(
            expected_version=args.expected_version, repo_root=repo_root
        )
    else:
        verify_ezsnmp(expected_version=args.expected_version, repo_root=repo_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
