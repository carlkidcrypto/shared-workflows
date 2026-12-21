"""Unit tests for agentic-workflows/scripts/upgrade_gh_aw_fleet.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from unittest import mock

_SCRIPT = Path(__file__).resolve().parent.parent / "upgrade_gh_aw_fleet.py"
_SPEC = importlib.util.spec_from_file_location("upgrade_gh_aw_fleet", str(_SCRIPT))
assert _SPEC and _SPEC.loader
mod = importlib.util.module_from_spec(_SPEC)
sys.modules["upgrade_gh_aw_fleet"] = mod
_SPEC.loader.exec_module(mod)


def test_safe_args_rejects_control_chars():
    assert mod._safe_args(["gh", "aw", "compile"]) == ["gh", "aw", "compile"]
    try:
        mod._safe_args(["gh", "bad\narg"])
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_process_repo_dry_run_and_missing(tmp_path: Path):
    missing = mod.process_repo(
        "nope", "carlkidcrypto", tmp_path, "/usr/bin/gh", apply=False
    )
    assert missing["status"] == "missing-local-clone"

    repo_dir = tmp_path / "ezsnmp"
    repo_dir.mkdir()
    with (
        mock.patch.object(mod, "run_cmd"),
        mock.patch.object(
            mod,
            "list_aw_markdown_workflows",
            return_value=[".github/workflows/docs_continuous_improvement.md"],
        ),
    ):
        res = mod.process_repo(
            "ezsnmp", "carlkidcrypto", tmp_path, "/usr/bin/gh", apply=False
        )
    assert res["status"] == "would-compile"
    assert len(res["workflows"]) == 1
