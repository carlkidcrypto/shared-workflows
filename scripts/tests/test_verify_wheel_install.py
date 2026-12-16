"""Unit tests for scripts/verify_wheel_install.py."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_wheel_install as vwi  # noqa: E402


def test_assert_installed_from_site_packages_accepts_site_packages(
    tmp_path: Path,
) -> None:
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    pkg_file = (
        tmp_path
        / "venv"
        / "lib"
        / "python3.14"
        / "site-packages"
        / "ezsnmp"
        / "__init__.py"
    )
    pkg_file.parent.mkdir(parents=True)
    pkg_file.write_text("", encoding="utf-8")

    mod = SimpleNamespace(__file__=str(pkg_file))
    assert (
        vwi.assert_installed_from_site_packages(mod, "ezsnmp", repo_root)
        == pkg_file.resolve()
    )


def test_assert_installed_from_site_packages_rejects_repo_root(tmp_path: Path) -> None:
    repo_root = tmp_path / "repo"
    pkg_file = repo_root / "ezsnmp" / "__init__.py"
    pkg_file.parent.mkdir(parents=True)
    pkg_file.write_text("", encoding="utf-8")

    mod = SimpleNamespace(__file__=str(pkg_file))
    with pytest.raises(AssertionError, match="source tree"):
        vwi.assert_installed_from_site_packages(mod, "ezsnmp", repo_root)


def test_assert_installed_from_site_packages_rejects_non_site_packages(
    tmp_path: Path,
) -> None:
    other = tmp_path / "custom_dir" / "ezsnmp" / "__init__.py"
    other.parent.mkdir(parents=True)
    other.write_text("", encoding="utf-8")

    mod = SimpleNamespace(__file__=str(other))
    with pytest.raises(AssertionError, match="site-packages"):
        vwi.assert_installed_from_site_packages(mod, "ezsnmp", None)


def test_detect_package_from_pyproject(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "ezsnmp-data-logger"\n', encoding="utf-8"
    )
    assert vwi.detect_package(tmp_path) == "ezsnmp-data-logger"

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "ezsnmp"\n', encoding="utf-8"
    )
    assert vwi.detect_package(tmp_path) == "ezsnmp"


def test_parse_args_defaults() -> None:
    args = vwi.parse_args([])
    assert args.package == "auto"
    assert args.expected_version is None
    assert args.repo_root is None


def test_main_dispatches_to_selected_package(tmp_path: Path) -> None:
    with patch.object(vwi, "verify_ezsnmp") as mock_ezsnmp:
        rc = vwi.main(
            [
                "--package",
                "ezsnmp",
                "--expected-version",
                "2026.1.1",
                "--repo-root",
                str(tmp_path),
            ]
        )
    assert rc == 0
    mock_ezsnmp.assert_called_once_with(
        expected_version="2026.1.1", repo_root=tmp_path.resolve()
    )

    with patch.object(vwi, "verify_ezsnmp_data_logger") as mock_dl:
        rc = vwi.main(
            ["--package", "ezsnmp-data-logger", "--expected-version", "2026.2.1"]
        )
    assert rc == 0
    mock_dl.assert_called_once_with(expected_version="2026.2.1", repo_root=None)


def test_verify_ezsnmp_core_checks_sessionbase_on_submodule(tmp_path: Path) -> None:
    sp = tmp_path / "venv" / "lib" / "python3.14" / "site-packages" / "ezsnmp"
    sp.mkdir(parents=True)

    class _FakeParseError(Exception):
        pass

    class _FakeTimeoutError(Exception):
        pass

    class _FakeSession:
        def __init__(self, **kwargs):
            self.version = kwargs.get("version")

        def get(self, oid: str) -> None:
            if self.version == "999":
                raise _FakeParseError("bad version")
            raise _FakeTimeoutError("timeout")

    fake_ezsnmp = SimpleNamespace(
        Session=_FakeSession,
        Result=object,
        ParseError=_FakeParseError,
        TimeoutError=_FakeTimeoutError,
    )
    fake_sessionbase = SimpleNamespace(SessionBase=object)

    def _fake_import(name: str):
        if name == "ezsnmp.sessionbase":
            return fake_sessionbase
        ext = SimpleNamespace(__file__=str(sp / f"{name.split('.')[-1]}.so"))
        return ext

    with patch.object(vwi.importlib, "import_module", side_effect=_fake_import):
        vwi._verify_ezsnmp_core(fake_ezsnmp, None)
