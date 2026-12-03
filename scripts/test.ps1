<#
.SYNOPSIS
  Lint, type-check and test the Windows-native parts of FCS (same checks as CI).
.PARAMETER Only
  Limit to some checks: fleet_api, fake_agv, server, interfaces, robot, firmware, ui. Default: all.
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
# Pick up tools installed by winget (WinLibs g++) in this session.
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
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
if (Test-Wanted "robot") {
    # ROS-free logic of the robot Python packages (the ROS node itself is tested in the dev container).
    Invoke-Step "robot: ruff" "robot" @("-m", "ruff", "check", ".")
    Invoke-Step "robot: mypy" "robot" @("-m", "mypy")
    $env:PYTHONPATH = (@("agv_base_driver", "agv_navigation", "agv_bringup", "agv_agent", "agv_vision", "agv_route", "agv_traffic") |
        ForEach-Object { Join-Path $root "robot\$_" }) -join ";"
    foreach ($pkg in @("agv_base_driver", "agv_navigation", "agv_bringup", "agv_agent", "agv_vision", "agv_route", "agv_traffic")) {
        Invoke-Step "${pkg}: pytest" "robot/$pkg" @("-m", "pytest", "-q", "test")
    }
    # P3.7 scenario tests: agent cores on kinematic AGVs (tests/conftest.py puts the robot packages on sys.path)
    Invoke-Step "scenarios: ruff" "sim/scenarios" @("-m", "ruff", "check", "--config", "../../robot/ruff.toml", ".")
    Invoke-Step "scenarios: mypy" "sim/scenarios" @("-m", "mypy")
    Invoke-Step "scenarios: pytest" "sim/scenarios" @("-m", "pytest", "-q", "tests")
    $env:PYTHONPATH = Join-Path $root "sim\gazebo"
    Invoke-Step "agv_gazebo: ruff" "sim/gazebo" @("-m", "ruff", "check", "--config", "../../robot/ruff.toml", ".")
    Invoke-Step "agv_gazebo: pytest" "sim/gazebo" @("-m", "pytest", "-q", "test")
    Remove-Item Env:PYTHONPATH
}
if (Test-Wanted "firmware") {
    $fw = "firmware/agv_mega"
    $pio = Join-Path $root ".venv\Scripts\pio.exe"
    $clang = Join-Path $root ".venv\Scripts\clang-format.exe"
    $sources = Get-ChildItem -Path (Join-Path $root $fw) -Recurse -Include *.cpp, *.h |
        Where-Object { $_.FullName -notmatch '[\\/]\.pio[\\/]' } | ForEach-Object { $_.FullName }
    Write-Host "==> firmware: clang-format" -ForegroundColor Cyan
    & $clang --dry-run --Werror @sources
    if ($LASTEXITCODE -ne 0) { $failed.Add("firmware: clang-format") }
    foreach ($step in @(@("test", "-e", "native"), @("run", "-e", "mega"), @("run", "-e", "testbot"))) {
        Write-Host "==> firmware: pio $($step -join ' ')" -ForegroundColor Cyan
        Push-Location (Join-Path $root $fw)
        try {
            & $pio @step
            if ($LASTEXITCODE -ne 0) { $failed.Add("firmware: pio $($step -join ' ')") }
        } finally {
            Pop-Location
        }
    }
}
if (Test-Wanted "ui") {
    Push-Location (Join-Path $root "ui")
    try {
        foreach ($script in @("typecheck", "lint", "test")) {
            Write-Host "==> ui: npm run $script" -ForegroundColor Cyan
            npm run $script --silent
            if ($LASTEXITCODE -ne 0) { $failed.Add("ui: $script") }
        }
    } finally {
        Pop-Location
    }
}

if ($failed.Count -gt 0) {
    Write-Host "FAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "All checks passed." -ForegroundColor Green
