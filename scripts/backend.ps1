<#
.SYNOPSIS
  Start the FCS backend (FastAPI on http://127.0.0.1:8470). Extra arguments are passed through.
.DESCRIPTION
  Uses server/fcs_server.toml if present (copy server/config/fcs_server.example.toml), data in server/data.
  On first start the admin password is written to server/data/initial_admin_password.txt.
.EXAMPLE
  .\scripts\sim.ps1        # in one terminal: simulated AGVs
  .\scripts\backend.ps1    # in another: backend, API docs at http://127.0.0.1:8470/api/v1/docs
#>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No .venv - run .\scripts\setup.ps1 first" }
Push-Location (Join-Path $root "server")
try {
    & $py -m fcs_server @args
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
