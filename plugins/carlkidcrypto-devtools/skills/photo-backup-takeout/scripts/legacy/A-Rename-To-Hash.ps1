<#
.SYNOPSIS
    Renames all files in the current directory to their SHA256 hash, overwriting content duplicates,
    and then sorts them into subdirectories based on a dynamic number of hash characters.

.DESCRIPTION
    The script first ensures unique naming by calculating the SHA256 hash of each file.
    It skips the hash calculation if the filename already matches the SHA256 pattern.
    If a file with the same hash (duplicate content) already exists, the existing file is
    overwritten by the current file. It then calculates the necessary hash character length (N)
    required to maintain an average of ~100 files per folder and sorts all hash-named files
    into N-character subfolders.

.NOTES
    * **PHASE 1 (Hashing & Renaming):** PARALLEL, processed in batches of 100 for better resource management. Skips hashing for files already named by hash.
    * **PHASE 0 (Cleanup):** Recursively deletes all .json files.
    * **PHASE 2 (Sorting):** PARALLEL. Now uses the same **batching** mechanism as Phase 1 for clearer progress output.
    * Requires **PowerShell 7+** (pwsh.exe) for parallel execution.
    * **FIXED:** Added a null check in the parallel block to prevent "Cannot bind argument to parameter 'Path' because it is null" during final batch processing.
    * **UPDATED:** Added safety check and enhanced error logging/reporting for file moving failures in Phase 2.
#>

Write-Host "Starting FULLY PARALLEL file hashing, renaming, and DYNAMIC sorting (Batch Mode)..." -ForegroundColor Cyan

# Define the current directory
$CurrentDir = (Get-Location).Path
$ScriptFileName = $MyInvocation.MyCommand.Name
$TargetFilesPerFolder = 100
$ErrorActionPreference = "Stop" # Centralize error handling

# New: Define the batch size for Phase 1 (reused for Phase 2)
$BatchSize = 100 

# Shared variables for progress tracking
$Global:FilesProcessed = 0
$Global:TotalFiles = 0
$ThrottleLimit = 10 # Limit parallel threads to manage I/O and CPU contention

# --- PHASE 0: JSON File Deletion (RECURSIVE) ---

Write-Host "`n--- PHASE 0: Deleting .json Files (RECURSIVE) ---" -ForegroundColor Red

$JsonFiles = Get-ChildItem -Path $CurrentDir -Filter "*.json" -File -Recurse -ErrorAction SilentlyContinue

if ($JsonFiles.Count -gt 0) {
    Write-Host "Found $($JsonFiles.Count) .json files to delete (recursively)." -ForegroundColor Red
    try {
        $JsonFiles | Remove-Item -Force -ErrorAction Stop
        Write-Host "Successfully deleted $($JsonFiles.Count) .json files." -ForegroundColor Red
    } catch {
        Write-Error "ERROR: Failed to delete all .json files. Skipping Phase 1."
        exit 1
    }
} else {
    Write-Host "No .json files found to delete."
}

# --- PHASE 1: Hashing and Renaming (with Overwrite) - PARALLEL EXECUTION IN BATCHES ---

Write-Host "`n--- PHASE 1: Hashing, Renaming, and Overwriting Duplicates (Parallel Batches) ---" -ForegroundColor Yellow

# Check for PowerShell 7+ for parallel processing
if ($PSVersionTable.PSVersion.Major -lt 7) {
    Write-Error "ERROR: ForEach-Object -Parallel requires PowerShell 7 or later. Exiting."
    exit 1
}

# Collect all files *once* and store them in memory for batching
$AllFilesToHash = Get-ChildItem -Path $CurrentDir -File |
    Where-Object { $_.Name -ne $ScriptFileName } |
    Sort-Object Name # Sort to make batching deterministic

if ($AllFilesToHash.Count -eq 0) {
    Write-Host "No files found to process. Exiting."
    exit 0 
}

$Global:TotalFiles = $AllFilesToHash.Count
$FilesCount = $Global:TotalFiles
$TotalBatches = [math]::Ceiling($FilesCount / $BatchSize)

Write-Host "Found $($FilesCount) files to process in Phase 1."
Write-Host "Processing in $($TotalBatches) batches of $($BatchSize) files..." -ForegroundColor DarkYellow

