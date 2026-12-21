<#
.SYNOPSIS
Sync carlkidcrypto/shared-workflows main in WSL2 and mirror the
carlkidcrypto-devtools plugin to the local Windows Antigravity config.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File .\sync_plugin_windows.ps1
#>
[CmdletBinding()]
param(
    [string]$WslDistro = "Ubuntu-24.04",
    [string]$WslRepoPath = "/home/carlkidcrypto/Github/shared-workflows",
    [string]$DestPath = "$env:USERPROFILE\.gemini\config\plugins\carlkidcrypto-devtools",
    [switch]$SkipPull
)

$ErrorActionPreference = "Stop"

if (-not $SkipPull) {
    Write-Host "Pulling latest origin/main in WSL2 ($WslDistro): $WslRepoPath"
    $pullCmd = "cd '$WslRepoPath' && git fetch origin --prune && if [ -z `"`$(git status --porcelain)`" ]; then git checkout main && git pull --ff-only origin main; else echo 'WARNING: primary checkout dirty, skipping pull' >&2; fi && git log -n 1 --oneline"
    wsl.exe -d $WslDistro -- bash -lc $pullCmd
    if ($LASTEXITCODE -ne 0) {
        throw "WSL git pull failed with exit code $LASTEXITCODE"
    }
}

$wslSubPath = $WslRepoPath.TrimStart("/") -replace "/", "\"
$sourcePath = "\\wsl.localhost\$WslDistro\$wslSubPath\plugins\carlkidcrypto-devtools"
if (-not (Test-Path $sourcePath)) {
    throw "Plugin source directory not found: $sourcePath"
}

Write-Host "Mirroring $sourcePath -> $DestPath"
robocopy $sourcePath $DestPath /MIR /XD __pycache__ .pytest_cache /XF *.pyc *.pyo .DS_Store | Out-Null
if ($LASTEXITCODE -gt 7) {
    throw "robocopy failed with exit code $LASTEXITCODE"
}

$pluginJson = Get-Content (Join-Path $DestPath "plugin.json") -Raw | ConvertFrom-Json
$skillCount = (Get-ChildItem (Join-Path $DestPath "skills") -Directory).Count
Write-Host "Synced $($pluginJson.name) v$($pluginJson.version) ($skillCount skills) -> $DestPath"
exit 0
