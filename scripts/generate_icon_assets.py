#!/usr/bin/env python3
"""Generate multi-platform icons, favicons, and desktop application badges.

Generates:
- Browser favicons (`favicon.ico`, `favicon-32x32.png`, `favicon-16x16.png`,
  `apple-touch-icon.png`, `icon-192x192.png`, `icon-512x512.png`).
- Native desktop app icons (`app_icon.png`, `app_icon_256.png`, `app_icon_128.png`,
  `app_icon_64.png`, `app_icon_32.png`, `app_icon_16.png`).
- Multi-resolution Windows ICO (`app_icon.ico`).
- Retina macOS bundle ICNS (`app_icon.icns`, when `iconutil` is available).
- Optional full-resolution brand logo PNG (`--logo-output-name`).
"""

from __future__ import annotations

import argparse
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Sequence

FAVICON_PNG_SIZES: tuple[tuple[str, int], ...] = (
    ("favicon-16x16.png", 16),
    ("favicon-32x32.png", 32),
    ("apple-touch-icon.png", 180),
    ("icon-192x192.png", 192),
    ("icon-512x512.png", 512),
)

FAVICON_ICO_SIZES: tuple[int, ...] = (16, 32, 48)

APP_ICON_SIZES: tuple[tuple[str, int], ...] = (
    ("app_icon.png", 512),
    ("app_icon_256.png", 256),
    ("app_icon_128.png", 128),
    ("app_icon_64.png", 64),
    ("app_icon_32.png", 32),
    ("app_icon_16.png", 16),
)

APP_ICO_FILES: tuple[str, ...] = (
    "app_icon_16.png",
    "app_icon_32.png",
    "app_icon_64.png",
    "app_icon_128.png",
    "app_icon_256.png",
)

MACOS_ICONSET_SIZES: tuple[tuple[str, int], ...] = (
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
)

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_FORMAT = "png"


def write_ico(png_paths: Sequence[Path], output_ico: Path) -> None:
    """Create a multi-resolution Windows ICO file embedding PNG byte streams."""
    if not png_paths:
        raise ValueError("png_paths must contain at least one PNG file")

    entries: list[bytes] = []
    data_blobs: list[bytes] = []
    offset = 6 + len(png_paths) * 16

    for png_path in png_paths:
        png_data = png_path.read_bytes()
        if len(png_data) < 24 or not png_data.startswith(_PNG_SIGNATURE):
            raise ValueError(f"Invalid PNG file: {png_path}")
        width, height = struct.unpack(">II", png_data[16:24])
        ico_w = 0 if width >= 256 else width
        ico_h = 0 if height >= 256 else height
        size = len(png_data)

        entry = struct.pack("<BBBBHHII", ico_w, ico_h, 0, 0, 1, 32, size, offset)
        entries.append(entry)
        data_blobs.append(png_data)
        offset += size

    header = struct.pack("<HHH", 0, 1, len(png_paths))
    with output_ico.open("wb") as handle:
        handle.write(header)
        for entry in entries:
            handle.write(entry)
        for blob in data_blobs:
            handle.write(blob)


def resolve_logo_source(candidates: Sequence[Path]) -> Path | None:
    """Return the first existing file from candidate brand logo paths."""
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _run_sips(
    sips_bin: str,
    src: Path,
    dst: Path,
    *,
    resize: int | None = None,
    crop: int | None = None,
) -> None:
    """Run macOS sips to convert and resize or center-crop an image to PNG."""
    cmd = [sips_bin, "-s", "format", _PNG_FORMAT]
    if resize is not None:
        cmd.extend(["-z", str(resize), str(resize)])
    if crop is not None:
        cmd.extend(["-c", str(crop), str(crop)])
    cmd.extend([str(src), "--out", str(dst)])
    subprocess.run(cmd, check=True, capture_output=True)


def _generate_favicons(
    sips_bin: str, svg_favicon: Path, static_dir: Path, tmp_dir: Path
) -> list[Path]:
    """Generate browser PNG favicons and multi-resolution favicon.ico."""
    generated: list[Path] = []
    for filename, size in FAVICON_PNG_SIZES:
        out_path = static_dir / filename
        _run_sips(sips_bin, svg_favicon, out_path, resize=size)
        generated.append(out_path)

    ico_pngs: list[Path] = []
    for size in FAVICON_ICO_SIZES:
        tmp_png = tmp_dir / f"fav_{size}.png"
        _run_sips(sips_bin, svg_favicon, tmp_png, resize=size)
        ico_pngs.append(tmp_png)

    favicon_ico = static_dir / "favicon.ico"
    write_ico(ico_pngs, favicon_ico)
    generated.append(favicon_ico)
    return generated


def _generate_icns(
    sips_bin: str,
    iconutil_bin: str,
    icon_source: Path,
    static_dir: Path,
    tmp_dir: Path,
) -> Path:
    """Build a Retina macOS .icns bundle using sips and iconutil."""
    iconset = tmp_dir / "AppIcon.iconset"
    iconset.mkdir(exist_ok=True)
    for name, size in MACOS_ICONSET_SIZES:
        _run_sips(sips_bin, icon_source, iconset / name, resize=size)
    icns_dest = static_dir / "app_icon.icns"
    subprocess.run(
        [iconutil_bin, "-c", "icns", str(iconset), "-o", str(icns_dest)],
        check=True,
        capture_output=True,
    )
    return icns_dest


