#!/usr/bin/env python3
"""ZIP64-safe single-pass Google Takeout .zip archiver for 000-FFF SHA-256 shard archives.

Avoids the Windows PowerShell 5.1 (.NET Framework 4.8) System.IO.Compression ZIP64
bug ("A local file header is corrupt." / Length=4294967295 on >4 GB Takeout zips).
"""

from __future__ import annotations

import argparse
import calendar
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import Any, BinaryIO

EXCLUDE_EXTS = frozenset({".json", ".ps1", ".txt", ".db", ".ini", ".ds_store"})
DEFAULT_MEM_LIMIT = 16 * 1024 * 1024  # 16 MB
DEFAULT_CHUNK_SIZE = 1024 * 1024  # 1 MB
DEFAULT_LIBREPHOTOS_SCAN_ENDPOINT = "/api/scanphotos/"
SAFE_SHARD_RE = re.compile(r"^[0-9A-F]{3}$")
SAFE_EXT_RE = re.compile(r"^\.[A-Za-z0-9_-]{1,16}$")


def entry_mtime(info: zipfile.ZipInfo) -> float | None:
    """Return UTC POSIX timestamp for a ZipInfo entry, or None if invalid."""
    dt = info.date_time
    if not dt or dt[0] < 1980:
        return None
    try:
        return float(
            calendar.timegm((dt[0], dt[1], dt[2], dt[3], dt[4], dt[5], 0, 0, 0))
        )
    except (ValueError, OverflowError, TypeError):
        return None


def _hash_stream_in_memory(src: BinaryIO, chunk_size: int) -> tuple[str, list[bytes]]:
    sha = hashlib.sha256()
    chunks: list[bytes] = []
    while True:
        chunk = src.read(chunk_size)
        if not chunk:
            break
        sha.update(chunk)
        chunks.append(chunk)
    return sha.hexdigest().upper(), chunks


def _hash_stream_to_temp(src: BinaryIO, chunk_size: int) -> tuple[str, str]:
    sha = hashlib.sha256()
    fd, tmp_path = tempfile.mkstemp(prefix="takeout_sync_")
    try:
        with os.fdopen(fd, "wb") as tmp_file:
            while True:
                chunk = src.read(chunk_size)
                if not chunk:
                    break
                sha.update(chunk)
                tmp_file.write(chunk)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    return sha.hexdigest().upper(), tmp_path


def _resolve_archive_paths(
    archive_root: str, shard: str, dest_name: str
) -> tuple[str, str]:
    """Validate and resolve shard directory and destination file inside archive_root."""
    if not SAFE_SHARD_RE.fullmatch(shard):
        raise ValueError(f"Invalid shard name: {shard!r}")
    if not dest_name or os.path.basename(dest_name) != dest_name:
        raise ValueError(f"Invalid archive filename: {dest_name!r}")

    base = os.path.realpath(archive_root)
    safe_shard_dir = os.path.realpath(os.path.join(base, shard))
    if not safe_shard_dir.startswith(base + os.sep):
        raise ValueError(f"Shard directory escapes archive root: {shard!r}")

    safe_dest_file = os.path.realpath(os.path.join(safe_shard_dir, dest_name))
    if not safe_dest_file.startswith(safe_shard_dir + os.sep):
        raise ValueError(f"Destination path escapes shard directory: {dest_name!r}")
    return safe_shard_dir, safe_dest_file


def _discover_zips(source_glob: str) -> list[str]:
    """Discover matching zip files using directory listing + fnmatch (no glob.glob)."""
    raw_dir = os.path.dirname(source_glob) or "."
    pattern = os.path.basename(source_glob)
    if not pattern or "/" in pattern or "\\" in pattern:
        return []
    base_dir = os.path.realpath(raw_dir)
    if not os.path.isdir(base_dir):
        return []

    matches: list[str] = []
    for entry in sorted(os.listdir(base_dir)):
        if not fnmatch.fnmatch(entry, pattern):
            continue
        candidate = os.path.realpath(os.path.join(base_dir, entry))
        if candidate.startswith(base_dir + os.sep) and os.path.isfile(candidate):
            matches.append(candidate)
    return matches


