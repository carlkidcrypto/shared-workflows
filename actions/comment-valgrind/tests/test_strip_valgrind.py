"""Unit tests for actions/comment-valgrind/strip_valgrind.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "strip_valgrind.py"
SPEC = importlib.util.spec_from_file_location("strip_valgrind", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def test_strip_valgrind_log_extracts_leak_summary_through_error_summary(
    tmp_path: Path,
) -> None:
    src = tmp_path / "valgrind.out"
    dst = tmp_path / "stripped.log"
    src.write_text(
        "\n".join(
            [
                "==1== Memcheck, a memory error detector",
                "==1== HEAP SUMMARY:",
                "==1==     in use at exit: 100 bytes in 1 blocks",
                "==1== LEAK SUMMARY:",
                "==1==    definitely lost: 0 bytes in 0 blocks",
                "==1==    indirectly lost: 0 bytes in 0 blocks",
                "==1==      possibly lost: 128 bytes in 2 blocks",
                "==1==    still reachable: 400 bytes in 4 blocks",
                "==1==         suppressed: 0 bytes in 0 blocks",
                "==1== Reachable blocks are not shown.",
                "==1== ERROR SUMMARY: 2 errors from 2 contexts (suppressed: 0 from 0)",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    out = mod.strip_valgrind_log(
        src,
        dst,
        tail_lines=5,
        verdict="Native leak check: PASS (0 matching leak blocks)",
    )
    assert dst.read_text(encoding="utf-8") == out
    lines = out.splitlines()
    assert lines[0] == "Native leak check: PASS (0 matching leak blocks)"
    assert lines[1] == "==1== LEAK SUMMARY:"
    assert any("definitely lost: 0 bytes in 0 blocks" in line for line in lines)
    assert any("ERROR SUMMARY: 2 errors" in line for line in lines)
    assert not any("HEAP SUMMARY:" in line for line in lines)


def test_strip_valgrind_log_falls_back_to_tail_when_no_leak_summary(
    tmp_path: Path,
) -> None:
    src = tmp_path / "valgrind.out"
    dst = tmp_path / "stripped.log"
    src.write_text(
        "\n".join([f"==1== line {i}" for i in range(1, 21)]) + "\n",
        encoding="utf-8",
    )
    out = mod.strip_valgrind_log(src, dst, tail_lines=15)
    assert dst.read_text(encoding="utf-8") == out
    assert out.splitlines() == [f"==1== line {i}" for i in range(6, 21)]


def test_strip_valgrind_log_missing_file(tmp_path: Path) -> None:
    dst = tmp_path / "stripped.log"
    rc = mod.main(["--input", str(tmp_path / "missing.out"), "--output", str(dst)])
    assert rc == 0
    assert "valgrind report unavailable" in dst.read_text(encoding="utf-8")


def test_resolve_within_allowed_dirs_rejects_escape(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside.log"
    outside.write_text("nope", encoding="utf-8")
    with pytest.raises(ValueError, match="escapes allowed directories"):
        mod._resolve_within_allowed_dirs(outside, (allowed,))
