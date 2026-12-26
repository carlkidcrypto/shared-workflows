"""Unit tests for scripts/generate_swig_bindings.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import generate_swig_bindings as swig_gen  # noqa: E402


def test_validate_swig_executable_accepts_valid_and_rejects_invalid(
    tmp_path: Path,
) -> None:
    fake_swig = tmp_path / "swig4.2"
    fake_swig.write_text("#!/bin/sh\n", encoding="utf-8")
    assert swig_gen.validate_swig_executable(str(fake_swig)) == str(fake_swig.resolve())

    bad_bin = tmp_path / "python3"
    bad_bin.write_text("#!/bin/sh\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported SWIG executable name"):
        swig_gen.validate_swig_executable(str(bad_bin))

    missing_swig = tmp_path / "swig"
    with pytest.raises(FileNotFoundError, match="SWIG executable not found"):
        swig_gen.validate_swig_executable(str(missing_swig))


def test_build_language_flags_all_targets_and_options(tmp_path: Path) -> None:
    cfg = swig_gen.SwigGenerationConfig(
        interface_file=tmp_path / "demo.i",
        cpp_std="c++17",
        python_threads=True,
        csharp_namespace="DemoNs",
        csharp_dllimport="demo_csharp",
    )

    assert swig_gen.build_language_flags("python", cfg) == [
        "-c++",
        "-std=c++17",
        "-python",
        "-threads",
    ]
    assert swig_gen.build_language_flags("javascript", cfg) == [
        "-c++",
        "-std=c++17",
        "-javascript",
        "-napi",
    ]
    assert swig_gen.build_language_flags("csharp", cfg) == [
        "-c++",
        "-std=c++17",
        "-csharp",
        "-namespace",
        "DemoNs",
        "-dllimport",
        "demo_csharp",
    ]
    assert swig_gen.build_language_flags("go", cfg) == [
        "-c++",
        "-std=c++17",
        "-go",
        "-cgo",
        "-intgosize",
        "64",
    ]

    with pytest.raises(ValueError, match="Unsupported SWIG target language"):
        swig_gen.build_language_flags("ruby", cfg)


def test_generate_for_language_and_cli_json_success(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_swig = tmp_path / "swig"
    fake_swig.write_text("#!/bin/sh\n", encoding="utf-8")
    iface_dir = tmp_path / "interface"
    iface_dir.mkdir()
    iface = iface_dir / "sample.i"
    iface.write_text("%module sample\n", encoding="utf-8")
    inc_dir = tmp_path / "include"
    inc_dir.mkdir()
    out_dir = tmp_path / "out"

    def _fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        out_file = Path(cmd[cmd.index("-o") + 1])
        out_file.write_text("// generated\n", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    with patch.object(swig_gen.subprocess, "run", side_effect=_fake_run):
        rc = swig_gen.main(
            [
                "--interface",
                str(iface),
                "--include-dir",
                str(inc_dir),
                "--output-dir",
                str(out_dir),
                "--languages",
                "python",
                "csharp",
                "--cpp-std",
                "c++17",
                "--csharp-namespace",
                "SampleNs",
                "--wrapper-pattern",
                "{stem}_{lang}_wrap.cxx",
                "--swig",
                str(fake_swig),
                "--json",
            ]
        )

    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["total"] == 2
    assert payload["succeeded"] == 2
    assert payload["failed"] == 0
    assert (out_dir / "python" / "sample_python_wrap.cxx").is_file()
    assert (out_dir / "csharp" / "sample_csharp_wrap.cxx").is_file()


def test_cli_text_output_handles_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_swig = tmp_path / "swig"
    fake_swig.write_text("#!/bin/sh\n", encoding="utf-8")
    iface = tmp_path / "bad.i"
    iface.write_text("%module bad\n", encoding="utf-8")
    out_dir = tmp_path / "out"

    def _failing_run(_cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(returncode=2, stdout="", stderr="syntax error")

    with patch.object(swig_gen.subprocess, "run", side_effect=_failing_run):
        rc = swig_gen.main(
            [
                "--interface",
                str(iface),
                "--out-dir",
                str(out_dir),
                "--languages",
                "all",
                "--swig",
                str(fake_swig),
            ]
        )

    assert rc == 1
    captured = capsys.readouterr()
    assert "[FAIL] python" in captured.out
    assert "syntax error" in captured.err
