<#
.SYNOPSIS
  Start fake_agv (simulated AGVs on the fleet API). Extra arguments are passed through.
.EXAMPLE
  .\scripts\sim.ps1                       # 5 AGVs running their demo missions
  .\scripts\sim.ps1 --count 3 --fault 2:estop@20
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv - run .\scripts\setup.ps1 first" }
$simArgs = if ($args.Count -gt 0) { $args } else { @("--count", "5", "--auto-start") }
& $py -m fake_agv @simArgs
exit $LASTEXITCODE