# Initialize counters for batch aggregation
$AllParallelResults = @()
$FilesRenamed = 0
$FilesOverwritten = 0
$FilesSkipped = 0
$FilesPreHashed = 0 
$BatchNumber = 0

# Loop through the files in batches
for ($i = 0; $i -lt $FilesCount; $i += $BatchSize) {
    $BatchNumber++
    
    # Use array slicing instead of Select-Object -Index for slightly safer boundary handling
    $MaxIndex = [System.Math]::Min($i + $BatchSize - 1, $FilesCount - 1)
    $BatchFiles = $AllFilesToHash[$i..$MaxIndex]

    Write-Host "`n-- Starting Batch $BatchNumber of $TotalBatches (Files: $($i + 1) to $($i + $BatchFiles.Count)) --" -ForegroundColor Yellow
    
    # Process the batch in parallel
    $BatchResults = $BatchFiles | ForEach-Object -ThrottleLimit $ThrottleLimit -Parallel {
        param($File)
        
        # <<< CRITICAL FIX: Guard against null items in the pipeline (from the final batch) >>>
        if (-not $File) { 
            return # Skip if a null object was passed from batch selection
        }
        # <<< END FIX >>>

        $CurrentDir = $using:CurrentDir
        $ScriptFileName = $using:ScriptFileName
        $TotalFiles = $using:Global:TotalFiles # Still use total for overall progress
        $BatchSize = $using:BatchSize

        $Result = [PSCustomObject]@{
            OriginalName = $File.Name
            NewFileName  = $null
            Hash         = $null
            Status       = 'Skipped' # Default status
            Message      = $null
        }
        
        # 1. Skip the script file itself
        if ($File.Name -eq $ScriptFileName) { return $Result }

        # 2. Check if the file is ALREADY A HASH (The Optimization)
        $IsAlreadyHashed = $File.BaseName.Length -eq 64 -and $File.BaseName -match '^[0-9A-Fa-f]{64}$'
        
        if ($IsAlreadyHashed) {
            $Result.Hash = $File.BaseName
        } else {
            # Generate the SHA256 hash (The expensive operation)
            try {
                $Hash = (Get-FileHash -Path $File.FullName -Algorithm SHA256).Hash
                $Result.Hash = $Hash
            } catch {
                $Result.Status = 'Error'
                $Result.Message = "Failed to generate hash: $($_.Exception.Message)"
                return $Result
            }
        }

        $Extension = [System.IO.Path]::GetExtension($File.Name)
        $NewFileName = "$($Result.Hash)$Extension"
        $NewFilePath = Join-Path -Path $CurrentDir -ChildPath $NewFileName
        $Result.NewFileName = $NewFileName

        try {
            # --- Duplicate Content Check (File with final hash name already exists) ---
            if (Test-Path $NewFilePath) {
                if ($File.Name -ne $NewFileName) {
                    # True duplicate: different name, same content. OVERWRITE.
                    # We must ensure we're not trying to overwrite with a file that is already the destination file.
                    Remove-Item -Path $NewFilePath -Force -ErrorAction Stop
                    Rename-Item -Path $File.FullName -NewName $NewFileName -Force -ErrorAction Stop
                    $Result.Status = 'Overwritten'
                } else {
                    # Already hash-named AND the file exists.
                    $Result.Status = 'Skipped'
                    $Result.Message = "Already named hash, path exists. Skipping rename."
                }
            } 
            # --- Unique Content Check (File does not yet exist with the final hash name) ---
            else {
                if ($IsAlreadyHashed) {
                    # Unique hash-named file. No rename needed, skip operation.
                    $Result.Status = 'Skipped'
                    $Result.Message = "Already hash-named, no rename needed."
                } else {
                    # Unique file, unique name. Perform the rename.
                    Rename-Item -Path $File.FullName -NewName $NewFileName -Force -ErrorAction Stop
                    $Result.Status = 'Renamed'
                }
            }
        } catch {
            $Result.Status = 'Error'
            $Result.Message = "File operation failed: $($_.Exception.Message)"
            # Note: We don't Write-Error here because it clogs the console during hashing, we summarize errors later.
            return $Result
        }
        
        # === VERBOSE OUTPUT: INCREMENT COUNTER AND REPORT PROGRESS ===
        $global:FilesProcessed++
        if ($global:FilesProcessed % $BatchSize -eq 0 -or $global:FilesProcessed -eq $TotalFiles) {
            Write-Host "PROGRESS: Processed $($global:FilesProcessed)/$($TotalFiles) files." -ForegroundColor DarkCyan 
        }
        # ==========================================================

        return $Result
    }
    
    # Aggregate results from the batch
    $AllParallelResults += $BatchResults
}

