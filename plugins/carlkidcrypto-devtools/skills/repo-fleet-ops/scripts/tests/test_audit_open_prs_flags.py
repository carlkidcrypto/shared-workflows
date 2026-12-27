"""Regression tests for audit_open_prs.py subprocess flag allowlist."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import audit_open_prs


def test_slurp_and_jq_flags_allowed() -> None:
    assert audit_open_prs._validate_cmd_arg("--slurp") == "--slurp"
    assert audit_open_prs._validate_cmd_arg("-q") == "-q"
