# Native Windows deployment: no Chezmoi, Stow, symlinks, WSL or administrator required.
[CmdletBinding()]
param(
    [ValidateSet('plan', 'apply', 'check', 'rollback')][string]$Mode = 'plan',
    [ValidatePattern('^(all|both|(claude|codex|antigravity)(,(claude|codex|antigravity))*)$')][string]$Clients = 'claude,antigravity',
    [string]$TargetHome = $env:USERPROFILE,
    [string]$Backup,
    # Adopt copies from an earlier deployment of this repo when the ledger is missing.
    [switch]$Adopt,
    # Resolve conflicts interactively when applying in an interactive terminal.
    [switch]$Interactive,
    # Force strict non-interactive conflict handling.
    [switch]$NonInteractive,
    # Run git pull --ff-only in the repo before executing the sync.
    [switch]$Update,
    # Download and verify engram.exe into %USERPROFILE%\.local\bin using ai/runtime-sources.json.
    [switch]$InstallEngram
)
$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot

function Install-EngramBinary {
    param([string]$HomeDir)
    $sourcesPath = Join-Path $repoRoot 'ai\runtime-sources.json'
    if (-not (Test-Path -LiteralPath $sourcesPath)) {
        throw "No se encontro $sourcesPath"
    }
    $sources = Get-Content -LiteralPath $sourcesPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $engramInfo = $sources.engram
    if (-not $engramInfo -or -not $engramInfo.version_verified -or -not $engramInfo.checksums.windows_amd64) {
        throw 'ai/runtime-sources.json no declara version o checksum windows_amd64 para engram.'
    }
    $version = [string]$engramInfo.version_verified
    $expectedHash = ([string]$engramInfo.checksums.windows_amd64).ToLowerInvariant()
    $url = "https://github.com/Gentleman-Programming/engram/releases/download/v$version/engram_${version}_windows_amd64.zip"
    $binDir = Join-Path $HomeDir '.local\bin'
    $destExe = Join-Path $binDir 'engram.exe'
    $tmpDir = Join-Path ([IO.Path]::GetTempPath()) ("engram-" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmpDir | Out-Null
    try {
        $zipPath = Join-Path $tmpDir 'engram.zip'
        Write-Host "[INFO] Descargando engram v$version..."
        Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
        $actualHash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualHash -ne $expectedHash) {
            throw "Checksum SHA-256 invalido para engram v$version (esperado $expectedHash, obtenido $actualHash)."
        }
        $extractDir = Join-Path $tmpDir 'extract'
        Expand-Archive -LiteralPath $zipPath -DestinationPath $extractDir -Force
        $foundExe = Get-ChildItem -Path $extractDir -Filter 'engram.exe' -Recurse | Select-Object -First 1
        if (-not $foundExe) {
            throw 'El archivo descargado no contiene engram.exe.'
        }
        New-Item -ItemType Directory -Path $binDir -Force | Out-Null
        Copy-Item -LiteralPath $foundExe.FullName -Destination $destExe -Force
        Write-Host "[OK] engram v$version instalado en $destExe (SHA-256 verificado)."
        $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
        if (-not $userPath -or ($userPath -split ';' | Where-Object { $_.TrimEnd('\') -ieq $binDir.TrimEnd('\') }).Count -eq 0) {
            Write-Warning "Anade '$binDir' a tu variable PATH de usuario para que Claude/Antigravity encuentren engram.exe."
        }
    } finally {
        if (Test-Path -LiteralPath $tmpDir) {
            Remove-Item -LiteralPath $tmpDir -Recurse -Force
        }
    }
}

if ($InstallEngram) {
    Install-EngramBinary -HomeDir $TargetHome
    if (-not $PSBoundParameters.ContainsKey('Mode')) {
        exit 0
    }
}

if ($Update) {
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) { throw 'Instala Git para usar -Update.' }
    $dirty = & $git.Source -C $repoRoot status --porcelain
    if ($dirty) {
        Write-Warning 'El repositorio tiene cambios locales; se omite git pull --ff-only.'
    } else {
        & $git.Source -C $repoRoot pull --ff-only
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
}

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { throw 'Instala Python 3.11 o posterior y reinicia la terminal.' }
& $python.Source -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'Se necesita Python 3.11 o posterior.' }

$arguments = @((Join-Path $PSScriptRoot 'sync-ai.py'), $Mode,
    '--platform', 'windows', '--clients', $Clients, '--home', $TargetHome)
if ($Backup) { $arguments += @('--backup', $Backup) }
if ($Adopt) { $arguments += '--adopt' }
if ($Interactive -and -not $NonInteractive) {
    $arguments += '--interactive'
} elseif ($NonInteractive) {
    $arguments += '--non-interactive'
}

& $python.Source @arguments
exit $LASTEXITCODE