def _write_archive_entry(
    archive_root: str,
    shard: str,
    dest_name: str,
    shard_cache: set[str],
    mem_chunks: list[bytes] | None,
    tmp_path: str | None,
    mtime: float | None,
) -> bool:
    """Write a unique entry into its shard directory.

    Returns True if written as new, False if already present (duplicate race).
    """
    base = os.path.realpath(archive_root)
    shard_dir, dest_file = _resolve_archive_paths(base, shard, dest_name)
    if not shard_dir.startswith(base + os.sep) or not dest_file.startswith(
        shard_dir + os.sep
    ):
        raise ValueError(f"Archive path escapes root: {dest_name!r}")

    if shard not in shard_cache:
        os.makedirs(shard_dir, exist_ok=True)
        shard_cache.add(shard)

    if os.path.exists(dest_file):
        return False

    # Crash-safe atomic write: write to .part.<pid>, fsync, then os.replace
    # so a NAS or host power loss never leaves a half-written archive file.
    part_file = f"{dest_file}.part.{os.getpid()}"
    try:
        if mem_chunks is not None:
            with open(part_file, "wb") as out_file:
                for chunk in mem_chunks:
                    out_file.write(chunk)
                out_file.flush()
                os.fsync(out_file.fileno())
        else:
            if tmp_path is None:
                raise ValueError("tmp_path must be provided when mem_chunks is None")
            shutil.copyfile(tmp_path, part_file)
            with open(part_file, "rb") as verify_f:
                os.fsync(verify_f.fileno())

        if os.path.exists(dest_file):
            os.remove(part_file)
            return False
        os.replace(part_file, dest_file)
    except Exception:
        if os.path.exists(part_file):
            try:
                os.remove(part_file)
            except OSError:
                pass
        raise

    if mtime is not None:
        try:
            os.utime(dest_file, (mtime, mtime))
        except OSError:
            pass
    return True


