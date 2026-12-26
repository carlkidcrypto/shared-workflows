"""Unit tests for scripts/bundle_native_package.py."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bundle_native_package as bnp  # noqa: E402


def test_macos_is_external_dep(tmp_path: Path) -> None:
    own = tmp_path / "libfoo.dylib"
    assert not bnp._macos_is_external_dep(str(own), own)
    assert not bnp._macos_is_external_dep("libfoo.dylib", own)
    assert not bnp._macos_is_external_dep("@loader_path/libbar.dylib", own)
    assert not bnp._macos_is_external_dep("@executable_path/libbar.dylib", own)
    assert not bnp._macos_is_external_dep("@rpath/Python.framework/Python", own)
    assert not bnp._macos_is_external_dep("/usr/lib/libSystem.B.dylib", own)
    assert not bnp._macos_is_external_dep(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation", own
    )
    assert bnp._macos_is_external_dep("/opt/homebrew/lib/libnetsnmp.45.dylib", own)
    assert bnp._macos_is_external_dep("@rpath/libcrypto.3.dylib", own)


def test_macos_resolve_dep(tmp_path: Path) -> None:
    lib_dir = tmp_path / "brew_lib"
    lib_dir.mkdir()
    direct_lib = tmp_path / "libdirect.dylib"
    direct_lib.write_bytes(b"macho")
    rpath_lib = lib_dir / "libcrypto.3.dylib"
    rpath_lib.write_bytes(b"macho")

    assert bnp._macos_resolve_dep(str(direct_lib), []) == direct_lib.resolve()
    assert (
        bnp._macos_resolve_dep("@rpath/libcrypto.3.dylib", [lib_dir])
        == rpath_lib.resolve()
    )
    assert bnp._macos_resolve_dep("@rpath/libmissing.dylib", [lib_dir]) is None


def test_bundle_and_verify_macos(tmp_path: Path) -> None:
    src_libs = tmp_path / "external_libs"
    src_libs.mkdir()
    lib_a = src_libs / "liba.dylib"
    lib_b = src_libs / "libb.dylib"
    lib_a.write_bytes(b"liba")
    lib_b.write_bytes(b"libb")

    artifact_dir = tmp_path / "pkg"
    artifact_dir.mkdir()
    artifact = artifact_dir / "_native.so"
    artifact.write_bytes(b"native")
    libs_dir = artifact_dir / ".dylibs"

    rewritten: set[str] = set()

    def _fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        if cmd[0] == "otool":
            target = Path(cmd[2])
            if target.name == "_native.so":
                if "_native.so" in rewritten:
                    out = (
                        f"{target}:\n"
                        "\t@loader_path/.dylibs/liba.dylib (compatibility version 1.0.0)\n"
                        "\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0)\n"
                    )
                else:
                    out = (
                        f"{target}:\n"
                        f"\t{lib_a} (compatibility version 1.0.0)\n"
                        "\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0)\n"
                    )
                return SimpleNamespace(stdout=out, stderr="", returncode=0)
            if target.name == "liba.dylib":
                if "liba.dylib" in rewritten:
                    out = f"{target}:\n\t@loader_path/libb.dylib (compatibility version 1.0.0)\n"
                else:
                    out = f"{target}:\n\t@rpath/libb.dylib (compatibility version 1.0.0)\n"
                return SimpleNamespace(stdout=out, stderr="", returncode=0)
            return SimpleNamespace(
                stdout=f"{target}:\n\t/usr/lib/libSystem.B.dylib (compatibility version 1.0.0)\n",
                stderr="",
                returncode=0,
            )
        if cmd[0] == "install_name_tool" and "-change" in cmd:
            rewritten.add(Path(cmd[-1]).name)
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    with (
        patch.object(bnp.sys, "platform", "darwin"),
        patch.object(bnp.subprocess, "run", side_effect=_fake_run),
        patch.object(bnp.shutil, "which", return_value="/usr/bin/codesign"),
    ):
        report = bnp.bundle_artifact(
            artifact,
            libs_dir=libs_dir,
            extra_search_dirs=[src_libs],
            project="ezsnmp_data_logger",
        )

    assert report["ok"] is True
    assert report["bundled_libraries"] == ["liba.dylib", "libb.dylib"]
    assert (libs_dir / "liba.dylib").is_file()
    assert (libs_dir / "libb.dylib").is_file()


def test_linux_bundle_and_verify_with_prefix_collision_safety(tmp_path: Path) -> None:
    ext_dir = tmp_path / "libs_external"
    ext_dir.mkdir()
    ext_so = ext_dir / "libcustom.so.1"
    ext_so.write_bytes(b"elf")

    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    artifact = pkg_dir / "_mod.so"
    artifact.write_bytes(b"elf")
    libs_dir = pkg_dir / "libs"

    patchelf_calls: list[list[str]] = []

    def _fake_run(cmd: list[str], **kwargs: object) -> SimpleNamespace:
        if cmd[0] == "ldd":
            target = Path(cmd[1])
            env = kwargs.get("env", {})
            if target == artifact and "LD_LIBRARY_PATH" in env:
                # Initial discovery run
                out = (
                    "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x0)\n"
                    f"\tlibcustom.so.1 => {ext_so} (0x0)\n"
                )
            elif target == artifact:
                # Verification run (clean_env=True) points into bundled libs_dir
                out = (
                    "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x0)\n"
                    f"\tlibcustom.so.1 => {libs_dir / 'libcustom.so.1'} (0x0)\n"
                )
            else:
                out = "\tlibc.so.6 => /lib/x86_64-linux-gnu/libc.so.6 (0x0)\n"
            return SimpleNamespace(stdout=out, stderr="", returncode=0)
        if "patchelf" in cmd[0]:
            patchelf_calls.append(cmd)
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    with (
        patch.dict(os.environ, {"LD_LIBRARY_PATH": str(ext_dir)}),
        patch.object(bnp.sys, "platform", "linux"),
        patch.object(bnp.subprocess, "run", side_effect=_fake_run),
        patch.object(bnp.shutil, "which", return_value="/usr/bin/patchelf"),
    ):
        report = bnp.bundle_artifact(artifact, libs_dir=libs_dir)

    assert report["ok"] is True
    assert report["bundled_libraries"] == ["libcustom.so.1"]
    assert any(
        "--set-rpath" in call and "$ORIGIN/libs" in call for call in patchelf_calls
    )

    # Verify prefix collision: /tmp/.../libs2/libfoo.so is NOT considered inside /tmp/.../libs
    sibling_dir = pkg_dir / "libs2"
    sibling_dir.mkdir()
    outside_so = sibling_dir / "libfoo.so"
    outside_so.write_bytes(b"elf")

    def _fake_ldd_outside(_cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            stdout=(
                f"\tlibfoo.so => {outside_so} (0x0)\n" "\tlibmissing.so => not found\n"
            ),
            stderr="",
            returncode=0,
        )

    with (
        patch.object(bnp.sys, "platform", "linux"),
        patch.object(bnp.subprocess, "run", side_effect=_fake_ldd_outside),
    ):
        bad_report = bnp.verify_self_contained(artifact, libs_dir)

    assert bad_report["ok"] is False
    deps = {d["dependency"] for d in bad_report["external_dependencies"]}
    assert str(outside_so) in deps
    assert "libmissing.so" in deps


def test_windows_transitive_dll_bundling_and_verification(tmp_path: Path) -> None:
    search_dir = tmp_path / "vcpkg_bin"
    search_dir.mkdir()
    # Case-insensitive DLL match + transitive dependency
    (search_dir / "NetSNMP.DLL").write_bytes(b"\x00libcrypto-3-x64.dll\x00kernel32.dll")
    (search_dir / "libcrypto-3-x64.dll").write_bytes(b"\x00vcruntime140.dll\x00")

    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    artifact = pkg_dir / "_mod.pyd"
    artifact.write_bytes(
        b"\x00netsnmp.dll\x00python312.dll\x00KERNEL32.dll\x00_mod.pyd\x00"
    )

    with patch.object(bnp.sys, "platform", "win32"):
        report = bnp.bundle_artifact(
            artifact,
            libs_dir=pkg_dir,
            extra_search_dirs=[search_dir],
            project="ezsnmp_data_logger",
        )

    assert report["ok"] is True
    assert report["bundled_libraries"] == ["NetSNMP.DLL", "libcrypto-3-x64.dll"]

    # Missing DLL triggers verification failure
    artifact_missing = pkg_dir / "_broken.pyd"
    artifact_missing.write_bytes(b"\x00missing_dep.dll\x00")
    with patch.object(bnp.sys, "platform", "win32"):
        bad_report = bnp.verify_self_contained(artifact_missing, pkg_dir)
    assert bad_report["ok"] is False
    assert bad_report["external_dependencies"] == [
        {"binary": "_broken.pyd", "dependency": "missing_dep.dll"}
    ]


def test_collect_search_dirs_presets_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    curl_dir = tmp_path / "curl_bin"
    custom_dir = tmp_path / "custom_bin"
    curl_dir.mkdir()
    custom_dir.mkdir()
    monkeypatch.setenv("PURPLEAIR_CURL_BIN_DIR", str(curl_dir))
    monkeypatch.setenv("CUSTOM_LIB_DIR", str(custom_dir))

    dirs = bnp.collect_search_dirs(
        extra_search_dirs=[custom_dir],
        project="purpleair_data_logger",
        extra_env_vars=["CUSTOM_LIB_DIR"],
    )
    assert curl_dir.resolve() in dirs
    assert custom_dir.resolve() in dirs
    # Deduplicated
    assert sum(1 for d in dirs if d.resolve() == custom_dir.resolve()) == 1


def test_bundle_artifact_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        bnp.bundle_artifact(tmp_path / "nonexistent.so")


def test_main_cli_json_and_verify_only(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    artifact = tmp_path / "mod.pyd"
    artifact.write_bytes(b"\x00kernel32.dll\x00")

    with patch.object(bnp.sys, "platform", "win32"):
        rc = bnp.main(
            [
                "mod.pyd",
                "--repo-root",
                str(tmp_path),
                "--package-name",
                "purpleair_data_logger",
                "--verify-only",
                "--json",
            ]
        )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["package_name"] == "purpleair_data_logger"

    # Non-zero return when external dependency is missing
    broken = tmp_path / "broken.pyd"
    broken.write_bytes(b"\x00libcurl.dll\x00")
    with patch.object(bnp.sys, "platform", "win32"):
        rc_fail = bnp.main([str(broken), "--verify-only"])
    assert rc_fail == 1
    captured = capsys.readouterr()
    assert "EXTERNAL-DEPS-FOUND" in captured.out
    assert "libcurl.dll" in captured.err
