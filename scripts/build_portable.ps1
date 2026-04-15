param(
    [switch]$Clean = $true
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "[1/4] Installing dependencies..."
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

if ($Clean) {
    Write-Host "[2/4] Cleaning previous build folders..."
    if (Test-Path "$Root\build") { Remove-Item "$Root\build" -Recurse -Force }
    if (Test-Path "$Root\dist") { Remove-Item "$Root\dist" -Recurse -Force }
}

Write-Host "[3/4] Building portable EXE (onedir)..."
python -m PyInstaller `
    --noconfirm `
    --windowed `
    --onedir `
    --name md_viewer `
    --collect-all latex2mathml `
    --hidden-import latex2mathml.converter `
    --add-data "assets;assets" `
    main.py

Write-Host "[4/4] Done. Portable build is ready:"
Write-Host "    $Root\dist\md_viewer\md_viewer.exe"
