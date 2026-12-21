"""Unit tests for swig-cpp-bindings/scripts/verify_swig_multilang.py."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from unittest import mock

_SCRIPT = Path(__file__).resolve().parent.parent / "verify_swig_multilang.py"
_SPEC = importlib.util.spec_from_file_location("verify_swig_multilang", str(_SCRIPT))
assert _SPEC and _SPEC.loader
mod = importlib.util.module_from_spec(_SPEC)
sys.modules["verify_swig_multilang"] = mod
_SPEC.loader.exec_module(mod)


def test_verify_swig_languages_builds_expected_flags(tmp_path: Path):
    seen_cmds: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        seen_cmds.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with (
        mock.patch.object(mod.shutil, "which", return_value="/usr/bin/swig"),
        mock.patch.object(mod.subprocess, "run", side_effect=fake_run),
    ):
        res = mod.verify_swig_languages(
            repo_dir=tmp_path,
            base_interface="swig/interface/purpleairapi_base.i",
            include_dirs=["swig/include", "swig/interface"],
            languages=["python", "javascript", "csharp", "go"],
            go_interface="swig/interface/purpleairapi_go.i",
        )
    assert all(r["ok"] for r in res)
    assert len(seen_cmds) == 4
    assert "-napi" in seen_cmds[1]
    assert str(tmp_path / "swig/interface/purpleairapi_go.i") in seen_cmds[3]
