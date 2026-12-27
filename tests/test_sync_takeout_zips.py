"""Unit tests for sync_takeout_zips.py."""

from __future__ import annotations

import hashlib
import importlib.util
import zipfile
from pathlib import Path

SCRIPT_PATH = (
    Path(__file__).resolve().parent.parent
    / "plugins"
    / "carlkidcrypto-devtools"
    / "skills"
    / "photo-backup-takeout"
    / "scripts"
    / "sync_takeout_zips.py"
)

spec = importlib.util.spec_from_file_location("sync_takeout_zips", SCRIPT_PATH)
assert spec is not None and spec.loader is not None
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def _make_takeout_zip(zip_path: Path, entries: dict[str, bytes]) -> None:
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zi = zipfile.ZipInfo(name, date_time=(2026, 6, 15, 12, 30, 0))
            zf.writestr(zi, data)


def test_sync_zip_archives_media_skips_exclusions_and_deduplicates(
    tmp_path: Path,
) -> None:
    archive_root = tmp_path / "photos_merged"
    archive_root.mkdir()
    zip_path = tmp_path / "takeout-20261226-1-001.zip"

    photo_bytes = b"fake-jpeg-payload-123456"
    digest = hashlib.sha256(photo_bytes).hexdigest().upper()

    _make_takeout_zip(
        zip_path,
        {
            "Takeout/archive_browser.html": b"<html>ignored</html>",
            "Takeout/Google Photos/2026/IMG_001.jpg": photo_bytes,
            "Takeout/Google Photos/2026/IMG_001.jpg.json": b'{"title": "IMG_001"}',
            "Takeout/Google Photos/2026/empty.jpg": b"",
            "Takeout/Google Photos/2026/IMG_001_copy.jpg": photo_bytes,
        },
    )

    rc = mod.main(
        [
            "--source-glob",
            str(tmp_path / "takeout-*.zip"),
            "--archive-root",
            str(archive_root),
        ]
    )
    assert rc == 0

    expected_file = archive_root / digest[:3] / f"{digest}.jpg"
    assert expected_file.is_file()
    assert expected_file.read_bytes() == photo_bytes


def test_sync_zip_dry_run_writes_nothing(tmp_path: Path) -> None:
    archive_root = tmp_path / "photos_merged"
    archive_root.mkdir()
    zip_path = tmp_path / "takeout-dry.zip"
    _make_takeout_zip(zip_path, {"Takeout/Google Photos/2026/A.HEIC": b"heic-data"})

    rc = mod.main(
        [
            "--source-glob",
            str(zip_path),
            "--archive-root",
            str(archive_root),
            "--dry-run",
        ]
    )
    assert rc == 0
    assert list(archive_root.iterdir()) == []


def test_sync_zip_large_entry_temp_spill_path(tmp_path: Path) -> None:
    archive_root = tmp_path / "photos_merged"
    archive_root.mkdir()
    zip_path = tmp_path / "takeout-large.zip"
    video_bytes = b"V" * 4096
    digest = hashlib.sha256(video_bytes).hexdigest().upper()
    _make_takeout_zip(zip_path, {"Takeout/Google Photos/2026/clip.MP4": video_bytes})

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
    # Force temp-file spill by setting mem_limit smaller than entry size
    mod.sync_zip(
        str(zip_path),
        str(archive_root),
        "Takeout/Google Photos/",
        False,
        set(),
        totals,
        errors,
        mem_limit=512,
        chunk_size=256,
    )
    assert errors == []
    assert totals["NewAdded"] == 1
    assert (archive_root / digest[:3] / f"{digest}.MP4").read_bytes() == video_bytes


def test_main_error_codes(tmp_path: Path) -> None:
    # Missing archive root -> 2
    assert (
        mod.main(
            [
                "--source-glob",
                str(tmp_path / "*.zip"),
                "--archive-root",
                str(tmp_path / "nope"),
            ]
        )
        == 2
    )
    # Empty glob -> 2
    archive_root = tmp_path / "photos_merged"
    archive_root.mkdir()
    assert (
        mod.main(
            [
                "--source-glob",
                str(tmp_path / "none*.zip"),
                "--archive-root",
                str(archive_root),
            ]
        )
        == 2
    )


def test_delete_processed_zips_only_deletes_clean_zips_never_other_files(
    tmp_path: Path,
) -> None:
    archive_root = tmp_path / "photos_merged"
    archive_root.mkdir()
    zip_path = tmp_path / "takeout-clean.zip"
    sibling_file = tmp_path / "keep_me.txt"
    sibling_file.write_text("do not delete", encoding="utf-8")
    _make_takeout_zip(zip_path, {"Takeout/Google Photos/2026/IMG.jpg": b"photo-bytes"})

    # Dry-run must NOT delete the zip
    assert (
        mod.main(
            [
                "--source-glob",
                str(zip_path),
                "--archive-root",
                str(archive_root),
                "--dry-run",
                "--delete-processed-zips",
            ]
        )
        == 0
    )
    assert zip_path.is_file()
    assert sibling_file.is_file()

    # Real run with Err=0 deletes ONLY the processed .zip, never sibling files
    assert (
        mod.main(
            [
                "--source-glob",
                str(zip_path),
                "--archive-root",
                str(archive_root),
                "--delete-processed-zips",
            ]
        )
        == 0
    )
    assert not zip_path.exists()
    assert sibling_file.is_file()

    # Safety guard refuses non-.zip paths
    assert mod._safe_delete_processed_zip(str(sibling_file)) is False
    assert sibling_file.is_file()


