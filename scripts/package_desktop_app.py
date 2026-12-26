#!/usr/bin/env python3
"""Package Python/SWIG desktop applications into standalone OS distributions.

Generates:
- Linux: Standalone executable (``<ExeName>-Linux-<arch>``),
  Debian package (``<ExeName>-Linux-<arch>.deb``),
  RPM package (``<ExeName>-Linux-<arch>.rpm``),
  and portable ``.tar.gz`` archive.
- macOS: Standalone ``.app`` bundle (``<ExeName>.app``),
  drag-and-drop disk image (``<ExeName>-macOS-<arch>.dmg``),
  and ``.zip`` archive.
- Windows: Standalone single-file executable (``<ExeName>-Windows-<arch>.exe``),
  Inno Setup installer (``<ExeName>-Windows-<arch>-Setup.exe``),
  Windows Store ``.msix`` package, and portable ``.zip`` archives.

Parameterized via ``DesktopAppConfig`` and CLI flags (with built-in presets for
``ezsnmp_data_logger`` and ``purpleair_data_logger``) so desktop repositories can
share one canonical packaging engine.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import io
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:
    from build_utils import discover_windows_openssl_dlls
except ImportError:  # pragma: no cover - fallback when copied standalone

    def discover_windows_openssl_dlls(
        std_patterns: tuple[str, ...] = ("*.dll",),
    ) -> tuple[str, tuple[str, ...]]:
        return "", ()


COMMON_HIDDEN_IMPORTS: tuple[str, ...] = (
    "tkinter",
    "tkinter.ttk",
    "tkinter.filedialog",
    "tkinter.messagebox",
    "sqlite3",
    "json",
    "http.server",
    "webbrowser",
    "urllib.request",
    "multiprocessing",
)

VERSION_RE = re.compile(r"[0-9]+(?:\.[0-9]+){1,3}(?:[a-zA-Z-][a-zA-Z0-9._-]*)?")


@dataclass(frozen=True)
class DesktopAppConfig:
    """Configuration describing a desktop application to package."""

    app_name: str
    exe_name: str
    package_name: str
    repo_root: Path = Path(".")
    cli_alias: str = ""
    app_id: str = ""
    entry_script: Path | None = None
    icon_dir: Path | None = None
    extra_hidden_imports: tuple[str, ...] = ()
    extra_data: tuple[str, ...] = ()
    windows_dll_dirs: tuple[Path, ...] = ()
    windows_dll_env_vars: tuple[str, ...] = ()
    include_openssl_dlls: bool = False
    generic_name: str = ""
    comment: str = ""
    categories: str = "Network;Development;System;Utility;"
    keywords: str = ""
    summary: str = ""
    description: str = ""
    homepage: str = ""
    maintainer: str = "Carlos Santos <carlkidcrypto@users.noreply.github.com>"
    license_name: str = "MIT"
    msix_identity_name: str = ""
    min_macos_version: str = "11.0"
    version_file: Path | None = None
    default_version: str = "2026.12.20"

    @property
    def resolved_cli_alias(self) -> str:
        return self.cli_alias or self.package_name.replace("_", "-")

    @property
    def resolved_app_id(self) -> str:
        return self.app_id or f"com.carlkidcrypto.{self.resolved_cli_alias}"

    @property
    def resolved_entry_script(self) -> Path:
        if self.entry_script is not None:
            return self.entry_script
        return self.repo_root / self.package_name / "entry_desktop.py"

    @property
    def resolved_icon_dir(self) -> Path:
        if self.icon_dir is not None:
            return self.icon_dir
        return self.repo_root / self.package_name / "gui" / "static"

    @property
    def resolved_msix_identity(self) -> str:
        return self.msix_identity_name or f"carlkidcrypto.{self.exe_name}"

    @property
    def resolved_homepage(self) -> str:
        return self.homepage or f"https://carlkidcrypto.github.io/{self.package_name}/"

    @property
    def resolved_version_file(self) -> Path:
        if self.version_file is not None:
            return self.version_file
        return self.repo_root / "src" / "version.cpp"

    def all_hidden_imports(self) -> list[str]:
        pkg = self.package_name
        pkg_imports = [
            pkg,
            f"{pkg}.cli",
            f"{pkg}.gui",
            f"{pkg}.gui.desktop_tk",
            f"{pkg}.gui.server",
            f"{pkg}.gui.cli_bridge",
            f"{pkg}.gui.launcher",
            f"{pkg}.gui.locale_manager",
        ]
        ordered: list[str] = []
        seen: set[str] = set()
        for mod in (*self.extra_hidden_imports, *pkg_imports, *COMMON_HIDDEN_IMPORTS):
            if mod and mod not in seen:
                seen.add(mod)
                ordered.append(mod)
        return ordered


APP_PRESETS: dict[str, DesktopAppConfig] = {
    "ezsnmp_data_logger": DesktopAppConfig(
        app_name="EzSnmp Data Logger",
        exe_name="EzSnmpDataLogger",
        package_name="ezsnmp_data_logger",
        cli_alias="ezsnmp-data-logger",
        app_id="com.carlkidcrypto.ezsnmp-data-logger",
        extra_hidden_imports=(
            "ezsnmp",
            "ezsnmp_data_logger.ezsnmp_data_logger",
        ),
        windows_dll_dirs=(
            Path("C:/ezsnmp-netsnmp-dist/x64/bin/release"),
            Path("C:/ezsnmp-netsnmp-dist/AMD64/bin/release"),
            Path("C:/ezsnmp-netsnmp-dist/ARM64/bin/release"),
            Path("C:/ezsnmp-netsnmp-dist/x86/bin/release"),
        ),
        windows_dll_env_vars=("EZSNMP_NETSNMP_BIN_DIR", "EZSNMP_OPENSSL_BIN_DIR"),
        include_openssl_dlls=True,
        generic_name="SNMP Data Logger",
        comment="Cross-Platform SNMP Telemetry Engine and Data Logger",
        categories="Network;Development;System;Utility;",
        keywords="snmp;telemetry;ezsnmp;data-logger;network;monitoring;",
        summary="Self-contained C++17 SNMP Telemetry Engine and Data Logger",
        description=(
            "EzSnmp Data Logger provides high-performance SNMP telemetry ingestion,\n"
            "local storage sinks (SQLite3, JSONL, CSV, Prometheus, PostgreSQL), and\n"
            "unified CLI/GUI operation across Windows, Linux, and macOS."
        ),
        homepage="https://carlkidcrypto.github.io/ezsnmp_data_logger/",
        msix_identity_name="carlkidcrypto.EzSnmpDataLogger",
    ),
    "purpleair_data_logger": DesktopAppConfig(
        app_name="PurpleAir Data Logger",
        exe_name="PurpleAirDataLogger",
        package_name="purpleair_data_logger",
        cli_alias="purpleair-data-logger",
        app_id="com.carlkidcrypto.purpleair-data-logger",
        extra_hidden_imports=(
            "purpleair_api",
            "purpleair_data_logger.purpleair_data_logger_swig",
        ),
        windows_dll_env_vars=("PURPLEAIR_CURL_BIN_DIR",),
        include_openssl_dlls=False,
        generic_name="Air Quality Data Logger",
        comment="Cross-Platform PurpleAir Telemetry Engine and Data Logger",
        categories="Science;Network;Development;System;Utility;",
        keywords="purpleair;air-quality;telemetry;data-logger;sensors;monitoring;",
        summary="Self-contained C++17 PurpleAir Telemetry Engine and Data Logger",
        description=(
            "PurpleAir Data Logger provides high-performance PurpleAir air-quality telemetry\n"
            "ingestion, local storage sinks (SQLite3, JSONL, CSV, Prometheus, PostgreSQL),\n"
            "and unified CLI/GUI operation across Windows, Linux, and macOS."
        ),
        homepage="https://carlkidcrypto.github.io/purpleair_data_logger/",
        msix_identity_name="carlkidcrypto.PurpleAirDataLogger",
    ),
}


def read_version(config: DesktopAppConfig) -> str:
    """Read the current project CalSemVer string from ``src/version.cpp`` or fallback."""
    version_file = config.resolved_version_file
    if version_file.is_file():
        text = version_file.read_text(encoding="utf-8")
        for line in text.splitlines():
            if "PROJECT_VERSION_STRING" in line and '"' in line:
                return line.split('"')[1].strip()
    return config.default_version


def resolve_platform(requested: str) -> str:
    """Resolve target platform string to ``'windows'``, ``'macos'``, or ``'linux'``."""
    val = (requested or "auto").strip().lower()
    if val in ("windows", "win", "win32"):
        return "windows"
    if val in ("macos", "darwin", "osx", "apple"):
        return "macos"
    if val in ("linux", "posix"):
        return "linux"

    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _add_macos_pyinstaller_args(
    cmd: list[str],
    config: DesktopAppConfig,
    sep: str,
) -> None:
    icon_icns = config.resolved_icon_dir / "app_icon.icns"
    if icon_icns.is_file():
        cmd.extend(["--icon", str(icon_icns)])

    pkg_dir = config.repo_root / config.package_name
    dylibs_dir = pkg_dir / ".dylibs"
    if dylibs_dir.is_dir():
        for dylib in sorted(dylibs_dir.glob("*.dylib")):
            cmd.extend(["--add-binary", f"{dylib}{sep}{config.package_name}/.dylibs"])

    for so_file in sorted(pkg_dir.glob(f"_{config.package_name}*.so")):
        cmd.extend(["--add-binary", f"{so_file}{sep}{config.package_name}"])

    cmd.extend(
        [
            "--onedir",
            "--windowed",
            "--name",
            config.exe_name,
            "--osx-bundle-identifier",
            config.resolved_app_id,
        ]
    )


def _collect_windows_dlls(config: DesktopAppConfig) -> list[Path]:
    """Collect deduplicated Windows runtime DLLs for PyInstaller bundling."""
    seen_dlls: set[str] = set()
    dlls: list[Path] = []

    def _add(dll_path: Path) -> None:
        key = dll_path.name.lower()
        if key not in seen_dlls:
            seen_dlls.add(key)
            dlls.append(dll_path)

    pkg_dir = config.repo_root / config.package_name
    for dll_file in sorted(pkg_dir.glob("*.dll")):
        _add(dll_file)

    env_found = False
    for env_var in config.windows_dll_env_vars:
        raw = os.environ.get(env_var, "").strip()
        if not raw:
            continue
        env_found = True
        for part in raw.split(os.pathsep):
            if part and Path(part).is_dir():
                for dll in sorted(Path(part).glob("*.dll")):
                    _add(dll)

    if not env_found:
        for cand_dir in config.windows_dll_dirs:
            if cand_dir.is_dir():
                for dll in sorted(cand_dir.glob("*.dll")):
                    _add(dll)
                break

    if config.include_openssl_dlls:
        ssl_dir, ssl_patterns = discover_windows_openssl_dlls(
            std_patterns=("libcrypto*.dll", "libssl*.dll")
        )
        if ssl_dir:
            for pat in ssl_patterns:
                for dll in sorted(Path(ssl_dir).glob(pat)):
                    _add(dll)

    return dlls


def _add_windows_pyinstaller_args(
    cmd: list[str],
    config: DesktopAppConfig,
    sep: str,
) -> None:
    icon_ico = config.resolved_icon_dir / "app_icon.ico"
    if icon_ico.is_file():
        cmd.extend(["--icon", str(icon_ico)])

    for dll_path in _collect_windows_dlls(config):
        cmd.extend(["--add-binary", f"{dll_path}{sep}{config.package_name}"])

    pkg_dir = config.repo_root / config.package_name
    for pyd_file in sorted(pkg_dir.glob(f"_{config.package_name}*.pyd")):
        cmd.extend(["--add-binary", f"{pyd_file}{sep}{config.package_name}"])

    cmd.extend(["--onefile", "--name", config.exe_name])


def _add_linux_pyinstaller_args(
    cmd: list[str],
    config: DesktopAppConfig,
    sep: str,
) -> None:
    icon_png = config.resolved_icon_dir / "app_icon.png"
    if icon_png.is_file():
        cmd.extend(["--icon", str(icon_png)])

    pkg_dir = config.repo_root / config.package_name
    for so_file in sorted(pkg_dir.glob(f"_{config.package_name}*.so")):
        cmd.extend(["--add-binary", f"{so_file}{sep}{config.package_name}"])

    cmd.extend(["--onefile", "--name", config.exe_name])


def build_pyinstaller_cmd(
    config: DesktopAppConfig,
    target_os: str,
    dist_dir: Path,
    build_dir: Path,
) -> list[str]:
    """Assemble the PyInstaller command invocation with all required flags and assets."""
    entry_script = config.resolved_entry_script
    if not entry_script.is_file():
        raise FileNotFoundError(f"Missing desktop entry point: {entry_script}")

    sep = ";" if target_os == "windows" else ":"

    cmd: list[str] = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(build_dir),
        "--specpath",
        str(build_dir),
    ]

    static_dir = config.resolved_icon_dir
    if static_dir.is_dir():
        cmd.extend(["--add-data", f"{static_dir}{sep}{config.package_name}/gui/static"])

    locale_file = config.repo_root / config.package_name / "gui" / "locale.json"
    if locale_file.is_file():
        cmd.extend(["--add-data", f"{locale_file}{sep}{config.package_name}/gui"])

    config_example = config.repo_root / "configs" / "example.json"
    if config_example.is_file():
        cmd.extend(["--add-data", f"{config_example}{sep}configs"])

    for data_spec in config.extra_data:
        cmd.extend(["--add-data", data_spec])

    for mod in config.all_hidden_imports():
        cmd.extend(["--hidden-import", mod])

    if target_os == "macos":
        _add_macos_pyinstaller_args(cmd, config, sep)
    elif target_os == "windows":
        _add_windows_pyinstaller_args(cmd, config, sep)
    else:
        _add_linux_pyinstaller_args(cmd, config, sep)

    cmd.append(str(entry_script))
    return cmd


def _update_macos_info_plist(
    app_path: Path,
    config: DesktopAppConfig,
    version: str,
) -> None:
    plist_path = app_path / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return
    try:
        with open(plist_path, "rb") as handle:
            data = plistlib.load(handle)
        data["CFBundleName"] = config.exe_name
        data["CFBundleDisplayName"] = config.app_name
        data["CFBundleExecutable"] = config.exe_name
        data["CFBundleIdentifier"] = config.resolved_app_id
        data["CFBundleShortVersionString"] = version
        data["CFBundleVersion"] = version
        data["NSHighResolutionCapable"] = True
        data["LSMinimumSystemVersion"] = config.min_macos_version
        with open(plist_path, "wb") as handle:
            plistlib.dump(data, handle)
    except (OSError, plistlib.InvalidFileException, ValueError) as exc:
        print(f"Warning: Could not update Info.plist: {exc}")


def package_macos_dmg(
    config: DesktopAppConfig,
    dist_dir: Path,
    version: str,
    arch: str,
) -> Path:
    """Wrap ``<ExeName>.app`` into a compressed DMG with an Applications symlink."""
    app_path = dist_dir / f"{config.exe_name}.app"
    if not app_path.is_dir():
        raise FileNotFoundError(f"Expected macOS app bundle not found at: {app_path}")

    _update_macos_info_plist(app_path, config, version)

    codesign = shutil.which("codesign")
    if codesign:
        subprocess.run(
            [codesign, "--force", "--deep", "--sign", "-", str(app_path)],
            check=False,
            capture_output=True,
        )

    zip_out = dist_dir / f"{config.exe_name}-macOS-{arch}.zip"
    print(f"Creating macOS ZIP archive: {zip_out} ...")
    subprocess.run(
        ["zip", "-r", "-y", str(zip_out), app_path.name],
        cwd=dist_dir,
        check=True,
    )

    staging_dir = dist_dir / "dmg_staging"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)

    target_app = staging_dir / app_path.name
    shutil.copytree(app_path, target_app, symlinks=True)

    apps_link = staging_dir / "Applications"
    if not apps_link.exists():
        os.symlink("/Applications", str(apps_link))

    dmg_out = dist_dir / f"{config.exe_name}-macOS-{arch}.dmg"
    if dmg_out.is_file():
        dmg_out.unlink()

    print(f"Creating macOS DMG disk image: {dmg_out} ...")
    subprocess.run(
        [
            "hdiutil",
            "create",
            "-volname",
            config.exe_name,
            "-srcfolder",
            str(staging_dir),
            "-ov",
            "-format",
            "UDZO",
            str(dmg_out),
        ],
        check=True,
    )

    shutil.rmtree(staging_dir, ignore_errors=True)
    return dmg_out


def find_iscc_compiler() -> str | None:
    """Locate the Inno Setup ISCC.exe compiler on Windows."""
    which_iscc = shutil.which("iscc")
    if which_iscc:
        return which_iscc

    standard_paths = (
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files (x86)\Inno Setup 5\ISCC.exe"),
    )
    for candidate in standard_paths:
        if candidate.is_file():
            return str(candidate)
    return None


def format_msix_version(version: str) -> str:
    """Convert a CalSemVer/PEP 440 version string into a 4-part MSIX numeric version (A.B.C.0).

    Microsoft Store requires strictly 4 numeric components with the 4th component set to 0
    for Store-managed submissions, and each component <= 65535.
    """
    cleaned = re.split(r"(?:a|b|rc|dev|post|\+|-)", version.strip(), maxsplit=1)[0]
    parts = [p for p in cleaned.split(".") if p.isdigit()]
    nums = [min(int(p), 65535) for p in parts[:3]]
    while len(nums) < 3:
        nums.append(0)
    return f"{nums[0]}.{nums[1]}.{nums[2]}.0"


def find_makeappx() -> str | None:
    """Locate the Windows SDK MakeAppx.exe tool on Windows."""
    which_makeappx = shutil.which("makeappx")
    if which_makeappx:
        return which_makeappx

    kits_root = Path(r"C:\Program Files (x86)\Windows Kits\10\bin")
    if kits_root.is_dir():
        for cand in sorted(kits_root.glob("*/x64/makeappx.exe"), reverse=True):
            if cand.is_file():
                return str(cand)
    return None


def build_msix_package(
    config: DesktopAppConfig,
    dist_dir: Path,
    exe_src: Path,
    version: str,
    arch: str,
) -> Path | None:
    """Build a Windows Store-ready ``.msix`` package using Windows SDK MakeAppx.exe."""
    makeappx = find_makeappx()
    manifest_template = config.repo_root / "tools" / "AppxManifest.xml"
    if not makeappx or not manifest_template.is_file():
        print(
            "Notice: Windows SDK MakeAppx.exe or tools/AppxManifest.xml not found; "
            "skipping .msix generation."
        )
        return None

    msix_arch = {"x64": "x64", "amd64": "x64", "arm64": "arm64", "x86": "x86"}.get(
        arch.lower(), "x64"
    )
    identity_name = (
        os.environ.get("MSIX_IDENTITY_NAME", "").strip()
        or config.resolved_msix_identity
    )
    publisher = os.environ.get("MSIX_PUBLISHER", "").strip() or "CN=carlkidcrypto"
    publisher_display_name = (
        os.environ.get("MSIX_PUBLISHER_DISPLAY_NAME", "").strip() or "carlkidcrypto"
    )
    msix_version = format_msix_version(version)

    staging_dir = dist_dir / f"msix_staging_{msix_arch}"
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    assets_dir = staging_dir / "Assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(exe_src, staging_dir / f"{config.exe_name}.exe")

    manifest_xml = manifest_template.read_text(encoding="utf-8").format(
        identity_name=identity_name,
        publisher=publisher,
        publisher_display_name=publisher_display_name,
        version=msix_version,
        arch=msix_arch,
    )
    (staging_dir / "AppxManifest.xml").write_text(manifest_xml, encoding="utf-8")

    png_src = config.resolved_icon_dir / "app_icon.png"
    if png_src.is_file():
        for asset_name in (
            "StoreLogo.png",
            "Square44x44Logo.png",
            "Square150x150Logo.png",
        ):
            shutil.copy2(png_src, assets_dir / asset_name)

    msix_out = dist_dir / f"{config.exe_name}-Windows-{arch}.msix"
    if msix_out.is_file():
        msix_out.unlink()

    print(f"Creating Windows MSIX package with {makeappx}: {msix_out} ...")
    subprocess.run(
        [makeappx, "pack", "/d", str(staging_dir), "/p", str(msix_out), "/o"],
        check=True,
    )
    shutil.rmtree(staging_dir, ignore_errors=True)
    return msix_out if msix_out.is_file() else None


def _compile_inno_setup(
    config: DesktopAppConfig,
    dist_dir: Path,
    exe_src: Path,
    version: str,
    arch: str,
) -> Path | None:
    iscc = find_iscc_compiler()
    iss_file = config.repo_root / "tools" / "windows_installer.iss"
    if not iscc or not iss_file.is_file():
        print(
            "Notice: Inno Setup compiler (ISCC.exe) not found; "
            "skipping installer .exe generation (standalone .exe and .zip ready)."
        )
        return None

    if not VERSION_RE.fullmatch(version):
        raise ValueError(f"Invalid installer version string: {version!r}")

    resolved_exe = exe_src.resolve()
    resolved_iss = iss_file.resolve()
    if not resolved_exe.is_file():
        raise FileNotFoundError(f"Installer source binary not found: {resolved_exe}")

    print(f"Compiling Windows Inno Setup installer with {iscc} ...")
    subprocess.run(
        [
            iscc,
            f"/DAppVersion={version}",
            f"/DAppArch={arch}",
            f"/DSourceExe={resolved_exe}",
            str(resolved_iss),
        ],
        check=True,
    )
    setup_exe = dist_dir / f"{config.exe_name}-Windows-{arch}-Setup.exe"
    return setup_exe if setup_exe.is_file() else None


def package_windows_artifacts(
    config: DesktopAppConfig,
    dist_dir: Path,
    version: str,
    arch: str,
    skip_installer: bool = False,
) -> list[Path]:
    """Generate standalone Windows executable copies, ZIP archives, and installers."""
    exe_src = dist_dir / f"{config.exe_name}.exe"
    if not exe_src.is_file():
        raise FileNotFoundError(f"Expected Windows executable not found at: {exe_src}")

    arch_exe = dist_dir / f"{config.exe_name}-Windows-{arch}.exe"
    shutil.copy2(exe_src, arch_exe)
    results = [arch_exe]

    ico = config.resolved_icon_dir / "app_icon.ico"
    license_file = config.repo_root / "LICENSE"
    readme_file = config.repo_root / "README.rst"

    zip_paths = [
        dist_dir / f"{config.package_name}-windows-{arch.lower()}.zip",
        dist_dir / f"{config.exe_name}-Windows-{arch}.zip",
    ]
    for zpath in zip_paths:
        print(f"Creating Windows ZIP archive: {zpath} ...")
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(exe_src, arcname=f"{config.exe_name}.exe")
            zf.write(exe_src, arcname=f"{config.resolved_cli_alias}.exe")
            if ico.is_file():
                zf.write(ico, arcname="app_icon.ico")
            if license_file.is_file():
                zf.write(license_file, arcname="LICENSE")
            if readme_file.is_file():
                zf.write(readme_file, arcname="README.rst")
        results.append(zpath)

    if not skip_installer:
        setup_exe = _compile_inno_setup(config, dist_dir, exe_src, version, arch)
        if setup_exe:
            results.append(setup_exe)

        msix_pkg = build_msix_package(config, dist_dir, exe_src, version, arch)
        if msix_pkg:
            results.append(msix_pkg)

    return results


def build_deb_package(
    staging_dir: Path,
    output_deb_path: Path,
) -> Path:
    """Build a Debian ``.deb`` package using ``dpkg-deb`` if available, or pure Python fallback."""
    dpkg_deb = shutil.which("dpkg-deb")
    if dpkg_deb:
        subprocess.run(
            [
                dpkg_deb,
                "-Zgzip",
                "--build",
                "--root-owner-group",
                str(staging_dir),
                str(output_deb_path),
            ],
            check=True,
        )
        return output_deb_path

    debian_binary = b"2.0\n"

    control_buf = io.BytesIO()
    with tarfile.open(fileobj=control_buf, mode="w:gz") as tar:
        for path in sorted((staging_dir / "DEBIAN").rglob("*")):
            if path.is_file():
                rel = path.relative_to(staging_dir / "DEBIAN")
                tar.add(path, arcname=f"./{rel}")
    control_data = control_buf.getvalue()

    data_buf = io.BytesIO()
    with tarfile.open(fileobj=data_buf, mode="w:gz") as tar:
        for path in sorted(staging_dir.rglob("*")):
            if path.name == "DEBIAN" or "DEBIAN" in path.parts:
                continue
            rel = path.relative_to(staging_dir)
            tar.add(path, arcname=f"./{rel}")
    data_data = data_buf.getvalue()

    with open(output_deb_path, "wb") as handle:
        handle.write(b"!<arch>\n")
        for name, chunk in (
            ("debian-binary", debian_binary),
            ("control.tar.gz", control_data),
            ("data.tar.gz", data_data),
        ):
            mtime = int(time.time())
            hdr = f"{name:<16}{mtime:<12}0     0     100644  {len(chunk):<10}`\n"
            handle.write(hdr.encode("ascii"))
            handle.write(chunk)
            if len(chunk) % 2 != 0:
                handle.write(b"\n")

    return output_deb_path


def _create_linux_desktop_file(config: DesktopAppConfig, dist_dir: Path) -> Path:
    alias = config.resolved_cli_alias
    desktop_file = dist_dir / f"{alias}.desktop"
    generic_name = config.generic_name or config.app_name
    comment = config.comment or f"Cross-Platform {config.app_name}"
    keywords = config.keywords or f"{alias};data-logger;telemetry;"
    desktop_content = (
        "[Desktop Entry]\n"
        "Version=1.0\n"
        "Type=Application\n"
        f"Name={config.app_name}\n"
        f"GenericName={generic_name}\n"
        f"Comment={comment}\n"
        f"Exec={config.exe_name} %F\n"
        f"Icon={alias}\n"
        "Terminal=false\n"
        f"Categories={config.categories}\n"
        f"Keywords={keywords}\n"
        "StartupNotify=true\n"
        f"StartupWMClass={config.exe_name}\n"
    )
    desktop_file.write_text(desktop_content, encoding="utf-8")
    desktop_file.chmod(0o644)
    return desktop_file


def _create_linux_tarball(
    config: DesktopAppConfig,
    dist_dir: Path,
    exe_src: Path,
    desktop_file: Path,
    arch: str,
) -> Path:
    alias = config.resolved_cli_alias
    icon_src = config.resolved_icon_dir / "app_icon.png"
    license_src = config.repo_root / "LICENSE"
    readme_src = config.repo_root / "README.rst"

    tar_path = dist_dir / f"{config.exe_name}-Linux-{arch}.tar.gz"
    print(f"Creating Linux tarball archive: {tar_path} ...")
    with tarfile.open(tar_path, "w:gz") as tar:
        tar.add(exe_src, arcname=config.exe_name)
        tar.add(desktop_file, arcname=f"{alias}.desktop")
        if icon_src.is_file():
            tar.add(icon_src, arcname=f"{alias}.png")
        if license_src.is_file():
            tar.add(license_src, arcname="LICENSE")
        if readme_src.is_file():
            tar.add(readme_src, arcname="README.rst")
    return tar_path


def _build_linux_deb(
    config: DesktopAppConfig,
    dist_dir: Path,
    exe_src: Path,
    desktop_file: Path,
    version: str,
    arch: str,
    deb_arch: str,
) -> list[Path]:
    alias = config.resolved_cli_alias
    icon_src = config.resolved_icon_dir / "app_icon.png"
    license_src = config.repo_root / "LICENSE"
    readme_src = config.repo_root / "README.rst"

    deb_out = dist_dir / f"{config.exe_name}-Linux-{arch}.deb"
    deb_canonical = dist_dir / f"{alias}_{version}_{deb_arch}.deb"
    staging = dist_dir / "deb_staging"
    if staging.exists():
        shutil.rmtree(staging)

    (staging / "DEBIAN").mkdir(parents=True, exist_ok=True)
    (staging / "usr" / "bin").mkdir(parents=True, exist_ok=True)
    (staging / "usr" / "share" / "applications").mkdir(parents=True, exist_ok=True)
    (staging / "usr" / "share" / "pixmaps").mkdir(parents=True, exist_ok=True)
    (staging / "usr" / "share" / "doc" / config.exe_name).mkdir(
        parents=True, exist_ok=True
    )

    desc_body = config.summary or config.comment or config.app_name
    control_content = (
        f"Package: {alias}\n"
        f"Version: {version}\n"
        "Section: utils\n"
        "Priority: optional\n"
        f"Architecture: {deb_arch}\n"
        f"Maintainer: {config.maintainer}\n"
        f"Installed-Size: {int(exe_src.stat().st_size / 1024)}\n"
        f"Description: {config.app_name}\n"
        f" {desc_body}\n"
        f"Homepage: {config.resolved_homepage}\n"
    )
    (staging / "DEBIAN" / "control").write_text(control_content, encoding="utf-8")

    bin_dest = staging / "usr" / "bin" / config.exe_name
    shutil.copy2(exe_src, bin_dest)
    bin_dest.chmod(0o755)

    alias_path = staging / "usr" / "bin" / alias
    try:
        os.symlink(config.exe_name, str(alias_path))
    except OSError:
        shutil.copy2(exe_src, alias_path)
        alias_path.chmod(0o755)

    shutil.copy2(
        desktop_file, staging / "usr" / "share" / "applications" / f"{alias}.desktop"
    )
    if icon_src.is_file():
        shutil.copy2(icon_src, staging / "usr" / "share" / "pixmaps" / f"{alias}.png")
    if license_src.is_file():
        shutil.copy2(
            license_src,
            staging / "usr" / "share" / "doc" / config.exe_name / "copyright",
        )
    if readme_src.is_file():
        shutil.copy2(
            readme_src,
            staging / "usr" / "share" / "doc" / config.exe_name / "README.rst",
        )

    print(f"Building Debian package: {deb_out} ...")
    build_deb_package(staging, deb_out)
    shutil.copy2(deb_out, deb_canonical)
    shutil.rmtree(staging, ignore_errors=True)
    return [deb_out, deb_canonical]


def _build_rpm_via_rpmbuild(
    rpmbuild: str,
    config: DesktopAppConfig,
    dist_dir: Path,
    exe_src: Path,
    desktop_file: Path,
    clean_version: str,
    rpm_arch: str,
    rpm_out: Path,
    rpm_canonical: Path,
) -> list[Path]:
    alias = config.resolved_cli_alias
    icon_src = config.resolved_icon_dir / "app_icon.png"
    license_src = config.repo_root / "LICENSE"

    rpm_top = dist_dir / "rpmbuild"
    if rpm_top.exists():
        shutil.rmtree(rpm_top)
    for subdir in ("BUILD", "BUILDROOT", "RPMS", "SOURCES", "SPECS", "SRPMS"):
        (rpm_top / subdir).mkdir(parents=True, exist_ok=True)

    shutil.copy2(exe_src, rpm_top / "SOURCES" / config.exe_name)
    shutil.copy2(desktop_file, rpm_top / "SOURCES" / f"{alias}.desktop")
    if icon_src.is_file():
        shutil.copy2(icon_src, rpm_top / "SOURCES" / f"{alias}.png")
    if license_src.is_file():
        shutil.copy2(license_src, rpm_top / "SOURCES" / "LICENSE")

    summary = config.summary or config.comment or config.app_name
    description = config.description or summary
    spec_content = (
        f"Name:           {config.exe_name}\n"
        f"Version:        {clean_version}\n"
        "Release:        1\n"
        f"Summary:        {summary}\n"
        f"License:        {config.license_name}\n"
        f"URL:            {config.resolved_homepage}\n"
        "Group:          Applications/System\n"
        "AutoReqProv:    no\n\n"
        "%description\n"
        f"{description}\n\n"
        "%install\n"
        "rm -rf %{buildroot}\n"
        "mkdir -p %{buildroot}/usr/bin\n"
        "mkdir -p %{buildroot}/usr/share/applications\n"
        "mkdir -p %{buildroot}/usr/share/pixmaps\n"
        f"mkdir -p %{{buildroot}}/usr/share/doc/{config.exe_name}\n\n"
        f"install -m 755 %{{_sourcedir}}/{config.exe_name} %{{buildroot}}/usr/bin/{config.exe_name}\n"
        f"ln -sf {config.exe_name} %{{buildroot}}/usr/bin/{alias}\n"
        f"install -m 644 %{{_sourcedir}}/{alias}.desktop "
        f"%{{buildroot}}/usr/share/applications/{alias}.desktop\n"
        f'if [ -f "%{{_sourcedir}}/{alias}.png" ]; then\n'
        f"  install -m 644 %{{_sourcedir}}/{alias}.png "
        f"%{{buildroot}}/usr/share/pixmaps/{alias}.png\n"
        "fi\n"
        'if [ -f "%{_sourcedir}/LICENSE" ]; then\n'
        f"  install -m 644 %{{_sourcedir}}/LICENSE "
        f"%{{buildroot}}/usr/share/doc/{config.exe_name}/LICENSE\n"
        "fi\n\n"
        "%files\n"
        f"/usr/bin/{config.exe_name}\n"
        f"/usr/bin/{alias}\n"
        f"/usr/share/applications/{alias}.desktop\n"
        f"%ghost /usr/share/pixmaps/{alias}.png\n"
        f"%ghost /usr/share/doc/{config.exe_name}/LICENSE\n\n"
        "%changelog\n"
        f"* Fri Nov 06 2026 {config.maintainer} - {clean_version}-1\n"
        "- Multi-platform standalone distribution release\n"
    )
    spec_file = rpm_top / "SPECS" / f"{config.exe_name}.spec"
    spec_file.write_text(spec_content, encoding="utf-8")

    print(f"Compiling RPM package with rpmbuild: {rpm_out} ...")
    subprocess.run(
        [
            rpmbuild,
            "-bb",
            "--define",
            f"_topdir {rpm_top.resolve()}",
            "--target",
            rpm_arch,
            str(spec_file.resolve()),
        ],
        check=True,
    )

    produced: list[Path] = []
    built_rpms = list((rpm_top / "RPMS").rglob("*.rpm"))
    if built_rpms:
        shutil.copy2(built_rpms[0], rpm_out)
        shutil.copy2(built_rpms[0], rpm_canonical)
        produced.extend([rpm_out, rpm_canonical])
    shutil.rmtree(rpm_top, ignore_errors=True)
    return produced


def _build_linux_rpm(
    config: DesktopAppConfig,
    dist_dir: Path,
    exe_src: Path,
    desktop_file: Path,
    clean_version: str,
    arch: str,
    rpm_arch: str,
    skip_deb: bool,
) -> list[Path]:
    alias = config.resolved_cli_alias
    rpm_out = dist_dir / f"{config.exe_name}-Linux-{arch}.rpm"
    rpm_canonical = dist_dir / f"{alias}-{clean_version}-1.{rpm_arch}.rpm"
    rpmbuild = shutil.which("rpmbuild")
    alien = shutil.which("alien")

    if rpmbuild:
        return _build_rpm_via_rpmbuild(
            rpmbuild,
            config,
            dist_dir,
            exe_src,
            desktop_file,
            clean_version,
            rpm_arch,
            rpm_out,
            rpm_canonical,
        )

    deb_path = dist_dir / f"{config.exe_name}-Linux-{arch}.deb"
    if alien and not skip_deb and deb_path.is_file():
        print(f"Converting Debian package to RPM using alien: {rpm_out} ...")
        subprocess.run(
            [alien, "-r", "-c", f"--target={rpm_arch}", str(deb_path)],
            cwd=dist_dir,
            check=True,
        )
        for rpm_file in dist_dir.glob("*.rpm"):
            if rpm_file not in (rpm_out, rpm_canonical):
                shutil.copy2(rpm_file, rpm_out)
                shutil.copy2(rpm_file, rpm_canonical)
                return [rpm_out, rpm_canonical]
        return []

    print(
        "Notice: Neither rpmbuild nor alien found; skipping RPM package generation "
        "(standalone Linux binary, tarball, and Debian .deb packages ready)."
    )
    return []


def package_linux_artifacts(
    config: DesktopAppConfig,
    dist_dir: Path,
    version: str,
    arch: str,
    skip_deb: bool = False,
    skip_rpm: bool = False,
) -> list[Path]:
    """Generate standalone Linux executable copies, tarball, Debian (.deb), and RPM (.rpm) packages."""
    exe_src = dist_dir / config.exe_name
    if not exe_src.is_file():
        raise FileNotFoundError(f"Expected Linux executable not found at: {exe_src}")

    arch_exe = dist_dir / f"{config.exe_name}-Linux-{arch}"
    shutil.copy2(exe_src, arch_exe)
    arch_exe.chmod(0o755)
    results = [arch_exe]

    desktop_file = _create_linux_desktop_file(config, dist_dir)
    results.append(_create_linux_tarball(config, dist_dir, exe_src, desktop_file, arch))

    deb_arch = "amd64" if arch in ("x64", "x86_64") else arch
    rpm_arch = "x86_64" if arch in ("x64", "amd64") else arch
    clean_version = version.replace("-", ".")

    if not skip_deb:
        results.extend(
            _build_linux_deb(
                config, dist_dir, exe_src, desktop_file, version, arch, deb_arch
            )
        )

    if not skip_rpm:
        results.extend(
            _build_linux_rpm(
                config,
                dist_dir,
                exe_src,
                desktop_file,
                clean_version,
                arch,
                rpm_arch,
                skip_deb,
            )
        )

    return results


def _build_config_from_args(args: argparse.Namespace) -> DesktopAppConfig:
    repo_root = Path(args.repo_root).resolve() if args.repo_root else Path.cwd()
    preset_key = args.preset or ""
    if preset_key:
        if preset_key not in APP_PRESETS:
            raise ValueError(f"Unknown app preset: {preset_key!r}")
        base = replace(APP_PRESETS[preset_key], repo_root=repo_root)
    else:
        if not (args.app_name and args.exe_name and args.package_name):
            raise ValueError(
                "Either --preset or all of --app-name, --exe-name, and --package-name are required."
            )
        base = DesktopAppConfig(
            app_name=args.app_name,
            exe_name=args.exe_name,
            package_name=args.package_name,
            repo_root=repo_root,
        )

    extra_hidden = tuple(
        item.strip()
        for raw in args.extra_hidden_imports
        for item in raw.split(",")
        if item.strip()
    )
    merged_hidden = tuple(dict.fromkeys((*base.extra_hidden_imports, *extra_hidden)))

    updates: dict[str, object] = {"extra_hidden_imports": merged_hidden}
    if args.app_name:
        updates["app_name"] = args.app_name
    if args.exe_name:
        updates["exe_name"] = args.exe_name
    if args.package_name:
        updates["package_name"] = args.package_name
    if args.cli_alias:
        updates["cli_alias"] = args.cli_alias
    if args.app_id:
        updates["app_id"] = args.app_id
    if args.icon_dir:
        updates["icon_dir"] = Path(args.icon_dir).resolve()
    if args.entry_script:
        updates["entry_script"] = Path(args.entry_script).resolve()
    if args.extra_data:
        updates["extra_data"] = (*base.extra_data, *args.extra_data)
    if args.windows_dll_dir:
        updates["windows_dll_dirs"] = (
            *base.windows_dll_dirs,
            *(Path(p).resolve() for p in args.windows_dll_dir),
        )
    if args.windows_dll_env_var:
        updates["windows_dll_env_vars"] = (
            *base.windows_dll_env_vars,
            *args.windows_dll_env_var,
        )
    if args.include_openssl_dlls:
        updates["include_openssl_dlls"] = True

    return replace(base, **updates)


def build_arg_parser(default_preset: str = "") -> argparse.ArgumentParser:
    """Create the CLI argument parser for desktop application packaging."""
    parser = argparse.ArgumentParser(
        description="Package a Python/SWIG desktop application for OS distribution."
    )
    parser.add_argument(
        "--preset",
        choices=["", *sorted(APP_PRESETS.keys())],
        default=default_preset,
        help="Optional built-in application preset.",
    )
    parser.add_argument(
        "--repo-root",
        default="",
        help="Repository root directory (defaults to current working directory).",
    )
    parser.add_argument(
        "--app-name", default="", help="Human-readable application name."
    )
    parser.add_argument("--exe-name", default="", help="Executable / bundle base name.")
    parser.add_argument(
        "--package-name", default="", help="Python package directory name."
    )
    parser.add_argument("--cli-alias", default="", help="Kebab-case CLI/package alias.")
    parser.add_argument("--app-id", default="", help="macOS bundle identifier.")
    parser.add_argument(
        "--icon-dir",
        default="",
        help="Directory containing app_icon.{icns,ico,png} and static GUI assets.",
    )
    parser.add_argument(
        "--entry-script",
        default="",
        help="Path to the desktop entry script (defaults to <pkg>/entry_desktop.py).",
    )
    parser.add_argument(
        "--extra-hidden-imports",
        action="append",
        default=[],
        help="Extra PyInstaller hidden imports (repeatable or comma-separated).",
    )
    parser.add_argument(
        "--extra-data",
        action="append",
        default=[],
        help="Additional PyInstaller --add-data specs (repeatable).",
    )
    parser.add_argument(
        "--windows-dll-dir",
        action="append",
        default=[],
        help="Additional directory to search for Windows runtime DLLs (repeatable).",
    )
    parser.add_argument(
        "--windows-dll-env-var",
        action="append",
        default=[],
        help="Environment variable pointing to Windows runtime DLL directories (repeatable).",
    )
    parser.add_argument(
        "--include-openssl-dlls",
        action="store_true",
        help="Auto-discover and bundle Windows OpenSSL runtime DLLs.",
    )
    parser.add_argument(
        "--platform",
        choices=["auto", "windows", "macos", "linux"],
        default="auto",
        help="Target platform to package (defaults to current OS).",
    )
    parser.add_argument(
        "--version",
        default="",
        help="Override version string (defaults to src/version.cpp).",
    )
    parser.add_argument(
        "--dist-dir",
        type=Path,
        default=None,
        help="Target output directory for distributions (defaults to <repo-root>/dist).",
    )
    parser.add_argument(
        "--skip-dmg",
        action="store_true",
        help="Skip macOS DMG creation.",
    )
    parser.add_argument(
        "--skip-installer",
        action="store_true",
        help="Skip Windows Inno Setup installer and MSIX compilation.",
    )
    parser.add_argument(
        "--skip-deb",
        action="store_true",
        help="Skip Linux Debian .deb package creation.",
    )
    parser.add_argument(
        "--skip-rpm",
        action="store_true",
        help="Skip Linux Red Hat .rpm package creation.",
    )
    return parser


def main(
    argv: list[str] | None = None,
    default_preset: str = "",
) -> int:
    """CLI entrypoint for packaging desktop applications."""
    parser = build_arg_parser(default_preset=default_preset)
    args = parser.parse_args(argv)
    config = _build_config_from_args(args)

    target_os = resolve_platform(args.platform)
    ver = args.version or read_version(config)
    dist_dir = (args.dist_dir or (config.repo_root / "dist")).resolve()
    build_dir = (config.repo_root / "build_pyinstaller").resolve()

    dist_dir.mkdir(parents=True, exist_ok=True)
    build_dir.mkdir(parents=True, exist_ok=True)

    print(f"Packaging {config.app_name} v{ver} for [{target_os}]...")
    cmd = build_pyinstaller_cmd(config, target_os, dist_dir, build_dir)
    print("Running PyInstaller command:")
    print(" ".join(cmd))
    subprocess.run(cmd, check=True)

    arch = platform.machine().lower()
    if arch in ("x86_64", "amd64"):
        arch = "x64"

    if target_os == "macos":
        if not args.skip_dmg:
            dmg = package_macos_dmg(config, dist_dir, ver, arch)
            print(f"Generated macOS DMG: {dmg}")
    elif target_os == "windows":
        artifacts = package_windows_artifacts(
            config, dist_dir, ver, arch, skip_installer=args.skip_installer
        )
        print("Generated Windows artifacts:")
        for artifact in artifacts:
            print(f"  - {artifact}")
    elif target_os == "linux":
        artifacts = package_linux_artifacts(
            config,
            dist_dir,
            ver,
            arch,
            skip_deb=args.skip_deb,
            skip_rpm=args.skip_rpm,
        )
        print("Generated Linux artifacts:")
        for artifact in artifacts:
            print(f"  - {artifact}")

    print("\nPackaging completed successfully!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
