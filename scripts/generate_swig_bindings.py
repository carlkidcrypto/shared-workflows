#!/usr/bin/env python3
"""Generate SWIG 4.x C++ bindings across supported target languages.

Supports python, javascript (Node.js N-API), csharp (.NET P/Invoke), and go (cgo).
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

SUPPORTED_LANGUAGES: tuple[str, ...] = ("python", "javascript", "csharp", "go")
_SWIG_BIN_NAME_RE = re.compile(r"^swig(?:\d+(?:\.\d+)*)?(?:\.exe)?$", re.IGNORECASE)


@dataclass(frozen=True)
class SwigGenerationConfig:
    """Configuration for generating SWIG bindings for a project."""

    interface_file: Path
    include_dirs: tuple[Path, ...] = ()
    cpp_std: str = ""
    python_threads: bool = False
    csharp_namespace: str = ""
    csharp_dllimport: str = ""
    wrapper_pattern: str = "{stem}_wrap.cxx"
    extra_flags: tuple[str, ...] = field(default_factory=tuple)


def validate_swig_executable(swig_bin: str) -> str:
    """Validate that swig_bin resolves to an actual SWIG executable file."""
    resolved = shutil.which(swig_bin)
    candidate = Path(resolved).resolve() if resolved else Path(swig_bin).resolve()
    if not _SWIG_BIN_NAME_RE.fullmatch(candidate.name):
        raise ValueError(f"Unsupported SWIG executable name: {candidate.name!r}")
    if not candidate.is_file():
        raise FileNotFoundError(f"SWIG executable not found: {candidate}")
    return str(candidate)


def build_language_flags(lang: str, config: SwigGenerationConfig) -> list[str]:
    """Return the SWIG CLI flags for a single target language."""
    if lang not in SUPPORTED_LANGUAGES:
        raise ValueError(
            f"Unsupported SWIG target language: {lang}. "
            f"Supported targets: {', '.join(SUPPORTED_LANGUAGES)}"
        )

    flags: list[str] = ["-c++"]
    if config.cpp_std:
        flags.append(f"-std={config.cpp_std}")

    if lang == "python":
        flags.append("-python")
        if config.python_threads:
            flags.append("-threads")
    elif lang == "javascript":
        flags.extend(["-javascript", "-napi"])
    elif lang == "csharp":
        flags.append("-csharp")
        if config.csharp_namespace:
            flags.extend(["-namespace", config.csharp_namespace])
        if config.csharp_dllimport:
            flags.extend(["-dllimport", config.csharp_dllimport])
    elif lang == "go":
        flags.extend(["-go", "-cgo", "-intgosize", "64"])

    flags.extend(config.extra_flags)
    return flags


def _resolve_include_dirs(config: SwigGenerationConfig) -> list[Path]:
    """Return deduplicated include directories, always including the interface parent."""
    seen: set[Path] = set()
    ordered: list[Path] = []
    for inc in (*config.include_dirs, config.interface_file.parent):
        resolved = inc.resolve()
        if resolved not in seen:
            seen.add(resolved)
            ordered.append(resolved)
    return ordered


def generate_for_language(
    swig_bin: str,
    lang: str,
    out_root: Path,
    config: SwigGenerationConfig,
) -> dict[str, object]:
    """Invoke SWIG for a single target language and return structured metadata."""
    language_flags = build_language_flags(lang, config)
    validated_swig = validate_swig_executable(swig_bin)

    lang_dir = (out_root / lang).resolve()
    if lang_dir.exists():
        shutil.rmtree(lang_dir)
    lang_dir.mkdir(parents=True, exist_ok=True)

    wrapper_name = config.wrapper_pattern.format(
        stem=config.interface_file.stem, lang=lang
    )
    wrap_file = lang_dir / wrapper_name
    include_flags = [f"-I{inc}" for inc in _resolve_include_dirs(config)]

    cmd = [
        validated_swig,
        *language_flags,
        *include_flags,
        "-outdir",
        str(lang_dir),
        "-o",
        str(wrap_file),
        str(config.interface_file.resolve()),
    ]

    proc = subprocess.run(
        cmd, cwd=lang_dir, capture_output=True, text=True, check=False
    )
    generated_files = sorted(
        str(p.relative_to(lang_dir)) for p in lang_dir.rglob("*") if p.is_file()
    )
    return {
        "language": lang,
        "ok": proc.returncode == 0 and wrap_file.exists(),
        "returncode": proc.returncode,
        "command": cmd,
        "output_dir": str(lang_dir),
        "wrapper": str(wrap_file),
        "generated_files": generated_files,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def _select_languages(raw_languages: Sequence[str]) -> list[str]:
    """Resolve CLI language list, expanding 'all' to all supported languages."""
    if "all" in raw_languages:
        return list(SUPPORTED_LANGUAGES)
    return [lang.strip() for lang in raw_languages if lang.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point for multi-language SWIG binding generation."""
    parser = argparse.ArgumentParser(
        description=(
            "Generate C++ SWIG bindings across supported languages "
            "(python, javascript, csharp, go)."
        )
    )
    parser.add_argument(
        "--interface",
        required=True,
        type=Path,
        help="Path to the SWIG .i interface file.",
    )
    parser.add_argument(
        "--include-dir",
        action="append",
        type=Path,
        default=[],
        help="Additional include directory (-I). May be repeated.",
    )
    parser.add_argument(
        "--languages",
        nargs="+",
        default=["all"],
        help="Target languages (python, javascript, csharp, go), or 'all'.",
    )
    parser.add_argument(
        "--output-dir",
        "--out-dir",
        dest="output_dir",
        required=True,
        type=Path,
        help="Directory where per-language SWIG outputs are written.",
    )
    parser.add_argument(
        "--cpp-std",
        default="",
        help="Optional C++ standard passed as -std=<value> (e.g. c++17).",
    )
    parser.add_argument(
        "--python-threads",
        action="store_true",
        help="Pass -threads when generating Python SWIG bindings.",
    )
    parser.add_argument(
        "--csharp-namespace",
        default="",
        help="Optional C# namespace passed via -namespace.",
    )
    parser.add_argument(
        "--csharp-dllimport",
        default="",
        help="Optional C# P/Invoke library name passed via -dllimport.",
    )
    parser.add_argument(
        "--wrapper-pattern",
        default="{stem}_wrap.cxx",
        help="Wrapper filename pattern supporting {stem} and {lang}.",
    )
    parser.add_argument(
        "--swig",
        default=shutil.which("swig") or "swig",
        help="Path to swig executable.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit structured JSON summary.",
    )
    args = parser.parse_args(argv)

    config = SwigGenerationConfig(
        interface_file=args.interface.resolve(),
        include_dirs=tuple(p.resolve() for p in args.include_dir),
        cpp_std=args.cpp_std,
        python_threads=args.python_threads,
        csharp_namespace=args.csharp_namespace,
        csharp_dllimport=args.csharp_dllimport,
        wrapper_pattern=args.wrapper_pattern,
    )

    selected = _select_languages(args.languages)
    out_root = args.output_dir.resolve()
    results: list[dict[str, object]] = []
    failures = 0

    for lang in selected:
        res = generate_for_language(args.swig, lang, out_root, config)
        results.append(res)
        if not res["ok"]:
            failures += 1

    if args.json:
        print(
            json.dumps(
                {
                    "ok": failures == 0,
                    "total": len(results),
                    "succeeded": len(results) - failures,
                    "failed": failures,
                    "results": results,
                },
                indent=2,
            )
        )
    else:
        for res in results:
            status = "OK" if res["ok"] else "FAIL"
            files = res["generated_files"]
            file_count = len(files) if isinstance(files, list) else 0
            print(
                f"[{status}] {res['language']:12s} -> {file_count} file(s) in {res['output_dir']}"
            )
            stderr = str(res.get("stderr") or "").strip()
            if not res["ok"] and stderr:
                print(f"  stderr: {stderr}", file=sys.stderr)

    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
