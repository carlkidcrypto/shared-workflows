#!/usr/bin/env python3
"""Generic CLI wrapper to install a Studio desktop launcher for a carlkidcrypto Python package."""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """Install the desktop launcher from `<package>.gui.launcher`."""
    parser = argparse.ArgumentParser(
        description="Install native desktop launcher with custom branding icon."
    )
    parser.add_argument(
        "--package",
        required=True,
        help="Python package name providing `<package>.gui.launcher:install_desktop_launcher`.",
    )
    parser.add_argument(
        "--dir",
        type=Path,
        default=None,
        help="Target directory (defaults to ~/Applications on macOS, ~/.local/share/applications on Linux).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=None,
        help="Optional package root directory to prepend to sys.path.",
    )
    args = parser.parse_args(argv)

    if args.repo_root is not None:
        root_str = str(args.repo_root.resolve())
        if root_str not in sys.path:
            sys.path.insert(0, root_str)

    launcher_mod = importlib.import_module(f"{args.package}.gui.launcher")
    installed = launcher_mod.install_desktop_launcher(target_dir=args.dir)
    print(f"Successfully installed {args.package} desktop launcher at: {installed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