def test_power_loss_state_file_resume_and_atomic_part_writes(tmp_path: Path) -> None:
    archive_root = tmp_path / "photos_merged"
    archive_root.mkdir()
    state_file = tmp_path / "state" / "takeout_sync_state.json"

    zip1 = tmp_path / "takeout-001.zip"
    _make_takeout_zip(zip1, {"Takeout/Google Photos/2026/A.jpg": b"photo-A"})

    # Run 1: processes zip1 and persists atomic state file
    assert (
        mod.main(
            [
                "--source-glob",
                str(tmp_path / "takeout-*.zip"),
                "--archive-root",
                str(archive_root),
                "--state-file",
                str(state_file),
            ]
        )
        == 0
    )
    assert state_file.is_file()
    # Verify no leftover .part files exist anywhere in archive_root
    assert list(archive_root.rglob("*.part.*")) == []
    state = mod.load_state(str(state_file))
    assert "takeout-001.zip" in state["completed_zips"]
    assert state["completed_zips"]["takeout-001.zip"]["errors"] == 0
    assert state["in_progress"] is None

    # Simulate power-loss resume after zip2 arrives: zip1 is skipped, zip2 is processed
    zip2 = tmp_path / "takeout-002.zip"
    _make_takeout_zip(zip2, {"Takeout/Google Photos/2026/B.jpg": b"photo-B"})
    assert (
        mod.main(
            [
                "--source-glob",
                str(tmp_path / "takeout-*.zip"),
                "--archive-root",
                str(archive_root),
                "--state-file",
                str(state_file),
            ]
        )
        == 0
    )
    state2 = mod.load_state(str(state_file))
    assert set(state2["completed_zips"].keys()) == {
        "takeout-001.zip",
        "takeout-002.zip",
    }
    assert list(archive_root.rglob("*.part.*")) == []


def test_keep_takeout_json_preserves_sidecars_for_librephotos(tmp_path: Path) -> None:
    archive_root = tmp_path / "photos_merged"
    archive_root.mkdir()
    zip_path = tmp_path / "takeout-sidecar.zip"

    img1 = b"photo-one-bytes"
    img2 = b"photo-two-bytes"
    d1 = hashlib.sha256(img1).hexdigest().upper()
    d2 = hashlib.sha256(img2).hexdigest().upper()
    meta1 = b'{"photoTakenTime": {"timestamp": "1700000000"}}'
    meta2 = b'{"photoTakenTime": {"timestamp": "1700000100"}}'

    _make_takeout_zip(
        zip_path,
        {
            "Takeout/Google Photos/2026/IMG_1.jpg": img1,
            "Takeout/Google Photos/2026/IMG_1.jpg.json": meta1,
            "Takeout/Google Photos/2026/IMG_2.HEIC": img2,
            "Takeout/Google Photos/2026/IMG_2.HEIC.supplemental-metadata.json": meta2,
        },
    )

    rc = mod.main(
        [
            "--source-glob",
            str(zip_path),
            "--archive-root",
            str(archive_root),
            "--keep-takeout-json",
        ]
    )
    assert rc == 0
    assert (archive_root / d1[:3] / f"{d1}.jpg").read_bytes() == img1
    assert (archive_root / d1[:3] / f"{d1}.jpg.json").read_bytes() == meta1
    assert (archive_root / d2[:3] / f"{d2}.HEIC").read_bytes() == img2
    assert (archive_root / d2[:3] / f"{d2}.HEIC.json").read_bytes() == meta2


def test_trigger_librephotos_scan_validates_url_and_sends_bearer_token(
    monkeypatch,
) -> None:
    captured: dict[str, object] = {}

    class _FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _fake_urlopen(req, timeout=30):
        captured["url"] = req.full_url
        captured["auth"] = req.get_header("Authorization")
        captured["method"] = req.get_method()
        return _FakeResp()

    monkeypatch.setattr(mod.urllib.request, "urlopen", _fake_urlopen)

    status = mod.trigger_librephotos_scan("https://photos.example.com", token="tok123")
    assert status == 200
    assert captured["url"] == "https://photos.example.com/api/scanphotos/"
    assert captured["auth"] == "Bearer tok123"
    assert captured["method"] == "POST"

    import pytest

    with pytest.raises(ValueError):
        mod.trigger_librephotos_scan("file:///etc/passwd")
