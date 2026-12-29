[CmdletBinding()]
param(
    [ValidateSet('auto', 'clipboard', 'file', 'folder', 'panel')]
    [string]$Mode = 'auto',
    [string[]]$Paths = @(),
    [string]$LocalSendExe = ''
)

$ErrorActionPreference = 'Stop'

function Quote-Win32Arg {
    param([Parameter(Mandatory = $true)][AllowEmptyString()][string]$Value)

    if ($Value.Length -eq 0) {
        return '""'
    }
    if ($Value -notmatch '[\s"]') {
        return $Value
    }

    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append('"')
    $backslashes = 0
    foreach ($ch in $Value.ToCharArray()) {
        if ($ch -eq '\') {
            $backslashes++
            continue
        }
        if ($ch -eq '"') {
            [void]$sb.Append('\' * ($backslashes * 2 + 1))
            [void]$sb.Append('"')
            $backslashes = 0
            continue
        }
        if ($backslashes -gt 0) {
            [void]$sb.Append('\' * $backslashes)
            $backslashes = 0
        }
        [void]$sb.Append($ch)
    }
    if ($backslashes -gt 0) {
        [void]$sb.Append('\' * ($backslashes * 2))
    }
    [void]$sb.Append('"')
    return $sb.ToString()
}

# Re-invoke in STA mode when touching Windows clipboard or WinForms dialogs.
$needsSta = ($Mode -in @('auto', 'clipboard')) -or (($Mode -in @('file', 'folder')) -and $Paths.Count -eq 0)
if ($needsSta -and [Threading.Thread]::CurrentThread.ApartmentState -ne [Threading.ApartmentState]::STA) {
    $hostExe = (Get-Process -Id $PID).Path
    $relaunchArgs = @('-NoProfile', '-STA', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Mode', $Mode)
    if ($LocalSendExe) {
        $relaunchArgs += @('-LocalSendExe', $LocalSendExe)
    }
    foreach ($item in $Paths) {
        $relaunchArgs += @('-Paths', $item)
    }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $hostExe
    $psi.Arguments = ($relaunchArgs | ForEach-Object { Quote-Win32Arg $_ }) -join ' '
    $psi.UseShellExecute = $false
    $proc = [System.Diagnostics.Process]::Start($psi)
    $proc.WaitForExit()
    exit $proc.ExitCode
}

function Show-Notification {
    param([Parameter(Mandatory = $true)][string]$Message)

    try {
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        Add-Type -AssemblyName System.Drawing -ErrorAction Stop
        $icon = New-Object System.Windows.Forms.NotifyIcon
        $icon.Icon = [System.Drawing.SystemIcons]::Information
        $icon.Visible = $true
        $icon.ShowBalloonTip(3500, 'LocalSend', $Message, [System.Windows.Forms.ToolTipIcon]::Warning)
        Start-Sleep -Milliseconds 1200
        $icon.Visible = $false
        $icon.Dispose()
    }
    catch {
        Write-Error $Message
    }
}

function Resolve-LocalSendExe {
    param([string]$ExplicitPath)

    $candidates = @()
    if ($ExplicitPath) { $candidates += $ExplicitPath }
    if ($env:LOCALSEND_EXE) { $candidates += $env:LOCALSEND_EXE }

    foreach ($cmdName in @('localsend_app.exe', 'localsend.exe')) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) {
            $candidates += $cmd.Source
        }
    }

    if ($env:LOCALAPPDATA) {
        $candidates += (Join-Path $env:LOCALAPPDATA 'Programs\LocalSend\localsend_app.exe')
    }
    if ($env:ProgramFiles) {
        $candidates += (Join-Path $env:ProgramFiles 'LocalSend\localsend_app.exe')
    }
    $pf86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
    if ($pf86) {
        $candidates += (Join-Path $pf86 'LocalSend\localsend_app.exe')
    }
    if ($env:USERPROFILE) {
        $candidates += (Join-Path $env:USERPROFILE 'scoop\apps\localsend\current\localsend_app.exe')
    }

    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    return $null
}

function Get-LocalSendVersion {
    param([Parameter(Mandatory = $true)][string]$ExePath)

    try {
        $info = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($ExePath)
        foreach ($raw in @($info.ProductVersion, $info.FileVersion)) {
            if ($raw -and ($raw -match '^(\d+\.\d+\.\d+)')) {
                return [version]$Matches[1]
            }
        }
    }
    catch {
        return $null
    }
    return $null
}

function Test-LocalSendSupportsTextArg {
    param([Parameter(Mandatory = $true)][string]$ExePath)

    # LocalSend added --text / -t support in 1.18.0; older builds ignore it and load paths only.
    $version = Get-LocalSendVersion -ExePath $ExePath
    return ($null -ne $version -and $version -ge [version]'1.18.0')
}

function Start-LocalSend {
    param(
        [Parameter(Mandatory = $true)][string]$ExePath,
        [string[]]$ArgsList = @()
    )

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $ExePath
    $psi.UseShellExecute = $false
    if ($ArgsList.Count -gt 0) {
        $psi.Arguments = ($ArgsList | ForEach-Object { Quote-Win32Arg $_ }) -join ' '
    }
    [void][System.Diagnostics.Process]::Start($psi)
}

function Get-ShareTempDir {
    $baseTemp = if ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'Temp' } else { $env:TEMP }
    $stageDir = Join-Path $baseTemp 'local-share'
    if (-not (Test-Path -LiteralPath $stageDir)) {
        New-Item -ItemType Directory -Path $stageDir -Force | Out-Null
    }

    # Staged files remain available while the running LocalSend window reads them.
    $cutoff = (Get-Date).ToUniversalTime().AddMinutes(-30)
    Get-ChildItem -LiteralPath $stageDir -File -ErrorAction SilentlyContinue |
        Where-Object { $_.LastWriteTimeUtc -lt $cutoff } |
        Remove-Item -Force -ErrorAction SilentlyContinue

    return $stageDir
}

function Test-ClipboardIsProtected {
    $data = [System.Windows.Forms.Clipboard]::GetDataObject()
    if ($null -eq $data) {
        return $false
    }

    foreach ($format in @('ExcludeClipboardContentFromMonitorProcessing', 'Clipboard Viewer Ignore')) {
        if ($data.GetDataPresent($format, $false)) {
            return $true
        }
    }

    if ($data.GetDataPresent('CanIncludeInClipboardHistory', $false)) {
        $raw = $data.GetData('CanIncludeInClipboardHistory', $false)
        if ($raw -is [System.IO.MemoryStream]) {
            $bytes = $raw.ToArray()
            if ($bytes.Length -ge 4 -and [BitConverter]::ToInt32($bytes, 0) -eq 0) {
                return $true
            }
        }
        elseif ($raw -is [byte[]]) {
            if ($raw.Length -ge 4 -and [BitConverter]::ToInt32($raw, 0) -eq 0) {
                return $true
            }
        }
        elseif ($raw -is [int] -and $raw -eq 0) {
            return $true
        }
    }

    return $false
}

function Send-Paths {
    param(
        [Parameter(Mandatory = $true)][string]$ExePath,
        [Parameter(Mandatory = $true)][string[]]$InputPaths
    )

    $resolved = @()
    foreach ($item in $InputPaths) {
        if ($item -and (Test-Path -LiteralPath $item)) {
            $resolved += (Resolve-Path -LiteralPath $item).Path
        }
    }
    if ($resolved.Count -eq 0) {
        Show-Notification 'The selected path no longer exists.'
        exit 1
    }
    Start-LocalSend -ExePath $ExePath -ArgsList $resolved
}

function Send-Clipboard {
    param([Parameter(Mandatory = $true)][string]$ExePath)

    Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
    Add-Type -AssemblyName System.Drawing -ErrorAction Stop

    if (Test-ClipboardIsProtected) {
        Show-Notification 'Clipboard holds a protected secret and was not shared.'
        exit 1
    }

    if ([System.Windows.Forms.Clipboard]::ContainsFileDropList()) {
        $dropList = [System.Windows.Forms.Clipboard]::GetFileDropList()
        $filePaths = @()
        foreach ($entry in $dropList) {
            if ($entry -and (Test-Path -LiteralPath $entry)) {
                $filePaths += (Resolve-Path -LiteralPath $entry).Path
            }
        }
        if ($filePaths.Count -gt 0) {
            Start-LocalSend -ExePath $ExePath -ArgsList $filePaths
            return
        }
    }

    if ([System.Windows.Forms.Clipboard]::ContainsImage()) {
        $image = [System.Windows.Forms.Clipboard]::GetImage()
        if ($null -eq $image) {
            Show-Notification 'The clipboard image could not be read.'
            exit 1
        }
        try {
            $stageDir = Get-ShareTempDir
            $name = 'clipboard-{0}-{1}.png' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), ([Guid]::NewGuid().ToString('N').Substring(0, 8))
            $target = Join-Path $stageDir $name
            $image.Save($target, [System.Drawing.Imaging.ImageFormat]::Png)
            Start-LocalSend -ExePath $ExePath -ArgsList @($target)
            return
        }
        finally {
            $image.Dispose()
        }
    }

    if ([System.Windows.Forms.Clipboard]::ContainsText()) {
        $text = [System.Windows.Forms.Clipboard]::GetText()
        if ([string]::IsNullOrEmpty($text)) {
            Show-Notification 'The clipboard is empty.'
            exit 1
        }
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        $bytes = $utf8NoBom.GetBytes($text)
        if ((Test-LocalSendSupportsTextArg -ExePath $ExePath) -and ($bytes.Length -le 16384) -and ($text.IndexOf([char]0) -lt 0) -and (-not [string]::IsNullOrWhiteSpace($text))) {
            Start-LocalSend -ExePath $ExePath -ArgsList @('--text', $text)
            return
        }
        $stageDir = Get-ShareTempDir
        $name = 'clipboard-{0}-{1}.txt' -f (Get-Date -Format 'yyyyMMdd-HHmmss'), ([Guid]::NewGuid().ToString('N').Substring(0, 8))
        $target = Join-Path $stageDir $name
        [System.IO.File]::WriteAllBytes($target, $bytes)
        Start-LocalSend -ExePath $ExePath -ArgsList @($target)
        return
    }

    Show-Notification 'The clipboard is empty.'
    exit 1
}

