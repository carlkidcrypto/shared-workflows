# Requires PowerShell (Standard or Core)
# This script is single-threaded (KISS) and does NOT require ForEach-Object -Parallel.

# --- Configuration ---
# The source and the ultimate root for the new hash folders is the current directory.
$CurrentDirectory = Get-Location
$SourceRoot = $CurrentDirectory.Path
$HashAlgorithm = 'SHA256' # Define the hash algorithm for clarity
$HashLength = 64          # SHA256 hash length

# --- Script Start ---
Write-Host "Starting SINGLE-THREADED file organization process (KISS Mode: Hash/Rename/Move)..." -ForegroundColor Cyan
Write-Host "Working Directory: $SourceRoot" -ForegroundColor Yellow
Write-Host "----------------------------------------------------------------------"

# 1. Get all files
# Exclude directories (hash folders) and the script file (*.ps1) itself.
$Files = Get-ChildItem -LiteralPath $SourceRoot -File -Exclude "*.ps1" -ErrorAction SilentlyContinue

if (-not $Files) {
    Write-Host "No files found in $SourceRoot. Exiting." -ForegroundColor Red
    exit
}

$TotalFiles = $Files.Count
Write-Host "Found $TotalFiles files to process." -ForegroundColor Green

# Use a standard List to store results
$Results = [System.Collections.Generic.List[object]]::new()
$FileCounter = 0

# 2. Process all files in a simple, single-threaded foreach loop
foreach ($File in $Files) {
    $FileCounter++
    
    # --- Progress Reporting (Single-Threaded) ---
    $PercentComplete = [int](($FileCounter / $TotalFiles) * 100)
    $Status = "Processing $($File.Name) | File $FileCounter of $TotalFiles"
    Write-Progress -Activity "Organizing Files by SHA256 Hash" -Status $Status -PercentComplete $PercentComplete -Id 1
    
    $FileNameNoExt = $File.BaseName
    $FileExtension = $File.Extension
    $FinalHash = $FileNameNoExt # Start by assuming the name is the hash
    $NeedsRenaming = $false

    # --- HASHING/RENAMING LOGIC ---
    # Check if the file is NOT already named by its hash (i.e., base name length != 64)
    if ($FileNameNoExt.Length -ne $HashLength) {
        $NeedsRenaming = $true
        
        try {
            # 1. Calculate the Hash
            $FinalHash = (Get-FileHash -Path $File.FullName -Algorithm $HashAlgorithm).Hash
            
            # 2. Rename the file to its hash name + extension
            $NewFileName = "$($FinalHash)$($FileExtension)"
            $NewFilePath = Join-Path -Path $File.DirectoryName -ChildPath $NewFileName
            
            Rename-Item -Path $File.FullName -NewName $NewFileName -Force -ErrorAction Stop
            
            # Update the $File object to reflect the new name/path for the Move-Item step
            # Note: This is crucial, as the Move-Item will use the new $NewFilePath
            $File = Get-Item -Path $NewFilePath -ErrorAction Stop
        }
        catch {
             $Results.Add([PSCustomObject]@{
                Status = "HASH_ERROR"
                FileName = $File.Name
                Message = "Hashing/Renaming failed: $($_.Exception.Message)"
            })
            continue # Skip moving this file
        }
    }
    
    # --- MOVE LOGIC ---
    
    # Determine the target folder (first 3 hex chars of the hash: 000-FFF)
    $TargetFolder = $FinalHash.Substring(0, 3).ToUpper()
    
    # Destination Paths
    $DestinationPath = Join-Path -Path $SourceRoot -ChildPath $TargetFolder
    $DestinationFile = Join-Path -Path $DestinationPath -ChildPath $File.Name

    try {
        # 3. Create folder (000-FFF).
        $null = New-Item -Path $DestinationPath -ItemType Directory -Force

        # 4. Move the file
        Move-Item -Path $File.FullName -Destination $DestinationFile -Force -ErrorAction Stop

        $Results.Add([PSCustomObject]@{
            Status = "SUCCESS"
            FileName = $File.Name
            Renamed = $NeedsRenaming
            Destination = $TargetFolder
        })
    }
    catch {
        $Results.Add([PSCustomObject]@{
            Status = "ERROR"
            FileName = $File.Name
            Message = "Move failed: $($_.Exception.Message)"
        })
    }
}

# Clear the progress bar when done
Write-Progress -Activity "Organizing Files by SHA256 Hash" -Status "Complete!" -PercentComplete 100 -Id 1 -Completed

Write-Host "----------------------------------------------------------------------" -ForegroundColor Cyan
Write-Host "Processing complete! Total files evaluated: $($Results.Count)" -ForegroundColor Cyan

# --- Final Summary and Error Reporting ---
$Summary = $Results | Group-Object -Property Status | Select-Object Name, Count

# Output the summary
Write-Host "Summary of operations:" -ForegroundColor Yellow
$Summary | Format-Table -AutoSize

# Check for and report on skipped or error files
$Errors = $Results | Where-Object { $_.Status -match 'ERROR' }
$Skips = $Results | Where-Object { $_.Status -match 'HASH_ERROR' }

if ($Errors.Count -gt 0) {
    Write-Host "`nWARNING: Found $($Errors.Count) errors during file movement." -ForegroundColor Red
    Write-Host "Review the full error list below." -ForegroundColor Red
    $Errors | Format-Table -AutoSize
}

if ($Skips.Count -gt 0) {
    Write-Host "`nNOTE: Found $($Skips.Count) files where hashing failed." -ForegroundColor Yellow
    Write-Host "Review the full error list below." -ForegroundColor Yellow
    $Skips | Format-Table -AutoSize
}

Write-Host "----------------------------------------------------------------------" -ForegroundColor Cyan