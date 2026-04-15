$ErrorActionPreference = "Stop"

$ProgId = "md_viewer.markdown"

$mdValue = (reg query "HKCU\Software\Classes\.md" /ve 2>$null | Select-String -Pattern "REG_SZ")
if ($mdValue -and $mdValue.ToString().Contains($ProgId)) {
    reg delete "HKCU\Software\Classes\.md" /f | Out-Null
}

reg delete "HKCU\Software\Classes\$ProgId" /f 2>$null | Out-Null

Write-Host "Association removed (if it was linked to md_viewer)."
