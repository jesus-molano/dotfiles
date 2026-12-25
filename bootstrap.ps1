# Bootstrap de una linea para Windows (capa de IA, sin admin ni WSL).
# Uso: irm https://raw.githubusercontent.com/jesus-molano/dotfiles/main/bootstrap.ps1 | iex
[CmdletBinding()]
param(
    [string]$RepoUrl = 'https://github.com/jesus-molano/dotfiles.git',
    [string]$Destination = (Join-Path $env:USERPROFILE 'dotfiles'),
    [ValidatePattern('^$|^(all|both|(claude|codex|antigravity)(,(claude|codex|antigravity))*)$')][string]$Clients = '',
    [switch]$Standalone,
    [switch]$Chezmoi,
    [switch]$SkipEngram
)
$ErrorActionPreference = 'Stop'

function Assert-LocalDirectory {
    param([string]$Path)
    if ($Path -match 'OneDrive|LocalCache|WindowsApps') {
        throw "La ruta '$Path' parece virtualizada o sincronizada (OneDrive/MSIX). Usa una carpeta local real como '$env:USERPROFILE\dotfiles'."
    }
    if (Test-Path -LiteralPath $Path) {
        $item = Get-Item -LiteralPath $Path -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "La ruta '$Path' es un enlace/junction. Usa una carpeta local real."
        }
    }
}

function Ensure-Command {
    param(
        [string]$CommandName,
        [string]$WingetId,
        [string]$Label
    )
    if (Get-Command $CommandName -ErrorAction SilentlyContinue) {
        return $true
    }
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget) {
        $answer = Read-Host "Falta $Label. ¿Instalarlo con winget ($WingetId)? [S/n]"
        if ($answer -eq '' -or $answer -match '^[sSyY]') {
            & $winget.Source install --id $WingetId --exact --accept-source-agreements --accept-package-agreements
            $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
            return [bool](Get-Command $CommandName -ErrorAction SilentlyContinue)
        }
    }
    return $false
}

Assert-LocalDirectory -Path $Destination

if (-not (Ensure-Command -CommandName 'git' -WingetId 'Git.Git' -Label 'Git')) {
    throw 'Instala Git for Windows y vuelve a ejecutar bootstrap.ps1.'
}
if (-not (Ensure-Command -CommandName 'python' -WingetId 'Python.Python.3.13' -Label 'Python 3.11+')) {
    throw 'Instala Python 3.11 o posterior y reinicia la terminal.'
}
& python -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else 1)'
if ($LASTEXITCODE -ne 0) {
    throw 'Se necesita Python 3.11 o posterior.'
}

$useChezmoi = $false
if ($Chezmoi) {
    $useChezmoi = $true
} elseif (-not $Standalone) {
    $modeAnswer = Read-Host 'Modo de instalacion: [1] Chezmoi (actualizaciones con chezmoi update)  [2] Standalone (solo Python, sin binarios extra) [1]'
    $useChezmoi = ($modeAnswer -eq '' -or $modeAnswer -eq '1')
}

if ($useChezmoi -and -not (Ensure-Command -CommandName 'chezmoi' -WingetId 'twpayne.chezmoi' -Label 'Chezmoi')) {
    Write-Warning 'Chezmoi no esta disponible; continuando en modo Standalone.'
    $useChezmoi = $false
}

if (-not $Clients) {
    $clientAnswer = Read-Host 'Clientes IA (claude,antigravity | all | claude | antigravity | codex) [claude,antigravity]'
    $Clients = if ($clientAnswer) { $clientAnswer.Trim() } else { 'claude,antigravity' }
}

if (Test-Path -LiteralPath (Join-Path $Destination '.git')) {
    Write-Host "[INFO] Repositorio existente en $Destination; actualizando (git pull --ff-only)..."
    $dirty = git -C $Destination status --porcelain
    if ($dirty) {
        Write-Warning 'Hay cambios locales en el repositorio; se omite git pull.'
    } else {
        git -C $Destination pull --ff-only
        if ($LASTEXITCODE -ne 0) { throw 'git pull --ff-only fallo.' }
    }
} else {
    Write-Host "[INFO] Clonando $RepoUrl en $Destination..."
    git clone --branch main $RepoUrl $Destination
    if ($LASTEXITCODE -ne 0) { throw 'git clone fallo.' }
}

$localRulesPath = Join-Path $env:USERPROFILE '.config\dotfiles\ai-rules.local.md'
if (-not (Test-Path -LiteralPath $localRulesPath)) {
    $rulesAnswer = Read-Host "¿Crear archivo opcional de reglas locales/empresa ($localRulesPath)? [s/N]"
    if ($rulesAnswer -match '^[sSyY]') {
        New-Item -ItemType Directory -Path (Split-Path -Parent $localRulesPath) -Force | Out-Null
        "# Reglas locales de este equipo (fuera de Git)`n" | Set-Content -LiteralPath $localRulesPath -Encoding UTF8
        Write-Host "[OK] Creado $localRulesPath"
    }
}

$setupScript = Join-Path $Destination 'scripts\ai-setup.ps1'
if (-not $SkipEngram -and -not (Get-Command engram -ErrorAction SilentlyContinue)) {
    $engramAnswer = Read-Host '¿Instalar engram.exe (memoria persistente MCP, SHA-256 verificado)? [S/n]'
    if ($engramAnswer -eq '' -or $engramAnswer -match '^[sSyY]') {
        & $setupScript -InstallEngram -TargetHome $env:USERPROFILE
    }
}

if ($useChezmoi) {
    $env:DOTFILES_AI_CLIENTS = $Clients
    Write-Host '[INFO] Inicializando y aplicando con Chezmoi (solo capa de IA)...'
    & chezmoi init --source $Destination --apply
    if ($LASTEXITCODE -ne 0) { throw 'chezmoi init --apply fallo.' }
} else {
    Write-Host '[INFO] Aplicando capa de IA en modo Standalone...'
    & $setupScript -Mode apply -Clients $Clients -Interactive
    if ($LASTEXITCODE -ne 0) { throw 'ai-setup.ps1 apply fallo.' }
}

Write-Host '[INFO] Verificando estado final...'
& $setupScript -Mode check -Clients $Clients
if ($LASTEXITCODE -ne 0) {
    throw "ai-setup.ps1 check fallo (codigo $LASTEXITCODE)."
}
Write-Host ''
if ($useChezmoi) {
    Write-Host '[OK] Listo. Para actualizar en el futuro ejecuta: chezmoi update'
} else {
    Write-Host ("[OK] Listo. Para actualizar en el futuro ejecuta: & '{0}' -Mode apply -Update -Interactive" -f $setupScript)
}
