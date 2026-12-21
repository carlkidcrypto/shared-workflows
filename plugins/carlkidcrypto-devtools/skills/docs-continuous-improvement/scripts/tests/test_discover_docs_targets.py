"""Unit tests for docs-continuous-improvement/scripts/discover_docs_targets.py."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

_SCRIPT = Path(__file__).resolve().parent.parent / "discover_docs_targets.py"
_SPEC = importlib.util.spec_from_file_location("discover_docs_targets", str(_SCRIPT))
assert _SPEC and _SPEC.loader
mod = importlib.util.module_from_spec(_SPEC)
sys.modules["discover_docs_targets"] = mod
_SPEC.loader.exec_module(mod)


def test_list_open_docs_prs_filters_docs_only():
    fake_prs = [
        {
            "number": 10,
            "title": "[docs-improvement] Fix README",
            "headRefName": "docs/fix",
            "baseRefName": "main",
            "labels": [],
        },
        {
            "number": 11,
            "title": "feat: add widget",
            "headRefName": "feat/widget",
            "baseRefName": "main",
            "labels": [],
        },
    ]
    proc = subprocess.CompletedProcess(
        ["gh"], 0, stdout=json.dumps(fake_prs), stderr=""
    )
    with mock.patch.object(mod, "_run", return_value=proc):
        matched = mod.list_open_docs_prs("/usr/bin/gh", "carlkidcrypto/ezsnmp")
    assert [m["number"] for m in matched] == [10]
