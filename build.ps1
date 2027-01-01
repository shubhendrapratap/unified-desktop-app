$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$dlls = Get-ChildItem -Path $PSScriptRoot -Filter "*.dll"
$addDataArgs = @()
foreach ($dll in $dlls) {
    $addDataArgs += "--add-data"
    $addDataArgs += "$($dll.FullName);."
}
$pmExe = Join-Path $PSScriptRoot "PresentMon64.exe"
if (Test-Path $pmExe) {
    $addDataArgs += "--add-data"
    $addDataArgs += "$pmExe;."
}

$excludes = @(
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel",
    "PySide6.QtWebSockets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.Qt3DCore",
    "PySide6.Qt3DRender",
    "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic",
    "PySide6.Qt3DExtras",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtPositioning",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtSql",
    "PySide6.QtDesigner",
    "PySide6.QtTest",
    "PySide6.QtHelp",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization"
)
$excludeArgs = @()
foreach ($mod in $excludes) {
    $excludeArgs += "--exclude-module"
    $excludeArgs += $mod
}

Write-Host "Building WinTools.exe (embedded UAC requireAdministrator manifest)..."
python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --noconsole `
    --uac-admin `
    --name "WinTools" `
    --hidden-import clr `
    --hidden-import clr_loader `
    --hidden-import pynvml `
    --collect-all clr_loader `
    @excludeArgs `
    @addDataArgs `
    app.py

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

Write-Host "Done! Output: $PSScriptRoot\dist\WinTools.exe"
