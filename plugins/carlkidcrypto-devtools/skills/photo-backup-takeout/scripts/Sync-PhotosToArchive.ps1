<#
.SYNOPSIS
    Safely hashes, deduplicates, and merges photos/videos from directories or Google Takeout .zip
    archives directly into a fixed 3-character uppercase hex SHA-256 shard archive (000-FFF).

.DESCRIPTION
    Works on both Windows PowerShell 5.1 and PowerShell 7+.
    - Supports -WhatIf dry runs and non-destructive Copy by default (pass -Move to move regular files).
    - Streams Google Takeout .zip archives directly without extracting to temp disk: hashes each entry
      in memory, skips entries already present in the archive, and writes only genuinely new files.
    - Properly excludes .json, .ps1, 0-byte files, and metadata files via explicit extension filtering
      (avoids the PowerShell 5.1 Get-ChildItem -LiteralPath -Exclude bug).
    - Fast-paths files whose basename is already a 64-char hex SHA-256 hash (pass -VerifyExistingHash
      to force re-hashing).

.EXAMPLE
    # Dry-run merge of a staged flat folder:
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Sync-PhotosToArchive.ps1 `
      -SourcePath "\\nas\public\photos\google_take_out_2025\takeout_HASHED_FLAT" `
      -ArchiveRoot "\\nas\public\photos\photos_merged" -WhatIf

