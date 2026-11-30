<#
.SYNOPSIS
  Build the Windows installer: backend exe (PyInstaller) + Tauri app, one .msi that also installs the backend as the
  Windows service FCSBackend.
.DESCRIPTION
  1. PyInstaller: build\backend\dist\fcs-backend\ (one folder; deploy\common\fcs-backend.spec)
  2. Tauri: npm run tauri build with ui\src-tauri\tauri.installer.conf.json: the WiX fragment
     ui\src-tauri\wix\backend-service.wxs adds the exe and the service, the _internal folder comes in as resources.
     On the first run Tauri fetches the WiX 3.14 toolset into %LOCALAPPDATA%\tauri.
  3. The .msi is copied to build\windows\.
  Needs: .\scripts\setup.ps1 done, `pip install -e server[package]` (PyInstaller, pywin32), Node + Rust + MSVC.
.EXAMPLE
  .\deploy\windows\build.ps1             # backend + msi
  .\deploy\windows\build.ps1 -BackendOnly
#>
param([switch]$BackendOnly)
$ErrorActionPreference = "Stop"

function Invoke-Native([string]$What, [scriptblock]$Command) {
    # Windows PowerShell 5.1 turns a native tool's stderr into errors under "Stop"; judge by the exit code instead.
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { & $Command 2>&1 | ForEach-Object { "$_" } | Out-Host } finally { $ErrorActionPreference = $old }
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit $LASTEXITCODE)" }
}

$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv - run .\scripts\setup.ps1 first" }
& $py -c "import PyInstaller, win32service" 2>$null
if ($LASTEXITCODE -ne 0) { Invoke-Native "pip install" { & $py -m pip install -e "$root\server[package]" } }

Write-Host "==> backend: PyInstaller"
Push-Location (Join-Path $root "deploy\common")
try {
    Invoke-Native "PyInstaller" {
        & $py -m PyInstaller --noconfirm --log-level WARN --distpath "$root\build\backend\dist" `
            --workpath "$root\build\backend\work" fcs-backend.spec
    }
} finally { Pop-Location }
$exe = Join-Path $root "build\backend\dist\fcs-backend\fcs-backend.exe"
Invoke-Native "fcs-backend.exe --help" { & $exe --help | Out-Null }
Write-Host "    $exe"
if ($BackendOnly) { exit 0 }

Write-Host "==> app + installer: tauri build"
Push-Location (Join-Path $root "ui")
try {
    Invoke-Native "tauri build" { npm run tauri build -- --config src-tauri/tauri.installer.conf.json }
} finally { Pop-Location }
$out = New-Item -ItemType Directory -Force (Join-Path $root "build\windows")
$msi = Get-ChildItem (Join-Path $root "ui\src-tauri\target\release\bundle\msi\*.msi") | Sort-Object LastWriteTime | Select-Object -Last 1
Copy-Item $msi.FullName $out -Force
Write-Host "    $(Join-Path $out $msi.Name)"
