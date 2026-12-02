"""Unit tests for inspect_valgrind_artifacts.py."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inspect_valgrind_artifacts as mod  # noqa: E402


def test_parse_valgrind_log_groups_callers_and_extracts_summary() -> None:
    sample = """==123== 53 bytes in 1 blocks are definitely lost in loss record 1 of 2
==123==    at 0x484F888: malloc (vg_replace_malloc.c:447)
==123==    by 0x4AADCC1: PyUnicode_New (unicodeobject.c:1368)
==123==    by 0xADABB8C: SWIG_mod_exec(_object*) (ezsnmp_netsnmpbase.cpp:21524)
==123==
==123== 64 bytes in 1 blocks are definitely lost in loss record 2 of 2
==123==    at 0x484F888: malloc (vg_replace_malloc.c:447)
==123==    by 0x4AADCC1: PyUnicode_New (unicodeobject.c:1368)
==123==
==123== LEAK SUMMARY:
==123==    definitely lost: 117 bytes in 2 blocks
==123==    indirectly lost: 0 bytes in 0 blocks
==123==      possibly lost: 4,096 bytes in 4 blocks
==123==    still reachable: 200 bytes in 2 blocks
==123==         suppressed: 0 bytes in 0 blocks
"""
    res = mod.parse_valgrind_log(sample)
    assert res["leak_summary_bytes"]["definitely_lost"] == 117
    assert res["leak_summary_bytes"]["indirectly_lost"] == 0
    assert res["leak_summary_bytes"]["possibly_lost"] == 4096
    assert res["definitely_lost_records"] == 2
    assert res["matching_native_records"] == 1
    assert res["top_callers"] == [("PyUnicode_New (unicodeobject.c:1368)", 2)]


def test_main_local_file_json(tmp_path: Path, capsys) -> None:
    out_file = tmp_path / "valgrind_3.14.out"
    out_file.write_text(
        "==1== LEAK SUMMARY:\n==1==    definitely lost: 0 bytes in 0 blocks\n",
        encoding="utf-8",
    )
    rc = mod.main(["--json", str(out_file)])
    assert rc == 0
    stdout = capsys.readouterr().out
    assert '"definitely_lost": 0' in stdout