# --- PROCESS FINAL RESULTS AND SUMMARY (OUTSIDE BATCH LOOP) ---

Write-Host "Parallel Hashing Complete. Summarizing results..." -ForegroundColor DarkCyan
$Global:FilesProcessed = 0 # Reset for Phase 2

foreach ($Result in $AllParallelResults) {
    switch ($Result.Status) {
        'Renamed'     { $FilesRenamed++ }
        'Overwritten' { $FilesOverwritten++ }
        'Skipped'     { 
            if ($Result.Message -like "*Already hash-named*" -or $Result.Message -like "*Filename is already a hash.*") {
                $FilesPreHashed++ 
            } else {
                $FilesSkipped++ 
            }
        }
        'Error'       { 
            Write-Error "Failed to process $($Result.OriginalName). Reason: $($Result.Message)"
        }
    }
}

Write-Host "`n--- PHASE 1 COMPLETE: Files Renamed & Duplicates Overwritten ---" -ForegroundColor Green

# ---------------------------------------------------------------------------------------

# --- PHASE 2: Dynamic Sorting Files into Subfolders (PARALLEL EXECUTION with Batching) ---

Write-Host "`n--- PHASE 2: Dynamic Sorting Files into Subfolders (Parallel Batches) ---" -ForegroundColor Yellow

# CRUCIAL FOR RE-RUNNABILITY: Only look for files in the *root folder* that match the hash format.
$FilesToSort = Get-ChildItem -Path $CurrentDir -File |
    Where-Object { 
        $_.Name -ne $ScriptFileName -and
        $_.BaseName.Length -eq 64 -and 
        $_.BaseName -match '^[0-9A-Fa-f]{64}$' 
    }

$TotalFiles = $FilesToSort.Count
$Global:TotalFiles = $TotalFiles # Update TotalFiles for this phase
$Global:FilesProcessed = 0 # Reset counter