def _utc_now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_state(state_path: str | None) -> dict[str, Any]:
    """Load an existing crash-recovery state JSON file, or return an empty state."""
    empty: dict[str, Any] = {"completed_zips": {}, "in_progress": None}
    if not state_path or not os.path.isfile(state_path):
        return empty
    try:
        with open(state_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("completed_zips"), dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return empty


def save_state_atomic(state_path: str | None, state: dict[str, Any]) -> None:
    """Persist *state* atomically (.tmp + fsync + os.replace) for power-loss safety."""
    if not state_path:
        return
    state["updated_at_utc"] = _utc_now_iso()
    parent = os.path.dirname(os.path.abspath(state_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = f"{state_path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, state_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def wait_for_archive_root(
    archive_root: str, retry_seconds: int, max_wait_seconds: int = 0
) -> bool:
    """Wait for *archive_root* to come back online after a NAS power loss/disconnect."""
    if os.path.isdir(archive_root):
        return True
    if retry_seconds <= 0:
        return False
    waited = 0
    while not os.path.isdir(archive_root):
        if max_wait_seconds > 0 and waited >= max_wait_seconds:
            return False
        print(
            f"[NAS OFFLINE] Waiting {retry_seconds}s for {archive_root} to return...",
            flush=True,
        )
        time.sleep(retry_seconds)
        waited += retry_seconds
    print(f"[NAS ONLINE] Reconnected to {archive_root}", flush=True)
    return True


def _find_takeout_sidecar(
    fname: str, json_index: dict[str, zipfile.ZipInfo]
) -> zipfile.ZipInfo | None:
    """Locate a Google Takeout JSON sidecar matching *fname* inside the zip."""
    candidates = (
        f"{fname}.json",
        f"{fname}.supplemental-metadata.json",
        f"{fname}.supplemental-metadat.json",
    )
    for cand in candidates:
        found = json_index.get(cand)
        if found is not None:
            return found
    return None


def trigger_librephotos_scan(
    base_url: str,
    token: str | None = None,
    endpoint: str = DEFAULT_LIBREPHOTOS_SCAN_ENDPOINT,
    timeout_seconds: int = 30,
) -> int:
    """Trigger a LibrePhotos library scan via HTTP POST.

    Returns the HTTP status code on success; raises ValueError on unsafe URLs.
    """
    parsed = urllib.parse.urlparse(base_url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid LibrePhotos URL (expected http/https): {base_url!r}")
    clean_endpoint = "/" + endpoint.lstrip("/")
    target_url = (
        f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}{clean_endpoint}"
    )
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    req = urllib.request.Request(target_url, data=b"{}", headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:  # nosec B310
        return int(resp.status)


def sync_zip(
    zip_path: str,
    archive_root: str,
    subpath_filter: str,
    dry_run: bool,
    shard_cache: set[str],
    totals: dict[str, int],
    errors: list[str],
    mem_limit: int = DEFAULT_MEM_LIMIT,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    keep_takeout_json: bool = False,
) -> int:
    """Stream one Google Takeout .zip archive into 000-FFF SHA-256 shards.

    Returns the number of errors encountered while processing this zip.
    """
    t0 = time.monotonic()
    z_scanned = 0
    z_new = 0
    z_dup = 0
    z_excl = 0
    z_empty = 0
    z_err = 0

    size_gib = os.path.getsize(zip_path) / (1024**3)
    print(
        f"\n[ZIP] Opening: {os.path.basename(zip_path)} ({size_gib:.2f} GiB)",
        flush=True,
    )
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        total_entries = len(infos)
        json_index: dict[str, zipfile.ZipInfo] = (
            {
                zi.filename: zi
                for zi in infos
                if not zi.is_dir() and zi.filename.lower().endswith(".json")
            }
            if keep_takeout_json
            else {}
        )
        print(f"  Entries in zip: {total_entries}", flush=True)

        for idx, info in enumerate(infos, 1):
            if info.is_dir():
                continue
            fname = info.filename
            if subpath_filter and subpath_filter not in fname:
                continue

            base_name = os.path.basename(fname)
            if not base_name:
                continue

            z_scanned += 1
            totals["Scanned"] += 1

            _, ext = os.path.splitext(base_name)
            if ext.lower() in EXCLUDE_EXTS or base_name.lower() in EXCLUDE_EXTS:
                z_excl += 1
                totals["SkippedExcluded"] += 1
                continue

            if info.file_size == 0:
                z_empty += 1
                totals["SkippedEmpty"] += 1
                continue

            tmp_path: str | None = None
            mem_chunks: list[bytes] | None = None
            try:
                with zf.open(info, "r") as src:
                    if info.file_size <= mem_limit:
                        digest, mem_chunks = _hash_stream_in_memory(src, chunk_size)
                    else:
                        digest, tmp_path = _hash_stream_to_temp(src, chunk_size)

                shard = digest[:3]
                safe_ext = ext if SAFE_EXT_RE.fullmatch(ext) else ""
                dest_name = f"{digest}{safe_ext}"
                _, dest_file = _resolve_archive_paths(archive_root, shard, dest_name)

                if os.path.exists(dest_file):
                    z_dup += 1
                    totals["AlreadyInArchive"] += 1
                elif dry_run or _write_archive_entry(
                    archive_root,
                    shard,
                    dest_name,
                    shard_cache,
                    mem_chunks,
                    tmp_path,
                    entry_mtime(info),
                ):
                    z_new += 1
                    totals["NewAdded"] += 1
                else:
                    z_dup += 1
                    totals["AlreadyInArchive"] += 1

                if keep_takeout_json:
                    sidecar_info = _find_takeout_sidecar(fname, json_index)
                    if sidecar_info is not None and sidecar_info.file_size > 0:
                        sidecar_name = f"{dest_name}.json"
                        _, sidecar_dest = _resolve_archive_paths(
                            archive_root, shard, sidecar_name
                        )
                        if not os.path.exists(sidecar_dest):
                            if not dry_run:
                                with zf.open(sidecar_info, "r") as s_src:
                                    s_bytes = s_src.read()
                                _write_archive_entry(
                                    archive_root,
                                    shard,
                                    sidecar_name,
                                    shard_cache,
                                    [s_bytes],
                                    None,
                                    entry_mtime(sidecar_info),
                                )
                            totals["SidecarsCopied"] = (
                                totals.get("SidecarsCopied", 0) + 1
                            )

            except Exception as exc:  # pylint: disable=broad-exception-caught
                z_err += 1
                totals["Errors"] += 1
                errors.append(f"{os.path.basename(zip_path)}::{fname}: {exc}")
            finally:
                mem_chunks = None
                if tmp_path and os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass

            if idx % 250 == 0 or idx == total_entries:
                elapsed = max(time.monotonic() - t0, 0.01)
                print(
                    f"  [{idx}/{total_entries}] New={z_new} Dup={z_dup} "
                    f"Excl={z_excl} Err={z_err} ({idx / elapsed:.1f} entries/s)",
                    flush=True,
                )

    elapsed_zip = time.monotonic() - t0
    print(
        f"[DONE ZIP] {os.path.basename(zip_path)}: Scanned={z_scanned} New={z_new} "
        f"Dup={z_dup} Excl={z_excl} Empty={z_empty} Err={z_err} ({elapsed_zip:.1f}s)",
        flush=True,
    )
    return z_err


def _safe_delete_processed_zip(zip_path: str) -> bool:
    """Delete *zip_path* only if it is a regular .zip file. Never deletes other files."""
    if not zip_path.lower().endswith(".zip") or not os.path.isfile(zip_path):
        return False
    os.remove(zip_path)
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="ZIP64-safe single-pass Google Takeout photo archiver."
    )
    parser.add_argument(
        "--source-glob", required=True, help="Glob pattern for Takeout .zip files"
    )
    parser.add_argument(
        "--archive-root", required=True, help="Target photos_merged root"
    )
    parser.add_argument(
        "--subpath-filter",
        default="Takeout/Google Photos/",
        help="Subpath filter inside zip (default: Takeout/Google Photos/)",
    )
    parser.add_argument(
        "--mem-limit-mb",
        type=int,
        default=16,
        help="Max entry size (MB) to buffer in memory before spilling to temp file (default: 16)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Do not write any files")
    parser.add_argument(
        "--delete-processed-zips",
        action="store_true",
        help=(
            "Delete each processed .zip file ONLY after it finishes with 0 errors "
            "and not in --dry-run mode. Never deletes any other files."
        ),
    )
    parser.add_argument(
        "--state-file",
        default=None,
        help=(
            "Path to crash-safe JSON state file for power-loss recovery. "
            "Completed Err=0 zips recorded in this file are skipped on resume."
        ),
    )
    parser.add_argument(
        "--nas-retry-seconds",
        type=int,
        default=0,
        help=(
            "Seconds between retries if --archive-root goes offline (e.g. NAS power loss). "
            "0 disables waiting (default: 0)."
        ),
    )
    parser.add_argument(
        "--keep-takeout-json",
        action="store_true",
        help=(
            "Preserve matching Google Takeout .json sidecars alongside archived media "
            "as <SHA256><ext>.json so LibrePhotos can read original timestamps/GPS."
        ),
    )
    parser.add_argument(
        "--librephotos-url",
        default=None,
        help="Optional LibrePhotos base URL (e.g. https://photos.local) to trigger a scan after new files are added.",
    )
    parser.add_argument(
        "--librephotos-token",
        default=None,
        help="Optional LibrePhotos Bearer token (falls back to LIBREPHOTOS_TOKEN env var).",
    )
    parser.add_argument(
        "--librephotos-scan-endpoint",
        default=DEFAULT_LIBREPHOTOS_SCAN_ENDPOINT,
        help=f"LibrePhotos scan endpoint path (default: {DEFAULT_LIBREPHOTOS_SCAN_ENDPOINT}).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if not wait_for_archive_root(args.archive_root, args.nas_retry_seconds):
        print(f"ERROR: ArchiveRoot not found: {args.archive_root}", file=sys.stderr)
        return 2

    zips = _discover_zips(args.source_glob)
    if not zips:
        print(f"ERROR: No zips matched: {args.source_glob}", file=sys.stderr)
        return 2

    mem_limit = max(1, args.mem_limit_mb) * 1024 * 1024
    state = load_state(args.state_file)
    completed_zips: dict[str, Any] = state.setdefault("completed_zips", {})

    print("=== Python ZIP64-Safe Takeout Sync ===", flush=True)
    print(f"ArchiveRoot: {args.archive_root}", flush=True)
    print(
        f"Mode:        {'DRY-RUN' if args.dry_run else 'COPY (non-destructive)'}",
        flush=True,
    )
    print(f"Zips found:  {len(zips)}", flush=True)
    if args.state_file:
        print(f"StateFile:   {args.state_file}", flush=True)

    totals = {
        "ZipsProcessed": 0,
        "ZipsSkippedResumed": 0,
        "ZipsDeleted": 0,
        "Scanned": 0,
        "NewAdded": 0,
        "SidecarsCopied": 0,
        "AlreadyInArchive": 0,
        "SkippedExcluded": 0,
        "SkippedEmpty": 0,
        "Errors": 0,
    }
    errors: list[str] = []
    shard_cache: set[str] = set()
    t_start = time.monotonic()

    for zp in zips:
        zname = os.path.basename(zp)
        zsize = os.path.getsize(zp)
        prev = completed_zips.get(zname)
        if (
            isinstance(prev, dict)
            and prev.get("errors") == 0
            and prev.get("size_bytes") == zsize
        ):
            totals["ZipsSkippedResumed"] += 1
            print(f"[RESUME SKIP] {zname} (already completed with Err=0)", flush=True)
            continue

        if not wait_for_archive_root(args.archive_root, args.nas_retry_seconds):
            totals["Errors"] += 1
            errors.append(f"NAS OFFLINE before {zname}")
            break

        if not args.dry_run:
            state["in_progress"] = {
                "zip_name": zname,
                "size_bytes": zsize,
                "started_at_utc": _utc_now_iso(),
            }
            save_state_atomic(args.state_file, state)

        try:
            z_err = sync_zip(
                zp,
                args.archive_root,
                args.subpath_filter,
                args.dry_run,
                shard_cache,
                totals,
                errors,
                mem_limit=mem_limit,
                keep_takeout_json=args.keep_takeout_json,
            )
            totals["ZipsProcessed"] += 1
            deleted = False
            if args.delete_processed_zips and not args.dry_run and z_err == 0:
                if _safe_delete_processed_zip(zp):
                    totals["ZipsDeleted"] += 1
                    deleted = True
                    print(f"[DELETED ZIP] {zname}", flush=True)
            if not args.dry_run:
                if z_err == 0:
                    completed_zips[zname] = {
                        "size_bytes": zsize,
                        "errors": 0,
                        "deleted": deleted,
                        "completed_at_utc": _utc_now_iso(),
                    }
                state["in_progress"] = None
                save_state_atomic(args.state_file, state)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            totals["Errors"] += 1
            errors.append(f"OPEN {zname}: {exc}")
            print(f"[ERROR ZIP] {zname}: {exc}", flush=True)
            if not args.dry_run:
                save_state_atomic(args.state_file, state)

    elapsed_total = time.monotonic() - t_start
    if args.librephotos_url and not args.dry_run and totals["NewAdded"] > 0:
        lp_token = args.librephotos_token or os.environ.get("LIBREPHOTOS_TOKEN")
        try:
            status_code = trigger_librephotos_scan(
                args.librephotos_url,
                token=lp_token,
                endpoint=args.librephotos_scan_endpoint,
            )
            print(f"[LIBREPHOTOS] Triggered scan -> HTTP {status_code}", flush=True)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            totals["Errors"] += 1
            errors.append(f"LIBREPHOTOS SCAN: {exc}")
            print(f"[LIBREPHOTOS ERROR] {exc}", flush=True)

    print("\n=== FINAL SUMMARY ===", flush=True)
    for k, v in totals.items():
        print(f"  {k}: {v}", flush=True)
    print(f"  ElapsedSeconds: {elapsed_total:.2f}", flush=True)
    print(f"  ElapsedMinutes: {elapsed_total / 60:.2f}", flush=True)

    if errors:
        print(
            f"\nEncountered {len(errors)} error(s) (showing first 20):", file=sys.stderr
        )
        for err in errors[:20]:
            print(f"  {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
