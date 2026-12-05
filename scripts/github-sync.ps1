<#
.SYNOPSIS
    Sincroniza el proyecto con GitHub: commit, push y, opcionalmente, lanza el
    workflow "Daily Short" en la nube.

.DESCRIPTION
    Pensado para ejecutarse desde tu propia consola cuando el agente no tiene
    permiso para hacer commits. Hace lo mismo que haría el agente, paso a paso,
    y se detiene en el primer error explicando qué falta.

    Requisitos:
      - Git instalado (por defecto en C:\Program Files\Git\cmd\git.exe).
      - Para -Push: credenciales de GitHub. La forma más rápida es instalar el
        CLI oficial y autenticarse una vez:
            winget install --id GitHub.cli
            gh auth login
            gh auth setup-git
      - Para -Dispatch: además, gh autenticado con permiso sobre el repo.

.PARAMETER Message
    Mensaje del commit. Por defecto "chore: sincronizar proyecto".

.PARAMETER Push
    Si se indica, hace git push a origin.

.PARAMETER Dispatch
    Si se indica, ejecuta el workflow en GitHub Actions (implica -Push).

.PARAMETER SkipUpload
    Valor del input skip_upload al lanzar el workflow. Por defecto $true.

.PARAMETER Topic
    Tema opcional para el input topic del workflow.

.EXAMPLE
    .\scripts\github-sync.ps1 -Message "fix(visual): gradiente en sRGB" -Push

.EXAMPLE
    .\scripts\github-sync.ps1 -Push -Dispatch -SkipUpload $true
#>
[CmdletBinding()]
param(
    [string]$Message = "chore: sincronizar proyecto",
    [switch]$Push,
    [switch]$Dispatch,
    [bool]$SkipUpload = $true,
    [string]$Topic = "",
    [string]$Branch = "main"
)

$ErrorActionPreference = 'Stop'

$gitCandidates = @(
    "C:\Program Files\Git\cmd\git.exe",
    "C:\Program Files (x86)\Git\cmd\git.exe"
)
$git = $gitCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $git) {
    $cmd = Get-Command git -ErrorAction SilentlyContinue
    if ($cmd) { $git = $cmd.Source }
}
if (-not $git) {
    throw "No encuentro git.exe. Instala Git para Windows y vuelve a intentarlo."
}

$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
Write-Host "[sync] repo: $repo"
Write-Host "[sync] git : $git"

& $git rev-parse --is-inside-work-tree | Out-Null
if ($LASTEXITCODE -ne 0) { throw "La carpeta no es un repositorio git." }

# 1. Commit
& $git add -A
$pending = & $git status --porcelain
if (-not $pending) {
    Write-Host "[sync] sin cambios que commitear"
} else {
    & $git commit -m $Message
    if ($LASTEXITCODE -ne 0) { throw "git commit falló (código $LASTEXITCODE)" }
    Write-Host "[sync] commit creado"
}

if (-not $Push -and -not $Dispatch) {
    Write-Host "[sync] listo (sin push). Añade -Push para subir."
    return
}

# 2. Push
& $git push origin $Branch
if ($LASTEXITCODE -ne 0) {
    throw @"
git push falló. Normalmente es autenticación:
  winget install --id GitHub.cli
  gh auth login
  gh auth setup-git
y repite el comando.
"@
}
Write-Host "[sync] push completado a origin/$Branch"

if (-not $Dispatch) { return }

# 3. Workflow en GitHub Actions
$gh = Get-Command gh -ErrorAction SilentlyContinue
if (-not $gh) {
    throw "Falta el CLI de GitHub para lanzar el workflow: winget install --id GitHub.cli"
}

$arguments = @('workflow', 'run', 'daily-short.yml', '--ref', $Branch, '-F', "skip_upload=$($SkipUpload.ToString().ToLower())")
if ($Topic) { $arguments += @('-f', "topic=$Topic") }
& $gh.Source @arguments
if ($LASTEXITCODE -ne 0) { throw "gh workflow run falló (código $LASTEXITCODE)" }
Write-Host "[sync] workflow lanzado. Sigue el estado con: gh run watch"
