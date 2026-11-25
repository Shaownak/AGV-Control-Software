<#
.SYNOPSIS
  Stop everything start.ps1 / start.bat started (its windows and their child processes, and the Docker AGV).
#>
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root ".run\pids.txt"

if (Test-Path $pidFile) {
    foreach ($line in Get-Content $pidFile) {
        $parts = $line -split " ", 2
        if ($parts.Count -lt 1 -or -not ($parts[0] -match '^\d+$')) { continue }
        $procId = [int]$parts[0]
        $title = if ($parts.Count -gt 1) { $parts[1] } else { "" }
        if (Get-Process -Id $procId -ErrorAction SilentlyContinue) {
            # /T: the whole tree (python, node, cargo, docker CLI) started from that window
            taskkill /PID $procId /T /F *> $null
            Write-Host "stopped $title (pid $procId)"
        }
    }
    Remove-Item $pidFile -Force
    Remove-Item (Join-Path $root ".run\backend_sim.txt") -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "Nothing recorded by start.bat (already stopped?)."
}

# The Docker AGV container keeps running when its window is killed.
if (Get-Command docker -ErrorAction SilentlyContinue) {
    $ids = docker ps -q --filter "name=fcs-sim-serve" 2>$null
    if ($ids) {
        docker rm -f fcs-sim-serve *> $null
        Write-Host "stopped the Docker AGV"
    }
}
Write-Host "Done."
