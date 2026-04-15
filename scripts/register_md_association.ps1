param(
    [Parameter(Mandatory = $false)]
    [string]$ExePath
)

$ErrorActionPreference = "Stop"

if ([string]::IsNullOrWhiteSpace($ExePath)) {
    $defaultPath = Join-Path (Join-Path $PSScriptRoot "..\dist\md_viewer") "md_viewer.exe"
    $defaultPath = (Resolve-Path $defaultPath -ErrorAction SilentlyContinue)

    if ($null -ne $defaultPath) {
        $ExePath = $defaultPath.Path
    }
}

if ([string]::IsNullOrWhiteSpace($ExePath) -or -not (Test-Path $ExePath)) {
    throw "Pass a valid path to md_viewer.exe via -ExePath"
}

$ProgId = "md_viewer.markdown"
$OpenCommand = '"' + $ExePath + '" "%1"'

reg add "HKCU\Software\Classes\.md" /ve /d "$ProgId" /f | Out-Null
reg add "HKCU\Software\Classes\$ProgId" /ve /d "Markdown file" /f | Out-Null
reg add "HKCU\Software\Classes\$ProgId\DefaultIcon" /ve /d ('"' + $ExePath + '",0') /f | Out-Null
reg add "HKCU\Software\Classes\$ProgId\shell\open\command" /ve /d $OpenCommand /f | Out-Null

Write-Host "Association created for .md"
Write-Host "Command: $OpenCommand"
Write-Host "If Explorer does not refresh immediately, sign out/in or restart Explorer."
