"""Unit tests for scripts/package_desktop_app.py."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import plistlib
import sys
import tarfile
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import package_desktop_app as pda  # noqa: E402


def _make_sample_repo(
    tmp_path: Path,
    package_name: str = "ezsnmp_data_logger",
) -> Path:
    pkg = tmp_path / package_name
    static = pkg / "gui" / "static"
    static.mkdir(parents=True)
    (pkg / "entry_desktop.py").write_text("print('hi')\n", encoding="utf-8")
    (pkg / "gui" / "locale.json").write_text("{}", encoding="utf-8")
    (static / "app_icon.png").write_bytes(b"PNG")
    (static / "app_icon.ico").write_bytes(b"ICO")
    (static / "app_icon.icns").write_bytes(b"ICNS")
    (tmp_path / "configs").mkdir()
    (tmp_path / "configs" / "example.json").write_text("{}", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "version.cpp").write_text(
        'const char* PROJECT_VERSION_STRING = "2026.12.26";\n', encoding="utf-8"
    )
    (tmp_path / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (tmp_path / "README.rst").write_text("Sample README\n", encoding="utf-8")
    return tmp_path


def test_read_version_and_fallback(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path)
    cfg = replace(pda.APP_PRESETS["ezsnmp_data_logger"], repo_root=repo)
    assert pda.read_version(cfg) == "2026.12.26"

    (repo / "src" / "version.cpp").unlink()
    assert pda.read_version(cfg) == cfg.default_version


def test_resolve_platform() -> None:
    assert pda.resolve_platform("win32") == "windows"
    assert pda.resolve_platform("darwin") == "macos"
    assert pda.resolve_platform("posix") == "linux"
    with patch.object(pda.sys, "platform", "win32"):
        assert pda.resolve_platform("auto") == "windows"
    with patch.object(pda.sys, "platform", "darwin"):
        assert pda.resolve_platform("auto") == "macos"
    with patch.object(pda.sys, "platform", "linux"):
        assert pda.resolve_platform("auto") == "linux"


def test_format_msix_version() -> None:
    assert pda.format_msix_version("2026.12.26") == "2026.12.26.0"
    assert pda.format_msix_version("2026.12.26rc1") == "2026.12.26.0"
    assert pda.format_msix_version("2026.1") == "2026.1.0.0"
    assert pda.format_msix_version("99999.2.3-beta") == "65535.2.3.0"


def test_build_config_from_args_preset_and_custom(tmp_path: Path) -> None:
    parser = pda.build_arg_parser()
    args = parser.parse_args(
        [
            "--preset",
            "purpleair_data_logger",
            "--repo-root",
            str(tmp_path),
            "--extra-hidden-imports",
            "custom_mod_a,custom_mod_b",
            "--include-openssl-dlls",
        ]
    )
    cfg = pda._build_config_from_args(args)
    assert cfg.exe_name == "PurpleAirDataLogger"
    assert cfg.include_openssl_dlls is True
    assert "custom_mod_a" in cfg.all_hidden_imports()
    assert "custom_mod_b" in cfg.all_hidden_imports()

    custom_args = parser.parse_args(
        [
            "--repo-root",
            str(tmp_path),
            "--app-name",
            "My App",
            "--exe-name",
            "MyApp",
            "--package-name",
            "my_app",
            "--app-id",
            "com.example.my-app",
        ]
    )
    custom_cfg = pda._build_config_from_args(custom_args)
    assert custom_cfg.resolved_cli_alias == "my-app"
    assert custom_cfg.resolved_app_id == "com.example.my-app"

    bad_args = parser.parse_args(["--repo-root", str(tmp_path)])
    with pytest.raises(ValueError, match="Either --preset or all of"):
        pda._build_config_from_args(bad_args)


def test_build_pyinstaller_cmd_all_platforms(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _make_sample_repo(tmp_path, "ezsnmp_data_logger")
    pkg_dir = repo / "ezsnmp_data_logger"
    (pkg_dir / "_ezsnmp_data_logger.so").write_bytes(b"so")
    (pkg_dir / "_ezsnmp_data_logger.pyd").write_bytes(b"pyd")
    (pkg_dir / "local.dll").write_bytes(b"dll")
    (pkg_dir / ".dylibs").mkdir()
    (pkg_dir / ".dylibs" / "libnetsnmp.dylib").write_bytes(b"dylib")

    env_dll_dir = tmp_path / "netsnmp_bin"
    env_dll_dir.mkdir()
    (env_dll_dir / "netsnmp.dll").write_bytes(b"dll")
    (env_dll_dir / "LOCAL.DLL").write_bytes(b"dup")  # deduplicated case-insensitively
    monkeypatch.setenv("EZSNMP_NETSNMP_BIN_DIR", str(env_dll_dir))

    ssl_dir = tmp_path / "openssl_bin"
    ssl_dir.mkdir()
    (ssl_dir / "libcrypto-3-x64.dll").write_bytes(b"ssl")

    cfg = replace(pda.APP_PRESETS["ezsnmp_data_logger"], repo_root=repo)
    dist_dir = tmp_path / "dist"
    build_dir = tmp_path / "build"

    # Linux
    linux_cmd = pda.build_pyinstaller_cmd(cfg, "linux", dist_dir, build_dir)
    assert "--onefile" in linux_cmd
    assert any("_ezsnmp_data_logger.so:" in item for item in linux_cmd)
    assert any("app_icon.png" in item for item in linux_cmd)

    # macOS
    mac_cmd = pda.build_pyinstaller_cmd(cfg, "macos", dist_dir, build_dir)
    assert "--onedir" in mac_cmd
    assert "--windowed" in mac_cmd
    assert "com.carlkidcrypto.ezsnmp-data-logger" in mac_cmd
    assert any("libnetsnmp.dylib:" in item for item in mac_cmd)

    # Windows
    with patch.object(
        pda,
        "discover_windows_openssl_dlls",
        return_value=(str(ssl_dir), ("libcrypto*.dll", "libssl*.dll")),
    ):
        win_cmd = pda.build_pyinstaller_cmd(cfg, "windows", dist_dir, build_dir)
    assert "--onefile" in win_cmd
    binary_args = [win_cmd[i + 1] for i, v in enumerate(win_cmd) if v == "--add-binary"]
    assert any("netsnmp.dll;" in b for b in binary_args)
    assert any("libcrypto-3-x64.dll;" in b for b in binary_args)
    # local.dll should only appear once despite LOCAL.DLL in env_dll_dir
    assert (
        sum(
            1 for b in binary_args if b.lower().endswith("local.dll;ezsnmp_data_logger")
        )
        == 1
    )

    # Missing entry script
    (pkg_dir / "entry_desktop.py").unlink()
    with pytest.raises(FileNotFoundError):
        pda.build_pyinstaller_cmd(cfg, "linux", dist_dir, build_dir)


def test_package_macos_dmg(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path, "purpleair_data_logger")
    cfg = replace(pda.APP_PRESETS["purpleair_data_logger"], repo_root=repo)
    dist_dir = tmp_path / "dist"
    app_dir = dist_dir / "PurpleAirDataLogger.app" / "Contents"
    app_dir.mkdir(parents=True)
    plist_path = app_dir / "Info.plist"
    with open(plist_path, "wb") as handle:
        plistlib.dump({"CFBundleName": "Old"}, handle)

    calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        calls.append(cmd)
        if cmd[0] == "hdiutil":
            Path(cmd[-1]).write_bytes(b"DMG")
        return SimpleNamespace(returncode=0)

    with (
        patch.object(pda.shutil, "which", return_value="/usr/bin/codesign"),
        patch.object(pda.subprocess, "run", side_effect=_fake_run),
    ):
        dmg = pda.package_macos_dmg(cfg, dist_dir, "2026.12.26", "arm64")

    assert dmg == dist_dir / "PurpleAirDataLogger-macOS-arm64.dmg"
    assert dmg.is_file()
    with open(plist_path, "rb") as handle:
        updated = plistlib.load(handle)
    assert updated["CFBundleShortVersionString"] == "2026.12.26"
    assert updated["CFBundleIdentifier"] == "com.carlkidcrypto.purpleair-data-logger"
    assert any(c[0] == "zip" for c in calls)
    assert any(c[0] == "hdiutil" for c in calls)

    with pytest.raises(FileNotFoundError):
        pda.package_macos_dmg(cfg, tmp_path / "empty", "2026.12.26", "arm64")


def test_package_windows_artifacts_and_msix(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path, "ezsnmp_data_logger")
    tools_dir = repo / "tools"
    tools_dir.mkdir()
    (tools_dir / "windows_installer.iss").write_text("; iss\n", encoding="utf-8")
    (tools_dir / "AppxManifest.xml").write_text(
        "<Package Name='{identity_name}' Publisher='{publisher}' "
        "DisplayName='{publisher_display_name}' Version='{version}' Arch='{arch}' />",
        encoding="utf-8",
    )

    cfg = replace(pda.APP_PRESETS["ezsnmp_data_logger"], repo_root=repo)
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    exe_src = dist_dir / "EzSnmpDataLogger.exe"
    exe_src.write_bytes(b"MZ")

    def _fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        if cmd[0] == "iscc.exe":
            (dist_dir / "EzSnmpDataLogger-Windows-x64-Setup.exe").write_bytes(b"SETUP")
        elif cmd[0] == "makeappx.exe":
            p_idx = cmd.index("/p")
            Path(cmd[p_idx + 1]).write_bytes(b"MSIX")
        return SimpleNamespace(returncode=0)

    with (
        patch.object(pda, "find_iscc_compiler", return_value="iscc.exe"),
        patch.object(pda, "find_makeappx", return_value="makeappx.exe"),
        patch.object(pda.subprocess, "run", side_effect=_fake_run),
    ):
        artifacts = pda.package_windows_artifacts(cfg, dist_dir, "2026.12.26", "x64")

    names = {p.name for p in artifacts}
    assert "EzSnmpDataLogger-Windows-x64.exe" in names
    assert "ezsnmp_data_logger-windows-x64.zip" in names
    assert "EzSnmpDataLogger-Windows-x64.zip" in names
    assert "EzSnmpDataLogger-Windows-x64-Setup.exe" in names
    assert "EzSnmpDataLogger-Windows-x64.msix" in names

    with zipfile.ZipFile(dist_dir / "EzSnmpDataLogger-Windows-x64.zip") as zf:
        znames = set(zf.namelist())
        assert {"EzSnmpDataLogger.exe", "ezsnmp-data-logger.exe", "LICENSE"}.issubset(
            znames
        )

    # Invalid version rejected before calling iscc
    with (
        patch.object(pda, "find_iscc_compiler", return_value="iscc.exe"),
        pytest.raises(ValueError, match="Invalid installer version"),
    ):
        pda.package_windows_artifacts(cfg, dist_dir, "bad version; rm", "x64")


def test_package_linux_artifacts_deb_and_rpm(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path, "ezsnmp_data_logger")
    cfg = replace(pda.APP_PRESETS["ezsnmp_data_logger"], repo_root=repo)
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    exe_src = dist_dir / "EzSnmpDataLogger"
    exe_src.write_bytes(b"\x7fELF")

    def _fake_which(name: str) -> str | None:
        if name == "dpkg-deb":
            return None  # exercise pure-Python .deb ar archive fallback
        if name == "rpmbuild":
            return "/usr/bin/rpmbuild"
        return None

    def _fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        if cmd[0] == "/usr/bin/rpmbuild":
            topdir_arg = cmd[cmd.index("--define") + 1]
            topdir = Path(topdir_arg.split(" ", 1)[1])
            rpm_dir = topdir / "RPMS" / "x86_64"
            rpm_dir.mkdir(parents=True, exist_ok=True)
            (rpm_dir / "EzSnmpDataLogger-2026.12.26-1.x86_64.rpm").write_bytes(b"RPM")
        return SimpleNamespace(returncode=0)

    with (
        patch.object(pda.shutil, "which", side_effect=_fake_which),
        patch.object(pda.subprocess, "run", side_effect=_fake_run),
    ):
        artifacts = pda.package_linux_artifacts(cfg, dist_dir, "2026.12.26", "x64")

    names = {p.name for p in artifacts}
    assert "EzSnmpDataLogger-Linux-x64" in names
    assert "EzSnmpDataLogger-Linux-x64.tar.gz" in names
    assert "EzSnmpDataLogger-Linux-x64.deb" in names
    assert "ezsnmp-data-logger_2026.12.26_amd64.deb" in names
    assert "EzSnmpDataLogger-Linux-x64.rpm" in names
    assert "ezsnmp-data-logger-2026.12.26-1.x86_64.rpm" in names

    # Pure-Python deb starts with standard ar magic header
    assert (
        (dist_dir / "EzSnmpDataLogger-Linux-x64.deb")
        .read_bytes()
        .startswith(b"!<arch>\n")
    )
    with tarfile.open(dist_dir / "EzSnmpDataLogger-Linux-x64.tar.gz", "r:gz") as tar:
        tnames = set(tar.getnames())
        assert {"EzSnmpDataLogger", "ezsnmp-data-logger.desktop", "LICENSE"}.issubset(
            tnames
        )


def test_main_cli_linux_end_to_end(tmp_path: Path) -> None:
    repo = _make_sample_repo(tmp_path, "purpleair_data_logger")
    dist_dir = tmp_path / "out_dist"

    def _fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        if "PyInstaller" in cmd:
            dist_dir.mkdir(parents=True, exist_ok=True)
            (dist_dir / "PurpleAirDataLogger").write_bytes(b"\x7fELF")
        return SimpleNamespace(returncode=0)

    with (
        patch.object(pda.subprocess, "run", side_effect=_fake_run),
        patch.object(pda.shutil, "which", return_value=None),
    ):
        rc = pda.main(
            [
                "--preset",
                "purpleair_data_logger",
                "--repo-root",
                str(repo),
                "--platform",
                "linux",
                "--dist-dir",
                str(dist_dir),
                "--skip-rpm",
            ]
        )

    assert rc == 0
    assert (dist_dir / "purpleair-data-logger.desktop").is_file()
    assert (dist_dir / "PurpleAirDataLogger-Linux-x64.deb").is_file() or any(
        dist_dir.glob("PurpleAirDataLogger-Linux-*.deb")
    )
