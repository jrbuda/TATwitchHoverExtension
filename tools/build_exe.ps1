# Builds the standalone overlay app for casters.
#
#   .\tools\build_exe.ps1            -> dist\TheArchivesOverlay.exe   (single file)
#   .\tools\build_exe.ps1 -OneDir    -> dist\TheArchivesOverlay\      (folder)
#
# Single-file is what we hand to casters: one download, double-click, done.
# It unpacks itself to %TEMP% at launch, so it starts a couple of seconds slower
# and some antivirus products are suspicious of it. If a caster's machine blocks
# it, build -OneDir instead and give them the folder zipped; that never touches
# %TEMP% and starts instantly.

param(
    [switch]$OneDir
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$env:PIP_USER = "0"

Write-Host "Checking PyInstaller..." -ForegroundColor Cyan
python -m PyInstaller --version 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Installing PyInstaller..." -ForegroundColor Cyan
    python -m pip install --quiet --disable-pip-version-check pyinstaller
    if ($LASTEXITCODE -ne 0) { throw "Could not install PyInstaller." }
}

$mode = if ($OneDir) { '--onedir' } else { '--onefile' }

Write-Host "Building ($mode)..." -ForegroundColor Cyan
python -m PyInstaller --clean --noconfirm --console $mode `
    --name TheArchivesOverlay `
    --add-data "app;app" `
    bridge.py

if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

# The .spec is regenerated every time; keeping it just adds noise.
Remove-Item "$root\TheArchivesOverlay.spec" -ErrorAction SilentlyContinue
Remove-Item "$root\build" -Recurse -Force -ErrorAction SilentlyContinue

if ($OneDir) {
    $out = "$root\dist\TheArchivesOverlay"
    $exe = "$out\TheArchivesOverlay.exe"
} else {
    $exe = "$root\dist\TheArchivesOverlay.exe"
    $out = $exe
}

if (-not (Test-Path $exe)) { throw "Build reported success but $exe is missing." }

$mb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host ""
Write-Host "Built: $out  ($mb MB)" -ForegroundColor Green
Write-Host "Hand casters SETUP-FOR-CASTERS.md alongside it." -ForegroundColor Green
