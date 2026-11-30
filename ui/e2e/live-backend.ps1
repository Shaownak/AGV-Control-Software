<#
.SYNOPSIS
  Backend for the UI's live checks: a throwaway database in .run/ui-live-data with the test admin from
  ui/e2e/live.fixture.json, so live UI checks never touch server/data. Pair with fake_agv (10 AGVs) and seed it with
  ui/e2e/seed_live.py once it is up.
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$py = Join-Path $root ".venv\Scripts\python.exe"
$fixture = Get-Content (Join-Path $PSScriptRoot "live.fixture.json") -Raw | ConvertFrom-Json
$env:FCS_DATA_DIR = Join-Path $root ".run\ui-live-data"
$env:FCS_INITIAL_ADMIN_PASSWORD = $fixture.password
Push-Location (Join-Path $root "server")
try {
    & $py -m fcs_server @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
