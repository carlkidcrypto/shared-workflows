<#
.SYNOPSIS
    Consolidates files from multiple extracted Google Takeout archives into one flat, deduplicated directory.
    Uses SHA256 hashing for unique filenames, and DELETES the source folders upon successful copy.

.DESCRIPTION
    The script iterates through all 'takeout-*-*' folders (EXCLUDING the destination folder), copies files
    from the 'Takeout\Google Photos' subdirectories, renames them to their SHA256 hash plus extension,
    and then deletes the source folder after placing a 'PROCESSING_COMPLETE.txt' marker.

.NOTES
    - RUN THIS SCRIPT from the directory that CONTAINS the 'takeout-...' folders.
    - Folders with the marker 'PROCESSING_COMPLETE.txt' are SKIPPED.
    - The destination folder is explicitly EXCLUDED from processing.
    - **CRITICAL**: Files with the .json extension are explicitly EXCLUDED from copying and hashing.
    - WARNING: THE SCRIPT PERMANENTLY DELETES SOURCE FOLDERS after successful processing. Use with caution!
#>

# Define the root directory where all the 'takeout-...' folders are located (the current location)
$RootDir = (Get-Location).Path
$CompletionMarkerFile = "PROCESSING_COMPLETE.txt"

# Define the target flattened folder name. You can customize this name.
$DestinationDirName = "takeout-20251012T025710Z-1-001_HASHED_FLAT"
$DestinationDir = Join-Path -Path $RootDir -ChildPath $DestinationDirName

# --- Configuration & Setup ---

Write-Host "Starting file consolidation with hash-only file names and immediate cleanup..." -ForegroundColor Cyan
Write-Host "Target flattened folder: '$DestinationDir'" -ForegroundColor Cyan
Write-Warning "Source folders will be DELETED upon successful file copy!"
Write-Host "--------------------------------------------------------"

# 1. Create the destination directory if it doesn't exist
if (-not (Test-Path $DestinationDir)) {
    Write-Host "Creating destination folder: '$DestinationDir'"
    New-Item -Path $DestinationDir -ItemType Directory | Out-Null
} else {
    Write-Host "Destination folder already exists. Appending unique files."
}

# 2. Find all relevant Takeout subfolders AND EXCLUDE THE DESTINATION FOLDER
$TakeoutFolders = Get-ChildItem -Path $RootDir -Directory -Filter "takeout-*-*" |
                  Where-Object { $_.Name -ne $DestinationDirName } |
                  Sort-Object Name

if ($TakeoutFolders.Count -eq 0) {
    Write-Error "No valid 'takeout-*-*' folders found to process. Exiting."
    exit 1
}

Write-Host "Found $($TakeoutFolders.Count) Takeout archive folders to process."

$TotalFilesCopied = 0
$TotalFilesSkipped = 0
$FolderIndex = 0

