"""Unit tests for repo-fleet-ops/scripts/sync_pr_stack.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "sync_pr_stack.py"
_SPEC = importlib.util.spec_from_file_location("sync_pr_stack", str(_SCRIPT))
assert _SPEC and _SPEC.loader
mod = importlib.util.module_from_spec(_SPEC)
sys.modules["sync_pr_stack"] = mod
_SPEC.loader.exec_module(mod)


def test_build_stack_edges_bottom_up():
    prs = [
        {"number": 605, "headRefName": "automation/sync", "baseRefName": "main"},
        {
            "number": 606,
            "headRefName": "feature/parity",
            "baseRefName": "automation/sync",
        },
        {
            "number": 607,
            "headRefName": "docs/followup",
            "baseRefName": "feature/parity",
        },
        {"number": 610, "headRefName": "other", "baseRefName": "main"},
    ]
    edges = mod.build_stack_edges(prs)
    assert [(p["number"], c["number"]) for p, c in edges] == [(605, 606), (606, 607)]

    sub_edges = mod.build_stack_edges(prs, root_pr=606)
    assert [(p["number"], c["number"]) for p, c in sub_edges] == [(606, 607)]
