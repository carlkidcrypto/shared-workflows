"""Unit tests for shared desktop/build packaging helper scripts."""

from __future__ import annotations

import hashlib
import io
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_utils  # noqa: E402
import install_desktop_launcher  # noqa: E402
import prepare_sqlite3_amalgamation as sqlite_prep  # noqa: E402


def test_resolve_build_jobs_env_and_explicit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EZSNMP_BUILD_JOBS", raising=False)
    monkeypatch.delenv("PURPLEAIR_BUILD_JOBS", raising=False)
    assert build_utils.resolve_build_jobs(cpu_count=8) == 7
    assert build_utils.resolve_build_jobs(explicit_jobs=4, cpu_count=8) == 4
    monkeypatch.setenv("PURPLEAIR_BUILD_JOBS", "auto")
    assert build_utils.resolve_build_jobs(cpu_count=8) == 8
    monkeypatch.setenv("EZSNMP_BUILD_JOBS", "3")
    assert build_utils.resolve_build_jobs(cpu_count=8) == 3


def test_is_python_independent_and_cache_key(tmp_path: Path) -> None:
    src = tmp_path / "engine.cpp"
    hdr = tmp_path / "engine.h"
    src.write_text("int f() { return 1; }\n", encoding="utf-8")
    hdr.write_text("int f();\n", encoding="utf-8")
    assert build_utils.is_python_independent_source(str(src))
    assert not build_utils.is_python_independent_source("foo_wrap.cxx")

    k1 = build_utils.compute_object_cache_key(
        str(src), [str(hdr)], {"cc": "clang"}, [], [], ["-O2"], False, "darwin"
    )
    k2 = build_utils.compute_object_cache_key(
        str(src), [str(hdr)], {"cc": "clang"}, [], [], ["-O2"], False, "darwin"
    )
    assert k1 == k2 and len(k1) == 64


def test_install_desktop_launcher_delegates(tmp_path: Path) -> None:
    called: list[Path | None] = []
    fake_mod = SimpleNamespace(
        install_desktop_launcher=lambda target_dir=None: called.append(target_dir)
        or (tmp_path / "app.desktop")
    )
    with patch.object(
        install_desktop_launcher.importlib, "import_module", return_value=fake_mod
    ):
        rc = install_desktop_launcher.main(
            ["--package", "ezsnmp_data_logger", "--dir", str(tmp_path)]
        )
    assert rc == 0
    assert called == [tmp_path]


def test_ensure_sqlite3_amalgamation_extracts_verified_archive(tmp_path: Path) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for fn in ("sqlite3.c", "sqlite3.h", "sqlite3ext.h"):
            zf.writestr(f"{sqlite_prep.SQLITE_SUBDIR}/{fn}", f"/* {fn} */\n")
    archive_bytes = buf.getvalue()
    archive_sha = hashlib.sha256(archive_bytes).hexdigest()

    def _fake_download(_url: str, dest: Path) -> None:
        dest.write_bytes(archive_bytes)

    out_dir = tmp_path / "sqlite3"
    with (
        patch.object(sqlite_prep, "_download_archive", side_effect=_fake_download),
        patch.object(sqlite_prep, "SQLITE_SHA256", archive_sha),
    ):
        res = sqlite_prep.ensure_sqlite3_amalgamation(out_dir=out_dir)

    assert res == out_dir
    assert (out_dir / "sqlite3.c").is_file()
    assert (out_dir / "sqlite3.h").is_file()
    assert (out_dir / ".sqlite_version").read_text(
        encoding="utf-8"
    ).strip() == sqlite_prep.SQLITE_VERSION
