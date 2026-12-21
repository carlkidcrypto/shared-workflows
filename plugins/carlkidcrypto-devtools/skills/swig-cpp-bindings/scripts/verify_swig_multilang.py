#!/usr/bin/env python3
"""Verify C++17 compilation and 4-language SWIG wrapper generation cleanly.

Compiles C++17 sources (`g++ -std=c++17 -Wall -Wextra -c`) and runs SWIG
generation for Python, JavaScript (N-API), C#, and Go (CGO) into a temporary
directory so zero build artifacts pollute the working tree.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

LANG_FLAGS: dict[str, list[str]] = {
    "python": ["-python"],
    "javascript": ["-javascript", "-napi"],
    "csharp": ["-csharp"],
    "go": ["-go", "-cgo", "-intgosize", "64"],
}


def verify_cpp_sources(
    repo_dir: Path,
    sources: list[str],
    include_dirs: list[str],
    compiler: str = "g++",
    std: str = "c++17",
    extra_flags: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Syntax/compile-check C++ sources into a temporary directory."""
    if compiler not in {"g++", "clang++", "c++"}:
        raise ValueError(f"Unsupported C++ compiler: {compiler!r}")
    if std not in {"c++11", "c++14", "c++17", "c++20", "c++23"}:
        raise ValueError(f"Unsupported C++ standard: {std!r}")
    cxx = shutil.which(compiler)
    if not cxx:
        raise FileNotFoundError(f"C++ compiler not found: {compiler}")

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="verify_swig_cpp_") as tmp:
        tmp_path = Path(tmp)
        inc_args = [f"-I{repo_dir / inc}" for inc in include_dirs]
        flags = extra_flags or ["-Wall", "-Wextra"]
        for idx, rel in enumerate(sources):
            src = repo_dir / rel
            obj = tmp_path / f"obj_{idx}.o"
            cmd = [
                cxx,
                f"-std={std}",
                *flags,
                *inc_args,
                "-c",
                str(src),
                "-o",
                str(obj),
            ]
            proc = subprocess.run(cmd, text=True, capture_output=True, shell=False)
            results.append(
                {
                    "source": rel,
                    "ok": proc.returncode == 0,
                    "stderr": proc.stderr.strip(),
                }
            )
    return results


def verify_swig_languages(
    repo_dir: Path,
    base_interface: str,
    include_dirs: list[str],
    languages: list[str],
    go_interface: str = "",
) -> list[dict[str, Any]]:
    """Run SWIG wrapper generation for each requested language in a temp dir."""
    swig_bin = shutil.which("swig")
    if not swig_bin:
        raise FileNotFoundError("`swig` executable not found in PATH")

    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="verify_swig_gen_") as tmp:
        tmp_path = Path(tmp)
        inc_args = [f"-I{repo_dir / inc}" for inc in include_dirs]
        for lang in languages:
            if lang not in LANG_FLAGS:
                raise ValueError(f"Unsupported SWIG language: {lang!r}")
            iface = go_interface if (lang == "go" and go_interface) else base_interface
            outdir = tmp_path / f"out_{lang}"
            outdir.mkdir(parents=True, exist_ok=True)
            wrap_out = tmp_path / f"wrap_{lang}.cxx"
            cmd = [
                swig_bin,
                "-c++",
                *LANG_FLAGS[lang],
                *inc_args,
                "-outdir",
                str(outdir),
                "-o",
                str(wrap_out),
                str(repo_dir / iface),
            ]
            proc = subprocess.run(cmd, text=True, capture_output=True, shell=False)
            results.append(
                {
                    "language": lang,
                    "interface": iface,
                    "ok": proc.returncode == 0,
                    "stderr": proc.stderr.strip(),
                }
            )
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Verify C++17 compilation and multi-language SWIG wrapper generation."
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument(
        "--cpp-source",
        action="append",
        dest="cpp_sources",
        default=[],
        help="Relative path to C++ source to compile-check (repeatable).",
    )
    parser.add_argument(
        "--include-dir",
        action="append",
        dest="include_dirs",
        default=[],
        help="Relative include directory for g++/SWIG (repeatable).",
    )
    parser.add_argument(
        "--base-interface",
        default="swig/interface/purpleairapi_base.i",
        help="Primary SWIG .i interface file.",
    )
    parser.add_argument(
        "--go-interface",
        default="",
        help="Optional Go-specific SWIG .i interface file.",
    )
    parser.add_argument(
        "--languages",
        default="python,javascript,csharp,go",
        help="Comma-separated SWIG targets (default: python,javascript,csharp,go).",
    )
    parser.add_argument("--compiler", default="g++")
    parser.add_argument("--json", action="store_true", dest="json_output")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)
    repo_dir = args.repo.expanduser().resolve()
    include_dirs = args.include_dirs or ["swig/include", "swig/interface"]
    languages = [x.strip() for x in args.languages.split(",") if x.strip()]

    cpp_results = (
        verify_cpp_sources(
            repo_dir=repo_dir,
            sources=args.cpp_sources,
            include_dirs=include_dirs,
            compiler=args.compiler,
        )
        if args.cpp_sources
        else []
    )
    swig_results = verify_swig_languages(
        repo_dir=repo_dir,
        base_interface=args.base_interface,
        include_dirs=include_dirs,
        languages=languages,
        go_interface=args.go_interface,
    )
    all_ok = all(r["ok"] for r in cpp_results) and all(r["ok"] for r in swig_results)

    if args.json_output:
        print(
            json.dumps(
                {"ok": all_ok, "cpp": cpp_results, "swig": swig_results}, indent=2
            )
        )
    else:
        for r in cpp_results:
            status = "PASS" if r["ok"] else "FAIL"
            print(f"[C++]  {status} {r['source']}")
            if r["stderr"]:
                print(f"  {r['stderr']}")
        for r in swig_results:
            status = "PASS" if r["ok"] else "FAIL"
            print(f"[SWIG] {status} {r['language']} ({r['interface']})")
            if r["stderr"]:
                print(f"  {r['stderr']}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
