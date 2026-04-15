param(
    [string]$InputPath = "02_problem_and_context.md",
    [string]$OutputPath = "preview_quick_02_problem_and_context.html",
    [switch]$Open
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

python .\scripts\quick_render.py "$InputPath" -o "$OutputPath"

if ($Open) {
    $full = (Resolve-Path "$OutputPath").Path
    Start-Process $full
}
