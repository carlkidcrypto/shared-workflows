#!/usr/bin/env python3
"""Unit tests for photo-backup-takeout/scripts/sync_takeout_zips.py."""

from __future__ import annotations

import hashlib
import io
import os
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sync_takeout_zips  # noqa: E402


def _make_zip(zip_path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            info = zipfile.ZipInfo(name, date_time=(2025, 6, 15, 12, 30, 0))
            zf.writestr(info, data)


class TestSyncTakeoutZips(unittest.TestCase):
    """Tests for ZIP64-safe Takeout photo archiver."""

    def test_entry_mtime_valid_and_invalid(self):
        good = zipfile.ZipInfo("a.jpg", date_time=(2025, 1, 2, 3, 4, 5))
        self.assertIsInstance(sync_takeout_zips.entry_mtime(good), float)

        old = zipfile.ZipInfo("b.jpg")
        old.date_time = (1970, 1, 1, 0, 0, 0)
        self.assertIsNone(sync_takeout_zips.entry_mtime(old))

    def test_resolve_archive_paths_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            shard_dir, dest = sync_takeout_zips._resolve_archive_paths(
                tmp, "ABC", "ABC123.jpg"
            )
            self.assertTrue(shard_dir.endswith(os.path.join("", "ABC")))
            self.assertTrue(dest.endswith(os.path.join("ABC", "ABC123.jpg")))

            with self.assertRaises(ValueError):
                sync_takeout_zips._resolve_archive_paths(tmp, "../", "a.jpg")
            with self.assertRaises(ValueError):
                sync_takeout_zips._resolve_archive_paths(tmp, "ABC", "../escape.jpg")

    def test_discover_zips_filters_and_handles_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "takeout-001.zip").write_bytes(b"zip1")
            (root / "takeout-002.zip").write_bytes(b"zip2")
            (root / "other.txt").write_text("ignore", encoding="utf-8")

            found = sync_takeout_zips._discover_zips(str(root / "takeout-*.zip"))
            self.assertEqual(len(found), 2)
            self.assertTrue(found[0].endswith("takeout-001.zip"))
            self.assertEqual(
                sync_takeout_zips._discover_zips(str(root / "missing" / "*.zip")), []
            )

    def test_main_copies_dedups_and_spills_to_temp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "archive"
            archive.mkdir()
            zip_path = root / "takeout-001.zip"

            img_small = b"small-photo-bytes"
            img_large = b"L" * 2048
            _make_zip(
                zip_path,
                {
                    "Takeout/Google Photos/2025/photo1.jpg": img_small,
                    "Takeout/Google Photos/2025/photo1_dup.jpg": img_small,
                    "Takeout/Google Photos/2025/photo1.jpg.json": b'{"meta":1}',
                    "Takeout/Google Photos/2025/empty.jpg": b"",
                    "Takeout/Google Photos/2025/big.png": img_large,
                    "OtherFolder/skip.jpg": b"ignored",
                },
            )

            # Dry-run first: writes nothing
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                rc = sync_takeout_zips.main(
                    [
                        "--source-glob",
                        str(root / "takeout-*.zip"),
                        "--archive-root",
                        str(archive),
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc, 0)
            self.assertEqual(list(archive.iterdir()), [])

            # Real run with tiny mem_limit so big.png spills to temp file
            totals = {
                "ZipsProcessed": 0,
                "Scanned": 0,
                "NewAdded": 0,
                "AlreadyInArchive": 0,
                "SkippedExcluded": 0,
                "SkippedEmpty": 0,
                "Errors": 0,
            }
            errors: list[str] = []
            with redirect_stdout(io.StringIO()):
                sync_takeout_zips.sync_zip(
                    str(zip_path),
                    str(archive),
                    "Takeout/Google Photos/",
                    False,
                    set(),
                    totals,
                    errors,
                    mem_limit=512,
                    chunk_size=256,
                )

            self.assertEqual(errors, [])
            self.assertEqual(totals["NewAdded"], 2)
            self.assertEqual(totals["AlreadyInArchive"], 1)
            self.assertEqual(totals["SkippedExcluded"], 1)
            self.assertEqual(totals["SkippedEmpty"], 1)

            digest_small = hashlib.sha256(img_small).hexdigest().upper()
            digest_large = hashlib.sha256(img_large).hexdigest().upper()
            self.assertTrue(
                (archive / digest_small[:3] / f"{digest_small}.jpg").is_file()
            )
            self.assertTrue(
                (archive / digest_large[:3] / f"{digest_large}.png").is_file()
            )

    def test_main_error_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                rc_missing_root = sync_takeout_zips.main(
                    [
                        "--source-glob",
                        str(root / "*.zip"),
                        "--archive-root",
                        str(root / "does-not-exist"),
                    ]
                )
            self.assertEqual(rc_missing_root, 2)

            archive = root / "archive"
            archive.mkdir()
            with redirect_stderr(io.StringIO()):
                rc_no_zips = sync_takeout_zips.main(
                    [
                        "--source-glob",
                        str(root / "none-*.zip"),
                        "--archive-root",
                        str(archive),
                    ]
                )
            self.assertEqual(rc_no_zips, 2)

            # Corrupt zip returns exit code 1
            bad_zip = root / "bad.zip"
            bad_zip.write_bytes(b"not a zip")
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                rc_bad = sync_takeout_zips.main(
                    [
                        "--source-glob",
                        str(root / "bad.zip"),
                        "--archive-root",
                        str(archive),
                    ]
                )
            self.assertEqual(rc_bad, 1)


if __name__ == "__main__":
    unittest.main()