def _generate_app_icons(
    sips_bin: str,
    iconutil_bin: str | None,
    icon_source: Path,
    static_dir: Path,
    tmp_dir: Path,
    *,
    logo_output_name: str,
    logo_output_size: int,
    logo_crop_size: int,
) -> list[Path]:
    """Generate desktop PNG icons, app_icon.ico, optional brand logo, and app_icon.icns."""
    generated: list[Path] = []
    if logo_output_name:
        logo_dest = static_dir / logo_output_name
        _run_sips(sips_bin, icon_source, logo_dest, resize=logo_output_size)
        generated.append(logo_dest)

    effective_source = icon_source
    if logo_crop_size > 0:
        cropped_tmp = tmp_dir / "logo_cropped.png"
        _run_sips(sips_bin, icon_source, cropped_tmp, crop=logo_crop_size)
        effective_source = cropped_tmp

    for filename, size in APP_ICON_SIZES:
        out_path = static_dir / filename
        _run_sips(sips_bin, effective_source, out_path, resize=size)
        generated.append(out_path)

    ico_pngs = [static_dir / name for name in APP_ICO_FILES]
    app_ico = static_dir / "app_icon.ico"
    write_ico(ico_pngs, app_ico)
    generated.append(app_ico)

    if iconutil_bin is not None:
        generated.append(
            _generate_icns(
                sips_bin, iconutil_bin, effective_source, static_dir, tmp_dir
            )
        )
    return generated


def build_icons(
    static_dir: Path,
    *,
    svg_favicon: Path | None = None,
    logo_candidates: Sequence[Path] = (),
    logo_output_name: str = "",
    logo_output_size: int = 1024,
    logo_crop_size: int = 0,
) -> list[Path]:
    """Generate browser favicons and desktop launcher icons in static_dir."""
    static_dir.mkdir(parents=True, exist_ok=True)
    favicon_path = (
        svg_favicon if svg_favicon is not None else static_dir / "favicon.svg"
    )
    logo_source = resolve_logo_source(logo_candidates)
    sips_bin = shutil.which("sips")
    iconutil_bin = shutil.which("iconutil")

    generated: list[Path] = []
    if sips_bin is None:
        print("Skipping icon generation: 'sips' tool not found on PATH.")
        return generated

    tmp_dir = static_dir / ".icon_build_tmp"
    tmp_dir.mkdir(exist_ok=True)
    try:
        if favicon_path.is_file():
            print(f"Generating favicons from {favicon_path}...")
            generated.extend(
                _generate_favicons(sips_bin, favicon_path, static_dir, tmp_dir)
            )

        app_source = (
            logo_source
            if logo_source is not None
            else (favicon_path if favicon_path.is_file() else None)
        )
        effective_crop = logo_crop_size if logo_source is not None else 0
        if app_source is not None:
            print(f"Generating desktop launcher icons from {app_source}...")
            generated.extend(
                _generate_app_icons(
                    sips_bin,
                    iconutil_bin,
                    app_source,
                    static_dir,
                    tmp_dir,
                    logo_output_name=logo_output_name,
                    logo_output_size=logo_output_size,
                    logo_crop_size=effective_crop,
                )
            )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    print("All launcher and browser icon assets built successfully in:", static_dir)
    return generated


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for generating multi-platform icon assets."""
    parser = argparse.ArgumentParser(
        description="Generate multi-platform favicons and desktop application icons."
    )
    parser.add_argument(
        "--static-dir",
        required=True,
        type=Path,
        help="Target static assets directory (also searched for favicon.svg).",
    )
    parser.add_argument(
        "--svg-favicon",
        type=Path,
        default=None,
        help="Optional explicit path to favicon.svg (defaults to <static-dir>/favicon.svg).",
    )
    parser.add_argument(
        "--logo-source",
        action="append",
        type=Path,
        default=[],
        help="Candidate path(s) to a brand logo image (first existing file is used).",
    )
    parser.add_argument(
        "--logo-output-name",
        default="",
        help="Optional output filename for a full-resolution brand logo PNG.",
    )
    parser.add_argument(
        "--logo-output-size",
        type=int,
        default=1024,
        help="Pixel size for --logo-output-name (default: 1024).",
    )
    parser.add_argument(
        "--logo-crop-size",
        type=int,
        default=0,
        help="Optional square center-crop size in pixels when using --logo-source.",
    )
    args = parser.parse_args(argv)

    build_icons(
        args.static_dir.resolve(),
        svg_favicon=args.svg_favicon.resolve() if args.svg_favicon else None,
        logo_candidates=[p.resolve() for p in args.logo_source],
        logo_output_name=args.logo_output_name,
        logo_output_size=args.logo_output_size,
        logo_crop_size=args.logo_crop_size,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