$exe = Resolve-LocalSendExe -ExplicitPath $LocalSendExe
if (-not $exe) {
    Show-Notification 'LocalSend (localsend_app.exe) was not found.'
    exit 1
}

switch ($Mode) {
    'auto' { Send-Clipboard -ExePath $exe }
    'clipboard' { Send-Clipboard -ExePath $exe }
    'panel' { Start-LocalSend -ExePath $exe }
    'file' {
        if ($Paths.Count -gt 0) {
            Send-Paths -ExePath $exe -InputPaths $Paths
            break
        }
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $dialog = New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title = 'Share files with LocalSend'
        $dialog.Multiselect = $true
        try {
            if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
                Send-Paths -ExePath $exe -InputPaths $dialog.FileNames
            }
        }
        finally {
            $dialog.Dispose()
        }
    }
    'folder' {
        if ($Paths.Count -gt 0) {
            Send-Paths -ExePath $exe -InputPaths $Paths
            break
        }
        Add-Type -AssemblyName System.Windows.Forms -ErrorAction Stop
        $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
        $dialog.Description = 'Share folder with LocalSend'
        try {
            if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK -and $dialog.SelectedPath) {
                Send-Paths -ExePath $exe -InputPaths @($dialog.SelectedPath)
            }
        }
        finally {
            $dialog.Dispose()
        }
    }
}