.EXAMPLE
    # Stream Google Takeout zips directly from Google Drive into the archive:
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Sync-PhotosToArchive.ps1 `
      -SourcePath "G:\My Drive\Takeout\takeout-2026*.zip" `
      -ArchiveRoot "\\nas\public\photos\photos_merged" `
      -ZipSubpathFilter "Takeout/Google Photos/"
#>

[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$SourcePath,

    [Parameter(Mandatory = $true)]
    [string]$ArchiveRoot,

    [switch]$Move,

    [switch]$VerifyExistingHash,

    [string[]]$ExcludeExtensions = @('.json', '.ps1', '.txt', '.db', '.ini', '.ds_store'),

    [string]$ZipSubpathFilter = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.IO.Compression.FileSystem

if (-not (Test-Path -LiteralPath $ArchiveRoot -PathType Container)) {
    throw "ArchiveRoot does not exist or is not a directory: $ArchiveRoot"
}

$excludeSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
foreach ($ext in $ExcludeExtensions) {
    if ($ext) {
        $normalized = if ($ext.StartsWith('.')) { $ext } else { ".$ext" }
        [void]$excludeSet.Add($normalized)
    }
}

$sha256Regex = '^[0-9A-Fa-f]{64}$'
$stats = [ordered]@{
    Scanned          = 0
    NewAdded         = 0
    AlreadyInArchive = 0
    SkippedExcluded  = 0
    SkippedEmpty     = 0
    Errors           = 0
}
$errorList = New-Object 'System.Collections.Generic.List[string]'

function Get-StreamSha256Hex {
    param([System.IO.Stream]$Stream)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hashBytes = $sha.ComputeHash($Stream)
        return ([System.BitConverter]::ToString($hashBytes) -replace '-', '').ToUpperInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Ensure-ShardDir {
    param([string]$ShardDir)
    if (-not (Test-Path -LiteralPath $ShardDir -PathType Container)) {
        if ($PSCmdlet.ShouldProcess($ShardDir, "Create shard directory")) {
            New-Item -Path $ShardDir -ItemType Directory -Force | Out-Null
        }
    }
}

function Process-RegularFile {
    param([System.IO.FileInfo]$File)

    $stats.Scanned++
    $ext = $File.Extension

    if ($excludeSet.Contains($ext) -or $excludeSet.Contains($File.Name)) {
        $stats.SkippedExcluded++
        return
    }
    if ($File.Length -eq 0) {
        $stats.SkippedEmpty++
        return
    }

    try {
        $baseName = $File.BaseName
        if (-not $VerifyExistingHash -and ($baseName -match $sha256Regex)) {
            $hash = $baseName.ToUpperInvariant()
        } else {
            $hash = (Get-FileHash -LiteralPath $File.FullName -Algorithm SHA256).Hash.ToUpperInvariant()
        }

        $shard = $hash.Substring(0, 3)
        $shardDir = Join-Path -Path $ArchiveRoot -ChildPath $shard
        $destFile = Join-Path -Path $shardDir -ChildPath "$hash$ext"

        if (Test-Path -LiteralPath $destFile) {
            $stats.AlreadyInArchive++
            return
        }

        $action = if ($Move) { "Move to $shard\$hash$ext" } else { "Copy to $shard\$hash$ext" }
        if ($PSCmdlet.ShouldProcess($File.FullName, $action)) {
            Ensure-ShardDir -ShardDir $shardDir
            if ($Move) {
                Move-Item -LiteralPath $File.FullName -Destination $destFile -ErrorAction Stop
            } else {
                Copy-Item -LiteralPath $File.FullName -Destination $destFile -ErrorAction Stop
            }
        }
        $stats.NewAdded++
    } catch {
        $stats.Errors++
        $errorList.Add("FILE $($File.FullName): $($_.Exception.Message)")
    }
}

function Process-ZipArchive {
    param([string]$ZipPath)

    Write-Host "Streaming ZIP archive: $ZipPath" -ForegroundColor Cyan
    $zip = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
    try {
        $entries = $zip.Entries
        $total = $entries.Count
        $idx = 0
        foreach ($entry in $entries) {
            $idx++
            if ([string]::IsNullOrEmpty($entry.Name)) {
                continue # Directory entry
            }
            if ($ZipSubpathFilter -and ($entry.FullName -notlike "*$ZipSubpathFilter*")) {
                continue
            }

            $stats.Scanned++
            $ext = [System.IO.Path]::GetExtension($entry.Name)
            if ($excludeSet.Contains($ext) -or $excludeSet.Contains($entry.Name)) {
                $stats.SkippedExcluded++
                continue
            }
            if ($entry.Length -eq 0) {
                $stats.SkippedEmpty++
                continue
            }

            if ($idx % 250 -eq 0 -or $idx -eq $total) {
                Write-Host "  [ZIP $idx/$total] New=$($stats.NewAdded) Dup=$($stats.AlreadyInArchive) Err=$($stats.Errors)" -ForegroundColor DarkGray
            }

            try {
                $stream = $entry.Open()
                try {
                    $hash = Get-StreamSha256Hex -Stream $stream
                } finally {
                    $stream.Dispose()
                }

                $shard = $hash.Substring(0, 3)
                $shardDir = Join-Path -Path $ArchiveRoot -ChildPath $shard
                $destFile = Join-Path -Path $shardDir -ChildPath "$hash$ext"

                if (Test-Path -LiteralPath $destFile) {
                    $stats.AlreadyInArchive++
                    continue
                }

                if ($PSCmdlet.ShouldProcess("$ZipPath::$($entry.FullName)", "Extract to $shard\$hash$ext")) {
                    Ensure-ShardDir -ShardDir $shardDir
                    $inStream = $entry.Open()
                    try {
                        $outStream = [System.IO.File]::Open($destFile, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write)
                        try {
                            $inStream.CopyTo($outStream)
                        } finally {
                            $outStream.Dispose()
                        }
                    } finally {
                        $inStream.Dispose()
                    }
                    # Preserve original timestamp from zip entry when available
                    if ($entry.LastWriteTime -gt [DateTimeOffset]::MinValue) {
                        [System.IO.File]::SetLastWriteTimeUtc($destFile, $entry.LastWriteTime.UtcDateTime)
                    }
                }
                $stats.NewAdded++
            } catch {
                $stats.Errors++
                $errorList.Add("ZIP $($ZipPath)::$($entry.FullName): $($_.Exception.Message)")
            }
        }
    } finally {
        $zip.Dispose()
    }
}

# Expand any wildcard paths cleanly
$resolvedInputs = New-Object 'System.Collections.Generic.List[string]'
foreach ($rawPath in $SourcePath) {
    if ($rawPath -match '[\*\?]') {
        foreach ($match in (Get-Item -Path $rawPath -ErrorAction Stop)) {
            $resolvedInputs.Add($match.FullName)
        }
    } else {
        if (-not (Test-Path -LiteralPath $rawPath)) {
            throw "SourcePath not found: $rawPath"
        }
        $resolvedInputs.Add((Get-Item -LiteralPath $rawPath).FullName)
    }
}

Write-Host "=== Sync-PhotosToArchive ===" -ForegroundColor Cyan
Write-Host "ArchiveRoot: $ArchiveRoot"
Write-Host "Mode:        $(if ($WhatIfPreference) { 'DRY-RUN (-WhatIf)' } elseif ($Move) { 'MOVE' } else { 'COPY (non-destructive)' })"

foreach ($inputPath in $resolvedInputs) {
    $item = Get-Item -LiteralPath $inputPath
    if ($item.PSIsContainer) {
        Write-Host "Scanning directory: $inputPath" -ForegroundColor Yellow
        $files = @(Get-ChildItem -LiteralPath $inputPath -File -Recurse)
        $count = $files.Count
        $i = 0
        foreach ($f in $files) {
            $i++
            if ($f.Extension -ieq '.zip') {
                Process-ZipArchive -ZipPath $f.FullName
            } else {
                Process-RegularFile -File $f
            }
            if ($i % 250 -eq 0 -or $i -eq $count) {
                Write-Host "  [DIR $i/$count] New=$($stats.NewAdded) Dup=$($stats.AlreadyInArchive) Err=$($stats.Errors)" -ForegroundColor DarkGray
            }
        }
    } elseif ($item.Extension -ieq '.zip') {
        Process-ZipArchive -ZipPath $item.FullName
    } else {
        Process-RegularFile -File $item
    }
}

Write-Host "`n=== Summary ===" -ForegroundColor Green
[PSCustomObject]$stats | Format-Table -AutoSize

if ($errorList.Count -gt 0) {
    Write-Warning "Encountered $($errorList.Count) error(s):"
    foreach ($err in $errorList) {
        Write-Warning "  $err"
    }
    exit 1
}
