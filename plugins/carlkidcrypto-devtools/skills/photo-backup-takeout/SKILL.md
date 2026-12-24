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

## 2. Recommended Unified Script (`Sync-PhotosToArchive.ps1`)

Use [Sync-PhotosToArchive.ps1](scripts/Sync-PhotosToArchive.ps1) (Windows PowerShell 5.1 & PowerShell 7+ compatible) for all new backups and merges:

```powershell
# Dry-run (-WhatIf) a staged folder or raw uploads directory:
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Sync-PhotosToArchive.ps1 `
  -SourcePath "\\<nas-host>\public\photos\uploads\web" `
  -ArchiveRoot "\\<nas-host>\public\photos\photos_merged" -WhatIf

# Stream Google Takeout .zip archives directly from Google Drive into 000-FFF shards:
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Sync-PhotosToArchive.ps1 `
  -SourcePath "G:\My Drive\Takeout\takeout-2026*.zip" `
  -ArchiveRoot "\\<nas-host>\public\photos\photos_merged" `
  -ZipSubpathFilter "Takeout/Google Photos/"
```

- Non-destructive **Copy** by default (pass `-Move` only when moving regular files).
- Streams `.zip` entries in memory to compute SHA-256 and skips duplicates before writing a single byte to the NAS.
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

## 3. Known Caveats & Planned Improvements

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

## 4. Safe End-of-Year Backup Checklist

1. **Discover share & verify free space**: Run `net use` and check available space on the NAS before extracting large Takeout `.zip` archives.
2. **Check pending staging folders**: Inspect any leftover `*_HASHED_FLAT` folder and `uploads\web\` for unmerged files before starting the new Takeout batch.
3. **Dry-run first**: Count media files (excluding `*.json` and 0-byte files), compute SHA-256 hashes, and check how many are new vs. already present in `photos_merged\<HASH[0..2]>\`.
4. **Merge into `photos_merged\000..FFF`**: Copy/move only unique files using `<64-CHAR-UPPERCASE-SHA256><ext>` into the 3-char uppercase hex shard folder.
5. **Verify before cleanup**: Confirm `copied + already_present == total_media_scanned` with 0 errors before removing extracted Takeout folders or `.zip` archives.
