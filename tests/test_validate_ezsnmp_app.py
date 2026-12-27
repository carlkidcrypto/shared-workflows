"""Unit tests for validate_ezsnmp_app.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "carlkidcrypto-devtools"
    / "skills"
    / "ezsnmp-live-snmpd-validation"
    / "scripts"
    / "validate_ezsnmp_app.py"
)

spec = importlib.util.spec_from_file_location("validate_ezsnmp_app", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


@pytest.mark.parametrize(
    "name", ["snmpping", "snmpps", "snmpdelta", "encode_keychange"]
)
def test_validate_app_name_accepts_valid(name: str) -> None:
    assert mod.validate_app_name(name) == name


@pytest.mark.parametrize("bad", ["", "SnmpPing", "../evil", "snmp;rm", "a", "a" * 50])
def test_validate_app_name_rejects_invalid(bad: str) -> None:
    with pytest.raises(ValueError):
        mod.validate_app_name(bad)


def test_parse_gcov_summary_and_uncovered() -> None:
    sample = (
        "File '../../ezsnmp/src/net-snmp-5.10-final-patched/snmpping.cpp'\n"
        "Lines executed:87.62% of 315\n"
        "Creating 'snmpping.cpp.gcov'\n"
    )
    assert mod.parse_gcov_summary(sample) == [
        "File '../../ezsnmp/src/net-snmp-5.10-final-patched/snmpping.cpp'",
        "Lines executed:87.62% of 315",
    ]

    gcov_body = "        1:   10: int x = 1;\n    #####:   11: return 0;\n"
    assert mod.extract_uncovered_lines(gcov_body) == ["    #####:   11: return 0;"]


def test_has_shim_target() -> None:
    meson_text = "test_snmpping = executable('test_snmpping')\ntest_snmpping_shim = executable('test_snmpping_shim')\n"
    assert mod.has_shim_target(meson_text, "snmpping") is True
    assert mod.has_shim_target(meson_text, "snmpps") is False


def test_cleanup_artifacts_removes_temp_files(tmp_path: Path) -> None:
    build_dir = tmp_path / "cpp_tests" / "build-validate-snmpping"
    build_dir.mkdir(parents=True)
    (build_dir / "dummy").write_text("x", encoding="utf-8")
    ezsnmp_dir = tmp_path / "ezsnmp"
    (ezsnmp_dir / "src").mkdir(parents=True)
    so_file = ezsnmp_dir / "_netsnmpbase.so"
    so_file.write_text("bin", encoding="utf-8")
    swig_cpp = ezsnmp_dir / "src" / "ezsnmp_netsnmpbase.cpp"
    swig_cpp.write_text("// swig", encoding="utf-8")

    mod.cleanup_artifacts(tmp_path, build_dir, created_symlink=False)

    assert not build_dir.exists()
    assert not so_file.exists()
    assert not swig_cpp.exists()


def test_build_parser_required_args() -> None:
    args = mod.build_parser().parse_args(
        [
            "--worktree",
            "/tmp/wt",
            "--app",
            "snmpping",
            "--skip-python",
            "--show-uncovered",
        ]
    )
    assert args.app == "snmpping"
    assert args.skip_python is True
    assert args.show_uncovered is True
