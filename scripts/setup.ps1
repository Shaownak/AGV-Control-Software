<#
.SYNOPSIS
  One-time / repeatable developer setup for the Windows-native parts of FCS.
.DESCRIPTION
  Creates the repo-root virtual environment (.venv) and installs fleet_api and fake_agv
  in editable mode with their dev tools. Later phases add the backend and the UI here.
.EXAMPLE
  .\scripts\setup.ps1
#>
[CmdletBinding()]
param(
    [string]$Python = "python"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# Pick up tools installed by winget in this session.
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')

$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    Write-Host "Creating .venv with $Python"
    & $Python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed (is Python 3.12 installed?)" }
}

& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install --quiet -e "fleet_api[dev,zenoh]" -e "sim/fake_agv[dev]" -e "server[dev]" platformio "clang-format==19.1.7" numpy pyserial types-PyYAML  # last three: robot Python checks
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if (Get-Command npm -ErrorAction SilentlyContinue) {
    Write-Host "Installing UI dependencies (npm ci)"
    npm --prefix ui ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed" }
}

foreach ($tool in @("g++", "node", "cargo", "docker")) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
        Write-Warning "$tool not found - see docs/dev_setup_windows.md (g++: firmware tests; node/cargo: UI + Tauri; docker: robot)"
    }
}
Write-Host "Setup complete. Run .\scripts\test.ps1"
