[CmdletBinding()]
param(
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'

$startupDir = [Environment]::GetFolderPath('Startup')
$shortcutPath = Join-Path $startupDir 'LocalSend Share.lnk'

if ($Uninstall) {
    if (Test-Path -LiteralPath $shortcutPath) {
        Remove-Item -LiteralPath $shortcutPath -Force
        Write-Host "[OK] Removed startup shortcut: $shortcutPath"
    }
    else {
        Write-Host "[INFO] Startup shortcut was not present: $shortcutPath"
    }
    exit 0
}

$scriptDir = Split-Path -Parent $PSCommandPath
$shareScript = Join-Path $scriptDir 'local-share.ps1'
$ahkScript = Join-Path $scriptDir 'local-share.ahk'

foreach ($required in @($shareScript, $ahkScript)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required file missing: $required"
    }
}

$ahkCandidates = @()
if ($env:ProgramFiles) {
    $ahkCandidates += (Join-Path $env:ProgramFiles 'AutoHotkey\v2\AutoHotkey64.exe')
    $ahkCandidates += (Join-Path $env:ProgramFiles 'AutoHotkey\v2\AutoHotkey.exe')
}
if ($env:LOCALAPPDATA) {
    $ahkCandidates += (Join-Path $env:LOCALAPPDATA 'Programs\AutoHotkey\v2\AutoHotkey64.exe')
    $ahkCandidates += (Join-Path $env:LOCALAPPDATA 'Programs\AutoHotkey\v2\AutoHotkey.exe')
}
foreach ($cmdName in @('AutoHotkey64.exe', 'AutoHotkey.exe')) {
    $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) {
        $ahkCandidates += $cmd.Source
    }
}

$ahkExe = $null
foreach ($candidate in $ahkCandidates) {
    if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $ahkExe = (Resolve-Path -LiteralPath $candidate).Path
        break
    }
}
if (-not $ahkExe) {
    throw 'AutoHotkey v2 was not found. Install it with: winget install --id AutoHotkey.AutoHotkey --exact'
}

$localSendCandidates = @()
foreach ($cmdName in @('localsend_app.exe', 'localsend.exe')) {
    $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) {
        $localSendCandidates += $cmd.Source
    }
}
if ($env:LOCALAPPDATA) {
    $localSendCandidates += (Join-Path $env:LOCALAPPDATA 'Programs\LocalSend\localsend_app.exe')
}
if ($env:ProgramFiles) {
    $localSendCandidates += (Join-Path $env:ProgramFiles 'LocalSend\localsend_app.exe')
}
$pf86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
if ($pf86) {
    $localSendCandidates += (Join-Path $pf86 'LocalSend\localsend_app.exe')
}
if ($env:USERPROFILE) {
    $localSendCandidates += (Join-Path $env:USERPROFILE 'scoop\apps\localsend\current\localsend_app.exe')
}

$localSendExe = $null
foreach ($candidate in $localSendCandidates) {
    if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $localSendExe = (Resolve-Path -LiteralPath $candidate).Path
        break
    }
}
if (-not $localSendExe) {
    Write-Warning 'LocalSend (localsend_app.exe) was not found yet. Install it with: winget install --id LocalSend.LocalSend --exact'
}
else {
    try {
        $info = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($localSendExe)
        foreach ($raw in @($info.ProductVersion, $info.FileVersion)) {
            if ($raw -and ($raw -match '^(\d+\.\d+\.\d+)')) {
                if ([version]$Matches[1] -lt [version]'1.18.0') {
                    Write-Host "[INFO] LocalSend $($Matches[1]) detected; upgrade for native --text clipboard messages: winget upgrade --id LocalSend.LocalSend --exact"
                }
                break
            }
        }
    }
    catch {
        # Version inspection is advisory; older builds still receive staged .txt files.
    }
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $ahkExe
$shortcut.Arguments = ('"{0}"' -f $ahkScript)
$shortcut.WorkingDirectory = $scriptDir
$shortcut.Description = 'LocalSend clipboard, image, and file share shortcut'
$shortcut.Save()

Write-Host "[OK] Created startup shortcut: $shortcutPath"
Write-Host "[OK] AutoHotkey v2 target: $ahkExe"
Write-Host "[INFO] Default shortcut: Ctrl + Alt + X (edit $ahkScript for Hyper + X)"
