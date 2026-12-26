"""Unit tests for scripts/generate_icon_assets.py."""

from __future__ import annotations

import struct
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import generate_icon_assets as icon_gen  # noqa: E402


def _make_minimal_png(width: int, height: int) -> bytes:
    """Return minimal valid PNG header bytes with the given IHDR dimensions."""
    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, height)
        + b"\x08\x06\x00\x00\x00"
        + b"\x00\x00\x00\x00"
    )


def test_write_ico_embeds_png_entries(tmp_path: Path) -> None:
    png_16 = tmp_path / "icon16.png"
    png_256 = tmp_path / "icon256.png"
    png_16.write_bytes(_make_minimal_png(16, 16))
    png_256.write_bytes(_make_minimal_png(256, 256))

    ico_path = tmp_path / "out.ico"
    icon_gen.write_ico([png_16, png_256], ico_path)

    raw = ico_path.read_bytes()
    reserved, ico_type, count = struct.unpack("<HHH", raw[:6])
    assert (reserved, ico_type, count) == (0, 1, 2)

    w1, h1, _, _, planes1, bpp1, size1, off1 = struct.unpack("<BBBBHHII", raw[6:22])
    w2, h2, _, _, planes2, bpp2, size2, off2 = struct.unpack("<BBBBHHII", raw[22:38])
    assert (w1, h1, planes1, bpp1) == (16, 16, 1, 32)
    assert (w2, h2, planes2, bpp2) == (0, 0, 1, 32)
    assert raw[off1 : off1 + size1] == png_16.read_bytes()
    assert raw[off2 : off2 + size2] == png_256.read_bytes()


def test_write_ico_rejects_empty_and_invalid_png(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least one PNG"):
        icon_gen.write_ico([], tmp_path / "empty.ico")

    bad_png = tmp_path / "bad.png"
    bad_png.write_bytes(b"not-a-png")
    with pytest.raises(ValueError, match="Invalid PNG"):
        icon_gen.write_ico([bad_png], tmp_path / "bad.ico")


def test_resolve_logo_source(tmp_path: Path) -> None:
    missing = tmp_path / "missing.jpeg"
    present = tmp_path / "logo.jpeg"
    present.write_bytes(b"img")

    assert icon_gen.resolve_logo_source([missing, present]) == present
    assert icon_gen.resolve_logo_source([missing]) is None


def test_build_icons_skips_when_sips_unavailable(tmp_path: Path) -> None:
    with patch.object(icon_gen.shutil, "which", return_value=None):
        generated = icon_gen.build_icons(tmp_path / "static")
    assert generated == []


def test_build_icons_svg_only_and_iconutil(tmp_path: Path) -> None:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "favicon.svg").write_text("<svg/>", encoding="utf-8")

    commands: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> None:
        commands.append(cmd)
        if cmd[0] == "/usr/bin/sips":
            out_idx = cmd.index("--out") + 1
            size = int(cmd[cmd.index("-z") + 1]) if "-z" in cmd else 512
            Path(cmd[out_idx]).write_bytes(_make_minimal_png(size, size))
        elif cmd[0] == "/usr/bin/iconutil":
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_bytes(b"icns")

    def _fake_which(name: str) -> str | None:
        return {"sips": "/usr/bin/sips", "iconutil": "/usr/bin/iconutil"}.get(name)

    with (
        patch.object(icon_gen.shutil, "which", side_effect=_fake_which),
        patch.object(icon_gen.subprocess, "run", side_effect=_fake_run),
    ):
        rc = icon_gen.main(
            [
                "--static-dir",
                str(static_dir),
                "--logo-output-name",
                "purpleair_logo.png",
                "--logo-output-size",
                "512",
            ]
        )

    assert rc == 0
    assert (static_dir / "favicon.ico").is_file()
    assert (static_dir / "app_icon.ico").is_file()
    assert (static_dir / "app_icon.icns").is_file()
    assert (static_dir / "purpleair_logo.png").is_file()
    assert not (static_dir / ".icon_build_tmp").exists()
    assert any(cmd[0] == "/usr/bin/iconutil" for cmd in commands)


def test_build_icons_with_cropped_brand_logo_and_no_iconutil(tmp_path: Path) -> None:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    logo_src = tmp_path / "ezsnmp_logo.jpeg"
    logo_src.write_bytes(b"jpeg")

    commands: list[list[str]] = []

    def _fake_run(cmd: list[str], **_kwargs: object) -> None:
        commands.append(cmd)
        out_idx = cmd.index("--out") + 1
        size = int(cmd[cmd.index("-z") + 1]) if "-z" in cmd else 1180
        Path(cmd[out_idx]).write_bytes(_make_minimal_png(size, size))

    def _fake_which(name: str) -> str | None:
        return "/usr/bin/sips" if name == "sips" else None

    with (
        patch.object(icon_gen.shutil, "which", side_effect=_fake_which),
        patch.object(icon_gen.subprocess, "run", side_effect=_fake_run),
    ):
        generated = icon_gen.build_icons(
            static_dir,
            logo_candidates=[tmp_path / "missing.jpeg", logo_src],
            logo_output_name="ezsnmp_logo.png",
            logo_output_size=1024,
            logo_crop_size=1180,
        )

    assert (static_dir / "ezsnmp_logo.png") in generated
    assert (static_dir / "app_icon.ico") in generated
    assert not (static_dir / "app_icon.icns").exists()
    assert any("-c" in cmd and "1180" in cmd for cmd in commands)
