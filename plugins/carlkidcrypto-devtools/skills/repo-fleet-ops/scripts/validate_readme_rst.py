#!/usr/bin/env python3
"""Validate README.rst with `rst2html` and verify badge/image URLs.

Checks that:
1. `rst2html` exits 0 with no warnings or errors (strict by default, or
   configurable via `--halt-level`).
2. Every `.. image::`, `.. figure::`, and `.. |Sub| image::` HTTP(S) URL
   returns HTTP 200 and does not contain error SVG text (`not found`,
   `missing`, `invalid`, etc.), falling back to `curl` on macOS SSL errors.
"""

import argparse
import ipaddress
import json
import re
import shutil
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

IMAGE_DIRECTIVE_RE = re.compile(
    r"^\s*\.\.\s+(?:\|[^|]+\|\s+)?(?:image|figure)::\s+(https?://\S+)",
    re.MULTILINE,
)
SVG_TITLE_RE = re.compile(r"<title>([^<]+)</title>", re.IGNORECASE)
BAD_SVG_MARKERS = (
    "not found",
    "repo not found",
    "badge not found",
    "missing",
    "invalid",
    "inaccessible",
    "error 404",
)


def find_rst2html() -> Optional[str]:
    """Locate `rst2html` or `rst2html.py` in PATH."""
    for candidate in ("rst2html", "rst2html.py", "rst2html5"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def run_rst2html_strict(readme_path: Path, halt_level: int = 1) -> Dict[str, Any]:
    """Run `rst2html` on the target README.rst file."""
    rst_bin = find_rst2html()
    halt_flag = "--strict" if halt_level <= 1 else f"--halt={halt_level}"
    if rst_bin:
        cmd = [rst_bin, halt_flag, str(readme_path)]
    else:
        cmd = [
            sys.executable,
            "-c",
            (
                "import sys; from docutils.core import publish_cmdline; "
                "publish_cmdline(writer_name='html')"
            ),
            halt_flag,
            str(readme_path),
        ]
    res = subprocess.run(cmd, text=True, capture_output=True)
    return {
        "ok": res.returncode == 0,
        "returncode": res.returncode,
        "stderr": res.stderr.strip(),
    }


def extract_image_urls(readme_path: Path) -> List[str]:
    """Extract unique HTTP(S) URLs from image, figure, and substitution directives."""
    text = readme_path.read_text(encoding="utf-8")
    seen: List[str] = []
    for url in IMAGE_DIRECTIVE_RE.findall(text):
        if url not in seen:
            seen.append(url)
    return seen


def _evaluate_response(url: str, status: int, ctype: str, body: str) -> Dict[str, Any]:
    """Inspect HTTP status and SVG body for error markers and SVG title."""
    lowered = body.lower()
    title_match = SVG_TITLE_RE.search(body)
    svg_title = title_match.group(1).strip() if title_match else ""
    bad_marker = None
    if "svg" in ctype or "xml" in ctype or "text" in ctype or "<svg" in lowered:
        for marker in BAD_SVG_MARKERS:
            if marker in lowered:
                bad_marker = marker
                break
    ok = status == 200 and bad_marker is None
    return {
        "url": url,
        "status": status,
        "ok": ok,
        "title": svg_title,
        "error": f"SVG contains '{bad_marker}'" if bad_marker else "",
    }


_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")


def _validate_public_https_url(url: str) -> str:
    """Validate that *url* uses https:// and targets a non-empty public hostname."""
    if not isinstance(url, str) or not url or _CONTROL_CHARS_RE.search(url):
        raise ValueError(f"Unsafe URL: {url!r}")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.hostname:
        raise ValueError(f"URL must use https:// with a valid hostname: {url!r}")
    hostname = parsed.hostname.lower().rstrip(".")
    if (
        not hostname
        or hostname == "localhost"
        or hostname.endswith((".localhost", ".local", ".internal"))
    ):
        raise ValueError(f"Refusing non-public hostname in URL: {url!r}")
    try:
        ip_obj = ipaddress.ip_address(hostname)
    except ValueError:
        return url
    if (
        not ip_obj.is_global
        or ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
    ):
        raise ValueError(f"Refusing non-public IP address in URL: {url!r}")
    return url


def _check_url_via_curl(url: str, timeout: int) -> Dict[str, Any]:
    """Fallback HTTP probe using `curl` (avoids macOS Framework Python SSL issues)."""
    safe_url = _validate_public_https_url(url)
    if not safe_url.startswith("https://") or safe_url.startswith("-"):
        raise ValueError(f"Unsafe URL: {safe_url!r}")
    safe_timeout = int(timeout)
    if safe_timeout <= 0:
        raise ValueError(f"Timeout must be positive: {timeout!r}")
    curl_bin = shutil.which("curl")
    if not curl_bin:
        return {
            "url": url,
            "status": 0,
            "ok": False,
            "title": "",
            "error": "curl not found for SSL fallback",
        }
    sentinel = "__CURL_META__"
    escaped_url = safe_url.replace("\\", "\\\\").replace('"', '\\"')
    res = subprocess.run(
        [
            curl_bin,
            "-sSL",
            "--max-time",
            str(safe_timeout),
            "-A",
            "carlkidcrypto-repo-fleet-ops/1.0",
            "-w",
            f"\n{sentinel}%{{http_code}}|%{{content_type}}",
            "-K",
            "-",
        ],
        input=f'url = "{escaped_url}"\n',
        capture_output=True,
        text=True,
        shell=False,
    )
    if res.returncode != 0:
        return {
            "url": url,
            "status": 0,
            "ok": False,
            "title": "",
            "error": res.stderr.strip() or f"curl exited {res.returncode}",
        }
    body, _, meta = res.stdout.rpartition(f"\n{sentinel}")
    status_str, _, ctype = meta.partition("|")
    try:
        status = int(status_str.strip())
    except ValueError:
        status = 0
    return _evaluate_response(url, status, ctype.strip().lower(), body[:65536])


def check_url(url: str, timeout: int) -> Dict[str, Any]:
    """Verify a badge/image URL returns HTTP 200 without error SVG markers."""
    try:
        safe_url = _validate_public_https_url(url)
    except ValueError as exc:
        return {"url": url, "status": 0, "ok": False, "title": "", "error": str(exc)}
    req = urllib.request.Request(
        safe_url,
        headers={"User-Agent": "carlkidcrypto-repo-fleet-ops/1.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            ctype = (resp.headers.get("Content-Type") or "").lower()
            raw = resp.read(65536)
            body = raw.decode("utf-8", errors="ignore")
            return _evaluate_response(url, status, ctype, body)
    except urllib.error.HTTPError as exc:
        return {
            "url": url,
            "status": exc.code,
            "ok": False,
            "title": "",
            "error": str(exc),
        }
    except (urllib.error.URLError, ssl.SSLError) as exc:
        if "certificate_verify_failed" in str(exc).lower() or isinstance(
            getattr(exc, "reason", None), ssl.SSLError
        ):
            return _check_url_via_curl(url, timeout)
        return {"url": url, "status": 0, "ok": False, "title": "", "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        return {"url": url, "status": 0, "ok": False, "title": "", "error": str(exc)}


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Validate README.rst with rst2html and check badge/image URLs."
    )
    parser.add_argument(
        "readme",
        nargs="?",
        type=Path,
        default=Path("README.rst"),
        help="Path to README.rst (default: ./README.rst).",
    )
    parser.add_argument(
        "--probe-url",
        action="append",
        dest="probe_urls",
        default=[],
        help="Probe one or more badge/image URLs directly without requiring README.rst.",
    )
    parser.add_argument(
        "--halt-level",
        type=int,
        default=1,
        help="docutils halt level (1 = --strict, 2 = fail on warnings/errors; default: 1).",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=15,
        help="HTTP timeout in seconds per badge/image URL (default: 15).",
    )
    parser.add_argument(
        "--skip-rst",
        action="store_true",
        help="Skip rst2html check.",
    )
    parser.add_argument(
        "--skip-urls",
        action="store_true",
        help="Skip HTTP badge/image URL checks.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit machine-readable JSON.",
    )
    return parser.parse_args(argv)


def check_no_dotgithub_readme(readme_path: Path) -> Dict[str, Any]:
    """Fail if `.github/README.*` exists alongside *readme_path* (GitHub precedence shadowing).

    GitHub renders `.github/README.*` ahead of the repository root `README.rst` / `README.md`,
    hijacking the repository landing page. Documentation under `.github/` should be named
    `.github/AI_TOOLING.md` (or another non-README filename).
    """
    dotgithub_dir = readme_path.resolve().parent / ".github"
    shadowing: List[str] = []
    if dotgithub_dir.is_dir():
        for entry in sorted(dotgithub_dir.iterdir()):
            if entry.is_file() and entry.stem.lower() == "readme":
                shadowing.append(f".github/{entry.name}")
    ok = len(shadowing) == 0
    error = (
        f"GitHub renders {', '.join(shadowing)} ahead of root {readme_path.name}; "
        "rename to .github/AI_TOOLING.md so the root README displays on GitHub."
        if shadowing
        else ""
    )
    return {"ok": ok, "shadowing_files": shadowing, "error": error}


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    args = parse_args(argv)

    if args.probe_urls:
        url_results = [check_url(u, args.timeout) for u in args.probe_urls]
        all_ok = all(r["ok"] for r in url_results)
        payload = {"urls": url_results, "ok": all_ok}
        if args.json_output:
            print(json.dumps(payload, indent=2))
        else:
            for r in url_results:
                status_str = "PASS" if r["ok"] else "FAIL"
                detail = r["title"] or r["error"]
                print(f"[{status_str}] [{r['status']}] {r['url']} -> {detail}")
        return 0 if all_ok else 1

    readme_path = args.readme.expanduser().resolve()
    if not readme_path.is_file():
        print(f"Error: file not found: {readme_path}", file=sys.stderr)
        return 2

    rst_result: Dict[str, Any] = {"ok": True, "skipped": True}
    if not args.skip_rst:
        rst_result = run_rst2html_strict(readme_path, halt_level=args.halt_level)

    shadow_result = check_no_dotgithub_readme(readme_path)

    url_results = []
    if not args.skip_urls:
        for url in extract_image_urls(readme_path):
            url_results.append(check_url(url, args.timeout))

    all_ok = (
        rst_result["ok"] and shadow_result["ok"] and all(r["ok"] for r in url_results)
    )
    payload = {
        "readme": str(readme_path),
        "rst2html": rst_result,
        "dotgithub_readme_shadow": shadow_result,
        "urls": url_results,
        "ok": all_ok,
    }

    if args.json_output:
        print(json.dumps(payload, indent=2))
    else:
        rst_label = (
            "SKIP"
            if rst_result.get("skipped")
            else ("PASS" if rst_result["ok"] else "FAIL")
        )
        print(f"rst2html (halt={args.halt_level}, {readme_path.name}): {rst_label}")
        if not rst_result["ok"] and rst_result.get("stderr"):
            print(f"  {rst_result['stderr']}")
        if not shadow_result["ok"]:
            print(f"dotgithub_readme_shadow: FAIL\n  {shadow_result['error']}")
        print(f"Badge/image URLs checked: {len(url_results)}")
        for r in url_results:
            if not r["ok"]:
                print(f"  FAIL [{r['status']}] {r['url']} -> {r['error']}")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