if ($TotalFiles -eq 0) {
    Write-Warning "No new hashed files found in the root directory to sort. Skipping Phase 2."
    # Fall through to final summary
} else {

    # ----------------------------------------------------
    # DYNAMIC SHARDING CALCULATION
    # ----------------------------------------------------
    $DesiredFolders = [math]::Ceiling($TotalFiles / $TargetFilesPerFolder)
    $HashLength = 1

    while ([math]::Pow(16, $HashLength) -lt $DesiredFolders) {
        $HashLength++
    }

    $TotalFolders = [int][math]::Pow(16, $HashLength)
    $AverageFilesPerFolder = [math]::Round($TotalFiles / $TotalFolders, 1)

    Write-Host "Total Unsorted Hashed Files Found: $TotalFiles" -ForegroundColor DarkYellow
    Write-Host "Calculated Hash Length (N): $($HashLength) characters" -ForegroundColor Green
    Write-Host "This aims for an average of $($AverageFilesPerFolder) files per folder across $($TotalFolders) potential folders." -ForegroundColor DarkGreen

    # --- PHASE 2 BATCHING START (REPLACING SINGLE PIPELINE) ---
    $FilesCount = $TotalFiles
    $TotalBatches = [math]::Ceiling($FilesCount / $BatchSize)
    $MoveResults = @() # Accumulator for all move results
    $BatchNumber = 0

    # Loop through the files in batches, reusing $BatchSize from Phase 1
    for ($i = 0; $i -lt $FilesCount; $i += $BatchSize) {
        $BatchNumber++
        
        # Use array slicing for batch selection
        $MaxIndex = [System.Math]::Min($i + $BatchSize - 1, $FilesCount - 1)
        $BatchFiles = $FilesToSort[$i..$MaxIndex]

        # New: Batch Start Output
        Write-Host "`n-- Starting Batch $BatchNumber of $TotalBatches (Files: $($i + 1) to $($i + $BatchFiles.Count)) --" -ForegroundColor Yellow
        
        # Process the batch in parallel
        $BatchResults = $BatchFiles | ForEach-Object -ThrottleLimit $ThrottleLimit -Parallel {
            param($File)
            
            # <<< SAFETY FIX: Guard against null items in the pipeline >>>
            if (-not $File) {
                return
            }
            # <<< END SAFETY FIX >>>
            
            $CurrentDir = $using:CurrentDir
            $HashLength = $using:HashLength
            $Result = [PSCustomObject]@{ Status = 'Failed'; OriginalName = $File.Name; Message = $null }

            try {
                $BaseName = $File.BaseName
                $FolderName = $BaseName.Substring(0, $HashLength) 

                $DestinationFolder = Join-Path -Path $CurrentDir -ChildPath $FolderName
                
                # Create folder (allowing multiple threads to try)
                if (-not (Test-Path $DestinationFolder)) {
                    # -ErrorAction SilentlyContinue handles race conditions where another thread creates the folder first
                    New-Item -Path $DestinationFolder -ItemType Directory -ErrorAction SilentlyContinue | Out-Null
                }
                
                $DestinationFilePath = Join-Path -Path $DestinationFolder -ChildPath $File.Name

                # Explicit Overwrite Check and Delete 
                if (Test-Path $DestinationFilePath) {
                    Remove-Item -Path $DestinationFilePath -Force -ErrorAction Stop
                }

                Move-Item -Path $File.FullName -Destination $DestinationFilePath -Force -ErrorAction Stop
                $Result.Status = 'Moved'
                $Result.NewFolder = $FolderName
            } catch {
                # <<< ENHANCED ERROR LOGGING >>>
                $Result.Message = "Move failed for $($File.Name): $($_.Exception.Message)"
                Write-Error "Move failed for $($File.Name): $($_.Exception.Message)" # Log error to host explicitly
                # <<< END ENHANCED ERROR LOGGING >>>
            }
            
            # === VERBOSE OUTPUT: INCREMENT COUNTER ===
            $global:FilesProcessed++
            # Removed Write-Progress and internal Write-Host for cleaner batch output
            # =======================================

            return $Result
        }

        # Aggregate results from the batch
        $MoveResults += $BatchResults
        
        # Progress update after each batch
        Write-Host "PROGRESS: Processed $($global:FilesProcessed)/$($FilesCount) files." -ForegroundColor DarkCyan
    }
    # --- PHASE 2 BATCHING END ---

    $FilesMoved = ($MoveResults | Where-Object { $_.Status -eq 'Moved' }).Count
    $FilesFailedToMove = ($MoveResults | Where-Object { $_.Status -eq 'Failed' }).Count
    
    if ($FilesFailedToMove -gt 0) {
        Write-Error "WARNING: $FilesFailedToMove files failed to move during sorting. Check error log above."
    }
    
    # Removed Write-Progress for full completion for cleaner batch output
}

Write-Host "`n======================================================="
Write-Host "✅ **Processing finished! (Dynamic Sharding Complete)**" -ForegroundColor Green
Write-Host "Total Files Hashed & Renamed: **$FilesRenamed**" -ForegroundColor Green
Write-Host "Total Files Already Hashed (Skipped Hashing): **$FilesPreHashed**" -ForegroundColor DarkYellow
Write-Host "Total Duplicate Files Overwritten: **$FilesOverwritten**" -ForegroundColor DarkMagenta
if ($TotalFiles -gt 0) {
    Write-Host "Total Files Successfully Moved (Sorted): **$FilesMoved**" -ForegroundColor Green
    Write-Host "Total Files Failed to Move: **$FilesFailedToMove**" -ForegroundColor Red
    Write-Host "Sorted using **$HashLength** hash characters into **$TotalFolders** potential folders."
} else {
    Write-Host "No files required sorting in Phase 2." -ForegroundColor DarkYellow
}
Write-Host "======================================================="
