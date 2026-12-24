<#
.SYNOPSIS
    High-speed, safe SHA-256 photo/video deduplicator and archiver for 3-char hex shard archives (000-FFF).

.DESCRIPTION
    Optimized for Windows PowerShell 5.1 and PowerShell 7+ over SMB network shares:
    - Parallel execution on PowerShell 5.1 & 7+ via native .NET RunspacePool (-ThrottleLimit, default 8).
    - 1 MB buffered FileStream SHA-256 hashing (replaces 4 KB Get-FileHash over SMB).
    - Direct .NET [System.IO.File]::Exists / Copy / Move (avoids PowerShell provider overhead).
    - Thread-safe shard directory cache (ConcurrentDictionary) so each 000-FFF folder is checked once.
    - Single-pass .zip streaming: decompresses each entry ONCE while hashing (in-memory for <=16 MB,
      local %TEMP% staging for large videos), skipping NAS writes completely for duplicates.
    - Supports -WhatIf dry runs and non-destructive Copy by default (pass -Move for regular files).

.EXAMPLE
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Sync-PhotosToArchive.ps1 `
      -SourcePath "G:\My Drive\Takeout\takeout-2026*.zip" `
      -ArchiveRoot "\\nas\public\photos\photos_merged" `
      -ZipSubpathFilter "Takeout/Google Photos/" -ThrottleLimit 8
#>

[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$SourcePath,

    [Parameter(Mandatory = $true)]
    [string]$ArchiveRoot,

    [switch]$Move,

    [switch]$VerifyExistingHash,

    [ValidateRange(1, 32)]
    [int]$ThrottleLimit = 8,

    [string[]]$ExcludeExtensions = @('.json', '.ps1', '.txt', '.db', '.ini', '.ds_store'),

    [string]$ZipSubpathFilter = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.IO.Compression.FileSystem

if (-not [System.IO.Directory]::Exists($ArchiveRoot)) {
    throw "ArchiveRoot does not exist or is not a directory: $ArchiveRoot"
}

$stopwatch = [System.Diagnostics.Stopwatch]::StartNew()
$dryRun = [bool]$WhatIfPreference
$moveMode = [bool]$Move
$verifyHash = [bool]$VerifyExistingHash

$excludeSet = New-Object 'System.Collections.Generic.HashSet[string]' ([System.StringComparer]::OrdinalIgnoreCase)
foreach ($ext in $ExcludeExtensions) {
    if ($ext) {
        $normalized = if ($ext.StartsWith('.')) { $ext } else { ".$ext" }
        [void]$excludeSet.Add($normalized)
    }
}

# Thread-safe shard directory existence cache
$shardCache = New-Object 'System.Collections.Concurrent.ConcurrentDictionary[string, bool]' ([System.StringComparer]::OrdinalIgnoreCase)
$errorBag = New-Object 'System.Collections.Concurrent.ConcurrentBag[string]'

$stats = [ordered]@{
    Scanned          = 0
    NewAdded         = 0
    AlreadyInArchive = 0
    SkippedExcluded  = 0
    SkippedEmpty     = 0
    Errors           = 0
}

# Worker scriptblock executed inside RunspacePool for regular files
$fileWorkerScript = {
    param(
        [string]$FilePath,
        [string]$FileName,
        [string]$BaseName,
        [string]$Extension,
        [long]$Length,
        [string]$ArchiveRoot,
        [bool]$MoveMode,
        [bool]$VerifyHash,
        [bool]$DryRun,
        [System.Collections.Generic.HashSet[string]]$ExcludeSet,
        [System.Collections.Concurrent.ConcurrentDictionary[string, bool]]$ShardCache
    )

    if ($ExcludeSet.Contains($Extension) -or $ExcludeSet.Contains($FileName)) {
        return 'Excluded'
    }
    if ($Length -eq 0) {
        return 'Empty'
    }

    try {
        if (-not $VerifyHash -and ($BaseName.Length -eq 64) -and ($BaseName -match '^[0-9A-Fa-f]{64}$')) {
            $hash = $BaseName.ToUpperInvariant()
        } else {
            $sha = [System.Security.Cryptography.SHA256]::Create()
            $fs = New-Object System.IO.FileStream(
                $FilePath,
                [System.IO.FileMode]::Open,
                [System.IO.FileAccess]::Read,
                [System.IO.FileShare]::Read,
                1048576
            )
            try {
                $hashBytes = $sha.ComputeHash($fs)
                $hash = ([System.BitConverter]::ToString($hashBytes) -replace '-', '').ToUpperInvariant()
            } finally {
                $fs.Dispose()
                $sha.Dispose()
            }
        }

        $shard = $hash.Substring(0, 3)
        $shardDir = [System.IO.Path]::Combine($ArchiveRoot, $shard)
        $destFile = [System.IO.Path]::Combine($shardDir, "$hash$Extension")

        if ([System.IO.File]::Exists($destFile)) {
            return 'Duplicate'
        }

        if (-not $DryRun) {
            if (-not $ShardCache.ContainsKey($shard)) {
                if (-not [System.IO.Directory]::Exists($shardDir)) {
                    [void][System.IO.Directory]::CreateDirectory($shardDir)
                }
                [void]$ShardCache.TryAdd($shard, $true)
            }
            if ($MoveMode) {
                [System.IO.File]::Move($FilePath, $destFile)
            } else {
                [System.IO.File]::Copy($FilePath, $destFile, $false)
            }
        }
        return 'New'
    } catch [System.IO.IOException] {
        # Handle race where another worker copied an identical-content file simultaneously
        if ($destFile -and [System.IO.File]::Exists($destFile)) {
            return 'Duplicate'
        }
        return "ERROR|FILE $($FilePath): $($_.Exception.Message)"
    } catch {
        return "ERROR|FILE $($FilePath): $($_.Exception.Message)"
    }
}

function Ensure-ShardDirFast {
    param([string]$Shard, [string]$ShardDir)
    if (-not $shardCache.ContainsKey($Shard)) {
        if (-not [System.IO.Directory]::Exists($ShardDir)) {
            [void][System.IO.Directory]::CreateDirectory($ShardDir)
        }
        [void]$shardCache.TryAdd($Shard, $true)
    }
}

function Process-RegularFileBatch {
    param([System.IO.FileInfo[]]$Files)

    $total = $Files.Count
    if ($total -eq 0) { return }

    $pool = [RunspaceFactory]::CreateRunspacePool(1, $ThrottleLimit)
    $pool.Open()
    $jobs = New-Object 'System.Collections.Generic.List[object]'
    $completed = 0

    try {
        foreach ($f in $Files) {
            $ps = [PowerShell]::Create()
            $ps.RunspacePool = $pool
            [void]$ps.AddScript($fileWorkerScript).AddParameters(@{
                FilePath    = $f.FullName
                FileName    = $f.Name
                BaseName    = $f.BaseName
                Extension   = $f.Extension
                Length      = $f.Length
                ArchiveRoot = $ArchiveRoot
                MoveMode    = $moveMode
                VerifyHash  = $verifyHash
                DryRun      = $dryRun
                ExcludeSet  = $excludeSet
                ShardCache  = $shardCache
            })
            $handle = $ps.BeginInvoke()
            $jobs.Add([PSCustomObject]@{ PS = $ps; Handle = $handle })

            # Drain completed jobs periodically to keep memory bounded
            if ($jobs.Count -ge ($ThrottleLimit * 8)) {
                $first = $jobs[0]
                $jobs.RemoveAt(0)
                $res = $first.PS.EndInvoke($first.Handle)
                $first.PS.Dispose()
                $completed++
                $stats.Scanned++
                switch -Wildcard ($res[0]) {
                    'New'       { $stats.NewAdded++ }
                    'Duplicate' { $stats.AlreadyInArchive++ }
                    'Excluded'  { $stats.SkippedExcluded++ }
                    'Empty'     { $stats.SkippedEmpty++ }
                    'ERROR|*'   { $stats.Errors++; $errorBag.Add($res[0].Substring(6)) }
                }
                if ($completed % 250 -eq 0) {
                    $rate = [math]::Round($completed / [math]::Max($stopwatch.Elapsed.TotalSeconds, 0.01), 1)
                    Write-Host "  [DIR $completed/$total] New=$($stats.NewAdded) Dup=$($stats.AlreadyInArchive) Err=$($stats.Errors) ($rate files/s)" -ForegroundColor DarkGray
                }
            }
        }

        foreach ($job in $jobs) {
            $res = $job.PS.EndInvoke($job.Handle)
            $job.PS.Dispose()
            $completed++
            $stats.Scanned++
            switch -Wildcard ($res[0]) {
                'New'       { $stats.NewAdded++ }
                'Duplicate' { $stats.AlreadyInArchive++ }
                'Excluded'  { $stats.SkippedExcluded++ }
                'Empty'     { $stats.SkippedEmpty++ }
                'ERROR|*'   { $stats.Errors++; $errorBag.Add($res[0].Substring(6)) }
            }
            if ($completed % 250 -eq 0 -or $completed -eq $total) {
                $rate = [math]::Round($completed / [math]::Max($stopwatch.Elapsed.TotalSeconds, 0.01), 1)
                Write-Host "  [DIR $completed/$total] New=$($stats.NewAdded) Dup=$($stats.AlreadyInArchive) Err=$($stats.Errors) ($rate files/s)" -ForegroundColor DarkGray
            }
        }
    } finally {
        $pool.Close()
        $pool.Dispose()
    }
}

function Process-ZipArchive {
    param([string]$ZipPath)

    Write-Host "Single-pass streaming ZIP: $ZipPath" -ForegroundColor Cyan
    $zip = [System.IO.Compression.ZipFile]::OpenRead($ZipPath)
    $buffer = New-Object byte[] 1048576 # 1 MB reusable read buffer
    $memLimit = 16777216               # 16 MB in-memory threshold before local %TEMP% staging
    try {
        $entries = $zip.Entries
        $total = $entries.Count
        $idx = 0
        foreach ($entry in $entries) {
            $idx++
            if ([string]::IsNullOrEmpty($entry.Name)) { continue }
            if ($ZipSubpathFilter -and ($entry.FullName -notlike "*$ZipSubpathFilter*")) { continue }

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

            $tempFile = $null
            $memStream = $null
            try {
                # Single-pass decompress + SHA-256 hash
                $sha = [System.Security.Cryptography.SHA256]::Create()
                $inStream = $entry.Open()
                try {
                    if ($entry.Length -le $memLimit) {
                        $memStream = New-Object System.IO.MemoryStream([int]$entry.Length)
                        while (($read = $inStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                            [void]$sha.TransformBlock($buffer, 0, $read, $null, 0)
                            $memStream.Write($buffer, 0, $read)
                        }
                    } else {
                        $tempFile = [System.IO.Path]::GetTempFileName()
                        $tmpOut = New-Object System.IO.FileStream($tempFile, [System.IO.FileMode]::Create, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None, 1048576)
                        try {
                            while (($read = $inStream.Read($buffer, 0, $buffer.Length)) -gt 0) {
                                [void]$sha.TransformBlock($buffer, 0, $read, $null, 0)
                                $tmpOut.Write($buffer, 0, $read)
                            }
                        } finally {
                            $tmpOut.Dispose()
                        }
                    }
                    [void]$sha.TransformFinalBlock($buffer, 0, 0)
                    $hash = ([System.BitConverter]::ToString($sha.Hash) -replace '-', '').ToUpperInvariant()
                } finally {
                    $inStream.Dispose()
                    $sha.Dispose()
                }

                $shard = $hash.Substring(0, 3)
                $shardDir = [System.IO.Path]::Combine($ArchiveRoot, $shard)
                $destFile = [System.IO.Path]::Combine($shardDir, "$hash$ext")

                if ([System.IO.File]::Exists($destFile)) {
                    $stats.AlreadyInArchive++
                    continue
                }

                if (-not $dryRun) {
                    Ensure-ShardDirFast -Shard $shard -ShardDir $shardDir
                    if ($null -ne $memStream) {
                        $outStream = New-Object System.IO.FileStream($destFile, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None, 1048576)
                        try {
                            $memStream.WriteTo($outStream)
                        } finally {
                            $outStream.Dispose()
                        }
                    } else {
                        [System.IO.File]::Copy($tempFile, $destFile, $false)
                    }
                    if ($entry.LastWriteTime -gt [DateTimeOffset]::MinValue) {
                        [System.IO.File]::SetLastWriteTimeUtc($destFile, $entry.LastWriteTime.UtcDateTime)
                    }
                }
                $stats.NewAdded++
            } catch {
                $stats.Errors++
                $errorBag.Add("ZIP $($ZipPath)::$($entry.FullName): $($_.Exception.Message)")
            } finally {
                if ($null -ne $memStream) { $memStream.Dispose() }
                if ($tempFile -and [System.IO.File]::Exists($tempFile)) {
                    [System.IO.File]::Delete($tempFile)
                }
            }

            if ($idx % 250 -eq 0 -or $idx -eq $total) {
                $rate = [math]::Round($idx / [math]::Max($stopwatch.Elapsed.TotalSeconds, 0.01), 1)
                Write-Host "  [ZIP $idx/$total] New=$($stats.NewAdded) Dup=$($stats.AlreadyInArchive) Err=$($stats.Errors) ($rate entries/s)" -ForegroundColor DarkGray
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

Write-Host "=== Sync-PhotosToArchive (Optimized RunspacePool x$ThrottleLimit) ===" -ForegroundColor Cyan
Write-Host "ArchiveRoot: $ArchiveRoot"
Write-Host "Mode:        $(if ($dryRun) { 'DRY-RUN (-WhatIf)' } elseif ($moveMode) { 'MOVE' } else { 'COPY (non-destructive)' })"

foreach ($inputPath in $resolvedInputs) {
    $item = Get-Item -LiteralPath $inputPath
    if ($item.PSIsContainer) {
        Write-Host "Scanning directory: $inputPath" -ForegroundColor Yellow
        $allFiles = @(Get-ChildItem -LiteralPath $inputPath -File -Recurse)
        $zipFiles = @($allFiles | Where-Object { $_.Extension -ieq '.zip' })
        $regularFiles = @($allFiles | Where-Object { $_.Extension -ine '.zip' })
        if ($regularFiles.Count -gt 0) {
            Process-RegularFileBatch -Files $regularFiles
        }
        foreach ($zf in $zipFiles) {
            Process-ZipArchive -ZipPath $zf.FullName
        }
    } elseif ($item.Extension -ieq '.zip') {
        Process-ZipArchive -ZipPath $item.FullName
    } else {
        Process-RegularFileBatch -Files @($item)
    }
}

$stopwatch.Stop()
$elapsedSec = [math]::Round($stopwatch.Elapsed.TotalSeconds, 2)
$overallRate = [math]::Round($stats.Scanned / [math]::Max($stopwatch.Elapsed.TotalSeconds, 0.01), 1)
$stats['ElapsedSeconds'] = $elapsedSec
$stats['FilesPerSec'] = $overallRate

Write-Host "`n=== Summary ===" -ForegroundColor Green
[PSCustomObject]$stats | Format-Table -AutoSize

if ($errorBag.Count -gt 0) {
    Write-Warning "Encountered $($errorBag.Count) error(s):"
    foreach ($err in $errorBag) {
        Write-Warning "  $err"
    }
    exit 1
}
