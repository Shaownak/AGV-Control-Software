<#
.SYNOPSIS
  Lint, type-check and test the Windows-native parts of FCS (same checks as CI).
.PARAMETER Only
  Limit to some checks: fleet_api, fake_agv, server, interfaces. Default: all.
.EXAMPLE
  .\scripts\test.ps1
  .\scripts\test.ps1 -Only fake_agv
#>
[CmdletBinding()]
param(
    [string[]]$Only = @()
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv - run .\scripts\setup.ps1 first" }

$failed = [System.Collections.Generic.List[string]]::new()

function Invoke-Step([string]$Name, [string]$Dir, [string[]]$PyArgs) {
    Write-Host "==> $Name" -ForegroundColor Cyan
    Push-Location (Join-Path $root $Dir)
    try {
        & $py @PyArgs
        if ($LASTEXITCODE -ne 0) { $failed.Add($Name) }
    } finally {
        Pop-Location
    }
}

function Test-Wanted([string]$Name) { return ($Only.Count -eq 0) -or ($Only -contains $Name) }

foreach ($pkg in @(@{ Name = "fleet_api"; Dir = "fleet_api" }, @{ Name = "fake_agv"; Dir = "sim/fake_agv" }, @{ Name = "server"; Dir = "server" })) {
    if (-not (Test-Wanted $pkg.Name)) { continue }
    Invoke-Step "$($pkg.Name): ruff" $pkg.Dir @("-m", "ruff", "check", ".")
    Invoke-Step "$($pkg.Name): ruff format" $pkg.Dir @("-m", "ruff", "format", "--check", ".")
    Invoke-Step "$($pkg.Name): mypy" $pkg.Dir @("-m", "mypy")
    Invoke-Step "$($pkg.Name): pytest" $pkg.Dir @("-m", "pytest", "-q")
}
if (Test-Wanted "interfaces") {
    Invoke-Step "agv_interfaces: syntax" "." @("scripts/check_ros_interfaces.py", "robot/agv_interfaces")
    Invoke-Step "scripts: pytest" "." @("-m", "pytest", "-q", "scripts/tests")
}

if ($failed.Count -gt 0) {
    Write-Host "FAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "All checks passed." -ForegroundColor Green