# 3. Iterate through each main Takeout folder
foreach ($Folder in $TakeoutFolders) {
    $FolderIndex++
    
    # Check 2: Check for completion marker at the root of the takeout folder
    $MarkerPath = Join-Path -Path $Folder.FullName -ChildPath $CompletionMarkerFile
    if (Test-Path $MarkerPath) {
        Write-Host "`n--- [Folder $FolderIndex of $($TakeoutFolders.Count)] SKIPPING: $($Folder.Name) ---" -ForegroundColor DarkMagenta
        Write-Host "Found completion marker '$CompletionMarkerFile'. Assuming previously processed and skipping."
        continue
    }

    Write-Host "`n--- [Folder $FolderIndex of $($TakeoutFolders.Count)] PROCESSING: $($Folder.Name) ---" -ForegroundColor Yellow

    # Define the expected path to the Google Photos content
    $SourcePath = Join-Path -Path $Folder.FullName -ChildPath 'Takeout\Google Photos'

    # Check 1: Ensure the required sub-path exists
    if (-not (Test-Path $SourcePath)) {
        Write-Warning "Could not find sub-path '$SourcePath'. Skipping this folder."
        continue
    }

    # Get all files recursively from the 'Google Photos' path
    # >>> CRITICAL CHANGE HERE: EXCLUDING JSON FILES <<<
    $FilesToCopy = Get-ChildItem -Path $SourcePath -File -Recurse -Exclude "*.json" -ErrorAction SilentlyContinue
    $TotalFilesInSource = $FilesToCopy.Count

    Write-Host "Media files found in source (excluding .json): $TotalFilesInSource"
    $FilesCopiedThisRun = 0
    $FilesSkippedThisRun = 0
    $FilesProcessedThisRun = 0
    $CopyFailed = $false

    # 4. Copy each file, ensuring unique names using SHA256 hash
    foreach ($File in $FilesToCopy) {
        $FilesProcessedThisRun++
        
        # Display current file progress
        Write-Host "  [$FilesProcessedThisRun/$TotalFilesInSource] Hashing: $($File.Name)" -ForegroundColor DarkGray

        # Generate the SHA256 hash of the file's content
        try {
            # Check file size before hashing (optional, but good practice for huge files)
            if ($File.Length -gt 0) {
                $HashObject = Get-FileHash -Path $File.FullName -Algorithm SHA256 -ErrorAction Stop
            } else {
                Write-Warning "    -> SKIPPING: File is 0 bytes. Skipping."
                continue
            }
        } catch {
            Write-Warning "    -> FAILED HASH: Could not process file. Skipping."
            $CopyFailed = $true
            continue
        }

        # Determine the file extension (including the dot)
        $Extension = [System.IO.Path]::GetExtension($File.Name)

        # Create the new, unique filename: [SHA256 Hash][.ext]
        $NewFileName = "$($HashObject.Hash)$Extension"
        $DestinationPath = Join-Path -Path $DestinationDir -ChildPath $NewFileName

        # Check for true content duplication before copying
        if (Test-Path $DestinationPath) {
            $TotalFilesSkipped++
            $FilesSkippedThisRun++
            Write-Host "    -> DUPLICATE: Content already exists as '$NewFileName'. Skipping." -ForegroundColor DarkYellow
            continue
        }

        # Perform the copy operation
        try {
            Copy-Item -Path $File.FullName -Destination $DestinationPath -Force -ErrorAction Stop
            $TotalFilesCopied++
            $FilesCopiedThisRun++
            Write-Host "    -> COPIED: Saved as '$NewFileName'. (Total Unique: $TotalFilesCopied)" -ForegroundColor Green
        } catch {
            Write-Error "    -> FAILED COPY: Could not copy file. Stopping process for this folder."
            $CopyFailed = $true
            break # Exit the inner foreach loop (files)
        }
    }
    
    Write-Host "--------------------------------------------------------"
    Write-Host "Summary for $($Folder.Name):" -ForegroundColor White
    Write-Host "  - Media Files Scanned: $TotalFilesInSource"
    Write-Host "  - Unique Files Copied: $FilesCopiedThisRun" -ForegroundColor Green
    Write-Host "  - Duplicate Files Skipped: $FilesSkippedThisRun" -ForegroundColor DarkYellow

    # 5. Conditional Cleanup (Deletion)
    if (-not $CopyFailed) {
        if ($FilesProcessedThisRun -gt 0) {
            # Write the completion file just before deletion attempt
            "Files Copied: $FilesCopiedThisRun" | Out-File $MarkerPath -Encoding ASCII
            Write-Host "  - MARKER CREATED: Wrote '$CompletionMarkerFile' to $($Folder.Name)." -ForegroundColor DarkGreen
            
            # Delete the original source folder
            try {
                Remove-Item -Path $Folder.FullName -Recurse -Force -ErrorAction Stop
                Write-Host "  - DELETION SUCCESS: Source folder REMOVED." -ForegroundColor Red
            } catch {
                Write-Error "  - DELETION FAILED: Could not remove folder. Manual cleanup required."
            }
        } else {
            Write-Host "  - CLEANUP: Folder contained no media files to process. Skipping deletion and marker."
        }
    } else {
        Write-Error "  - FAILED PROCESSING: Errors detected during copy. Source folder NOT deleted."
    }
}

Write-Host "`n======================================================="
Write-Host "✅ **Consolidation process finished!**" -ForegroundColor Green
Write-Host "Final destination folder: **'$DestinationDir'**" -ForegroundColor Green
Write-Host "TOTAL Unique Files Copied: **$TotalFilesCopied**" -ForegroundColor Green
Write-Host "TOTAL Duplicate Files Skipped: **$TotalFilesSkipped**" -ForegroundColor DarkYellow
Write-Host "======================================================="
