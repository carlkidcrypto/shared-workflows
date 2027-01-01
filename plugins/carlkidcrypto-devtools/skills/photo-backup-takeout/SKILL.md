---
name: photo-backup-takeout
description: >-
  Organize, deduplicate, and archive Google Takeout photo exports and raw phone
  uploads into a SHA-256 content-addressed 3-character hex shard archive
  (000-FFF) on a network backup share. Documents the archive layout, backed-up
  PowerShell scripts, known caveats, and safe end-of-year backup workflow.
---

# Photo Backup & Google Takeout Deduplication

Use this skill when running periodic / end-of-year Google Takeout photo backups, merging staged flat dumps or raw web/phone uploads into the canonical sharded photo archive, or evolving the PowerShell backup tooling.

---

## 1. Archive Directory Layout

On the backup network share (`\\<nas-host>\public\photos\`, discoverable via `net use` on Windows):

| Folder | Purpose | Naming / Structure |
| :--- | :--- | :--- |
| `photos_merged\` | Canonical deduplicated archive | **4,096 fixed 3-char uppercase hex shards (`000`–`FFF`)**. Files named `<64-CHAR-UPPERCASE-SHA256><ext>` (e.g., `0001037C...57C8.HEIC`, `.jpg`, `.JPG`, `.MP4`, `.3gp`, `.MP.jpg`). |
| `google_take_out_<month>_<year>\` | Per-export staging area | Contains extracted `takeout-*-*` folders and/or a flat deduplicated staging folder (`takeout-*_HASHED_FLAT\`) holding already-hashed files awaiting merge into `photos_merged\`. |
| `uploads\web\` | Raw web / mobile uploads | Original filenames (e.g., `PXL_YYYYMMDD_*.jpg`, `*.MP.jpg`), unhashed until merged into `photos_merged\`. |

> [!IMPORTANT]
> **Performance over SMB**: Never run blind recursive `Get-ChildItem -Recurse` across `photos_merged\` from Windows SMB — walking 4,096 shard directories over the network is slow. Always target specific shards or run bulk scans directly on the Linux NAS host when possible.

---

## 2. Recommended Unified Scripts

### A. Large (>4 GB) Google Takeout `.zip` Archives (`sync_takeout_zips.py` — ZIP64-Safe)

> [!WARNING]
> **Windows PowerShell 5.1 (`.NET Framework 4.8`) ZIP64 >4 GB Bug**:
> `System.IO.Compression.ZipFile` in Windows PowerShell 5.1 fails on >4 GB Google Takeout `.zip` archives with `Length=4294967295` / `"A local file header is corrupt."`. Always use [sync_takeout_zips.py](scripts/sync_takeout_zips.py) (Python 3.11+) for Google Takeout `.zip` archives (or PowerShell 7+ / `.NET 8+`).

```powershell
# Dry-run first against Google Drive Takeout zips:
py -3 .\sync_takeout_zips.py `
  --source-glob "G:\My Drive\Takeout (1)\takeout-2026*.zip" `
  --archive-root "\\<nas-host>\public\photos\photos_merged" `
  --subpath-filter "Takeout/Google Photos/" --dry-run

# Non-destructive single-pass streaming COPY into 000-FFF shards:
py -3 .\sync_takeout_zips.py `
  --source-glob "G:\My Drive\Takeout (1)\takeout-2026*.zip" `
  --archive-root "\\<nas-host>\public\photos\photos_merged" `
  --subpath-filter "Takeout/Google Photos/"
```

- Single-pass SHA-256 streaming: buffers entries `<= 16 MB` in memory and spills larger videos to a cleaned-up temp file, skipping duplicates before writing to the NAS.
- Excludes `.json`, `.ps1`, `.txt`, `.db`, `.ini`, `.ds_store`, and 0-byte entries, and preserves entry timestamps (`os.utime`).
- **Safe Space-Reclaim Rule (`--delete-processed-zips`)**: When local `C:\` / DriveFS cache space is tight, pass `--delete-processed-zips` to delete each `.zip` **only after** it finishes with `0` errors and all new entries have been written into `photos_merged\000..FFF`. **Never** delete any file other than a fully processed `.zip`.
- **Power-Loss Recovery Rule (`--state-file` & `--nas-retry-seconds`)**: Always persist an atomic JSON state file (`--state-file`, written via `.tmp` + `fsync` + `os.replace`) and use crash-safe `.part` + `fsync` + `os.replace` archive writes so a power outage on either the NAS or the local PC never leaves half-written files or corrupts progress. On restart, already-completed `Err=0` zips are automatically skipped and remaining zips resume cleanly; pass `--nas-retry-seconds 30` to wait for the NAS share to come back online automatically.
- **LibrePhotos Integration (`--keep-takeout-json` & `--librephotos-url`)**: Pass `--keep-takeout-json` to also archive matching Google Takeout `.json` / `.supplemental-metadata.json` sidecars as `<SHA256><ext>.json` so LibrePhotos (`apps/backend/api/metadata/takeout.py`) can read original Google Photos timestamps/GPS/captions. Pass `--librephotos-url https://<host>` (with `LIBREPHOTOS_TOKEN` env var or `--librephotos-token`) to automatically trigger `POST /api/scanphotos/` after new files are added.

### B. Regular Folders & Raw Uploads (`Sync-PhotosToArchive.ps1`)

Use [Sync-PhotosToArchive.ps1](scripts/Sync-PhotosToArchive.ps1) (Windows PowerShell 5.1 & PowerShell 7+ compatible) for regular directories (`uploads\web`, `*_HASHED_FLAT`) or <4 GB zips:

```powershell
# Dry-run (-WhatIf) a staged folder or raw uploads directory:
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Sync-PhotosToArchive.ps1 `
  -SourcePath "\\<nas-host>\public\photos\uploads\web" `
  -ArchiveRoot "\\<nas-host>\public\photos\photos_merged" -WhatIf
```

- Non-destructive **Copy** by default (pass `-Move` only when moving regular files).
- Excludes `.json`, `.ps1`, `.txt`, `.db`, `.ini`, `.ds_store`, and 0-byte files via explicit `HashSet` filtering (avoids the PowerShell 5.1 `Get-ChildItem -LiteralPath -Exclude` bug).

---

## 3. Backed-Up Legacy PowerShell Scripts

Verbatim backups of the original PowerShell scripts live under `scripts/legacy/`:

1. **[Flatten-Takeout-Photos.ps1](scripts/legacy/Flatten-Takeout-Photos.ps1)** (Takeout extraction → flat staging):
   - Runs from the directory containing extracted `takeout-*-*` folders.
   - Walks each `Takeout\Google Photos` subtree, skipping `*.json` sidecars and 0-byte files.
   - Hashes each file with SHA-256, copies unique files to `$DestinationDirName` as `<SHA256><ext>`, skips duplicates, writes `PROCESSING_COMPLETE.txt`, and **permanently deletes** each source `takeout-*-*` folder on success.
2. **[A-Rename-To-Hash.ps1](scripts/legacy/A-Rename-To-Hash.ps1)** (PowerShell 7+ parallel batch hash/rename + dynamic sharding):
   - Phase 0: recursively deletes all `*.json` files.
   - Phase 1: hashes/renames root-level files in parallel batches of 100 (`-ThrottleLimit 10`), skipping files already matching `^[0-9A-Fa-f]{64}$` and overwriting content duplicates.
   - Phase 2: computes a dynamic hex prefix length `N` targeting ~100 files/folder (`16^N >= ceil(TotalFiles / 100)`) and moves files into `N`-char subfolders.
3. **[HashMover.ps1](scripts/legacy/HashMover.ps1)** (Windows PowerShell 5.1 / Core single-threaded KISS mover):
   - Hashes/renames root files whose basename length != 64, then moves each file into the fixed **3-char uppercase hex shard (`000`–`FFF`)** with `Move-Item -Force`.

---

## 4. Known Caveats & Planned Improvements

Before running an end-of-year backup, account for these caveats in the legacy scripts:

- **Fixed 3-char shard invariant (`000`–`FFF`)**: `photos_merged\` is already sharded at depth `N = 3` (uppercase hex). Do **not** run `A-Rename-To-Hash.ps1` directly inside `photos_merged\` on a small incremental batch — its dynamic `N` calculation will pick `N = 1` or `N = 2` (`00`–`FF`), creating mismatched shard folders.
- **Hardcoded destination & auto-delete in `Flatten-Takeout-Photos.ps1`**: `$DestinationDirName` is hardcoded to a 2025 folder name, and source folders are deleted automatically (`Remove-Item -Recurse -Force`). Prefer non-destructive `-WhatIf` / dry-run first and delete archives only after verifying counts.
- **`HashMover.ps1` edge cases**:
  - **Self-moving `.ps1` bug**: `Get-ChildItem -LiteralPath $SourceRoot -File -Exclude "*.ps1"` silently ignores `-Exclude` in Windows PowerShell 5.1 when `-LiteralPath` is used without `-Recurse`, causing `HashMover.ps1` to hash, rename, and move `.ps1` scripts (including itself) into shard folders.
  - Checks `$FileNameNoExt.Length -ne 64` instead of `^[0-9A-Fa-f]{64}$`.
  - Does not check whether `$NewFilePath` already exists in the root before `Rename-Item` (two identical unhashed files in the same root trigger `HASH_ERROR`).
  - Does not exclude `*.json` sidecars or 0-byte files on its own.
- **Extension case on Linux/Samba**: Original extensions preserve mixed case (`.jpg` vs `.JPG`, `.HEIC` vs `.heic`). On case-sensitive Linux filesystems behind Samba, normalizing extension case (or checking case-insensitive collisions inside the target shard) prevents near-duplicate files with identical hashes and different extension casing.
- **Incremental merge directly to `photos_merged\000..FFF`**: Future unified tooling should stream/extract Takeout `.zip`s (or scan staged folders like `*_HASHED_FLAT` and `uploads\web`), skip `*.json` and 0-byte files, skip files that already exist in `photos_merged\<HASH[0..2]>\<HASH>.*`, copy/move only genuinely new files, support `-WhatIf` dry-run, and emit a JSON/table summary report.

---

## 5. Safe End-of-Year Backup Checklist

1. **Discover share & verify free space**: Run `net use` and check available space on the NAS before extracting large Takeout `.zip` archives.
2. **Check pending staging folders**: Inspect any leftover `*_HASHED_FLAT` folder and `uploads\web\` for unmerged files before starting the new Takeout batch.
3. **Dry-run first**: Count media files (excluding `*.json` and 0-byte files), compute SHA-256 hashes, and check how many are new vs. already present in `photos_merged\<HASH[0..2]>\`.
4. **Merge into `photos_merged\000..FFF`**: Copy/move only unique files using `<64-CHAR-UPPERCASE-SHA256><ext>` into the 3-char uppercase hex shard folder.
5. **Verify before cleanup**: Confirm `copied + already_present == total_media_scanned` with 0 errors before removing extracted Takeout folders or `.zip` archives.

---

## 6. Server-Side Streaming, Performance & Security Standards

When embedding or evolving ZIP64 Google Takeout streaming importers (e.g. LibrePhotos POC `feat/takeout-zip-importer`):

- **Separate Content Index from Logical Path Index**: Multi-part Takeout exports can place media in `-001.zip` and its `.json` sidecar in `-002.zip`, duplicate identical bytes across year + album folders, and reuse basenames (`IMG_001.png`) across different folders. Key stored payloads by **SHA-256** (`payloads`) and track `(export_series, normalized_logical_path)` separately (`source_paths`, `sidecars`, `pending_sidecars`) so cross-archive restarts and replays stay idempotent with zero basename collisions.
- **High-Throughput Checkpointing**: Use `tempfile.mkstemp(dir=dest.parent, ...)` + `os.replace()` per file without per-file `os.fsync()` (reserve `os.fsync()` for the compact `json.dumps(..., separators=(",", ":"))` checkpoint file per `.zip`), and cache created shard directories (**~11× faster** initial ingest, **< 10 MiB** peak heap even on 64 MiB spilled videos).
- **Adversarial ZIP Hardening**:
  - Never trust `info.file_size` as an upper bound: read in fixed `1 MiB` chunks, spill immediately when `info.file_size > 16 MiB` or dynamically if actual bytes exceed `16 MiB`, and enforce `max_entry_bytes`, `max_total_bytes`, `max_compression_ratio`, and `stream.read(512 KiB + 1)` on sidecars.
  - Reject Unix symlink ZIP entries (`stat.S_ISLNK(info.external_attr >> 16)`), `..`, leading `/`, `\x00`, drive prefixes (`C:`), and overlong paths; verify `parent.resolve().is_relative_to(dest_root.resolve())` and `not is_symlink()` before writes; require `not zip_path.is_symlink()` before `--delete-processed-zips`.
  - Cap `max_entries_per_zip`, `max_pending_sidecars`, and `max_pending_sidecar_bytes`, and catch `RecursionError` in JSON parsing.
- **Live LibrePhotos E2E Verification**:
  - Build and launch `deploy/compose/docker-compose.e2e.yml` (`up -d --build --wait`), create a disposable test user, and run a 3-phase multi-part ZIP64 test: (1) Part 1 checkpoint (`import_takeout --scan`), (2) Resume across all parts (verify Part 1 skipped, delayed sidecars + album duplicates + basename collisions resolved with `pending=0, errors=0`), and (3) `--force-replay` idempotency (`added=0`).
  - Assert in PostgreSQL (`Photo.objects.filter(owner=...).select_related('main_file', 'caption_instance', 'thumbnail', 'metadata')`) that 100% of photos have `exif_timestamp`, `exif_gps_lat`/`exif_gps_lon`, `thumbnail.thumbnail_big`, `thumbnail.aspect_ratio`, and `caption_instance.captions_json`, plus `POST /api/auth/token/obtain/` and `GET /api/albums/date/list/` returning HTTP 200 on `http://localhost:8080`.
  - Persist synthetic multi-part ZIP64 fixtures, extracted images, generator scripts, and Brave UI screenshots under `test_data/` for reuse.
- **Differing Sidecars on Shared Payloads**: Keep the first adjacent `<payload_dest>.json` for LibrePhotos's scanner (`api/metadata/takeout.py`), reuse it with zero conflicts when a second source path carries identical JSON bytes, and preserve differing originals atomically under `<dest_root>/.takeout_sidecars/<sha256(scoped_sidecar)[:16]>.json` with `SidecarRecord.dest_path` pointing to each path's own JSON and `sidecar_conflicts` surfaced before cleanup.
- **Native Windows NTFS Verification**: Run direct `import_takeout_zips` forward + reverse (`001→002` and `002→001`) and `--force-replay` byte-identity checks natively on Windows via `py -3.14` (LibrePhotos targets Python 3.14 PEP 758 `except A, B:` syntax) across both `shard` and `relative` layouts.
- **Web UI & Chunked Upload Security Checklist**:
  - **Symlink & Prefix Confinement**: Always check `path.is_symlink()` **before** calling `.resolve()` (`.resolve()` dereferences symlinks and makes `is_symlink()` always `False`), and walk every path prefix component before `mkdir(parents=True)` so intermediate symlinks cannot create directories outside the user's `scan_directory`. Re-validate confinement inside background workers at execution time.
  - **Chunked `.zip` Upload Hardening**: Validate ZIP magic bytes (`PK\x03\x04` / `PK\x05\x06` / `PK\x07\x08`) on chunk 0 (client + server), enforce sequential chunk indices via a `.meta` file (blocking infinite `"ab"` append replays), cap `total_chunks`, archive size, staged file counts, and streamed chunk bytes, reject hidden dot-folder destinations and `source == dest`, cap `.takeout_import_state.json` size (`64 MiB`) + reject symlink state files, and lock against concurrent scans/moves/renames (`PATH_CHANGE_JOB_TYPES`).

### Crash-Safe Checkpointing & Sidecar Accounting Invariants
- **Persist Checkpoint Before Deleting Source ZIP**: Always atomically `save_state()` with the completed ZIP checkpoint *before* calling `unlink()` on a processed `.zip`, then update `deleted=True` and save again so a crash/disk-full error never deletes an unrecorded archive.
- **Key Completed ZIPs by Resolved Path**: Key `completed_zips` by `str(zip_path.resolve())` (never basename alone) so distinct archives sharing a filename across directories never collide.
- **Update `SourcePathRecord` & Invalidate Stale Sidecars on Reprocess**: When a changed archive reuses `(series_id, logical_path)` with a new `sha256` or `dest_path`, update `SourcePathRecord` and delete stale sidecar records for that scoped path.
- **Decrement `pending_sidecar_bytes` on Reconciliation**: Subtract the popped sidecar's encoded byte length from `pending_sidecar_bytes` inside `reconcile_pending_sidecar()` so resolved entries do not exhaust the byte budget for subsequent orphan sidecars.
