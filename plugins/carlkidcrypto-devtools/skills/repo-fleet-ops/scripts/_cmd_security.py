"""Shared subprocess argument validation helpers for repo-fleet-ops scripts."""

from __future__ import annotations

import re
from typing import AbstractSet

SAFE_ARG_RE = re.compile(r"^[\x20-\x7e\t\n\r]*$")


def validate_cmd_arg(arg: str, allowed_flags: AbstractSet[str]) -> str:
    """Validate a subprocess argument against a positive character and flag allowlist."""
    if not isinstance(arg, str) or not SAFE_ARG_RE.fullmatch(arg):
        raise ValueError(f"Unsafe subprocess argument: {arg!r}")
    if arg.startswith("-") and arg != "--":
        if arg.split("=", 1)[0] not in allowed_flags:
            raise ValueError(f"Disallowed subprocess flag: {arg!r}")
    return arg


def validate_executable(exe: str, label: str = "gh") -> str:
    """Validate an executable path is a non-empty safe string."""
    if not isinstance(exe, str) or not exe or not SAFE_ARG_RE.fullmatch(exe):
        raise ValueError(f"Invalid {label} executable path: {exe!r}")
    return exe
