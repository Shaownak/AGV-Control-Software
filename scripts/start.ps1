<#
.SYNOPSIS
  Start the whole Fleet Control Station on this PC: simulated AGVs, backend and the UI (one window each).
.DESCRIPTION
  Used by start.bat in the repository root (double-click). Parts that are already running are reused.
  Stop everything with stop.bat (or close the windows).
.PARAMETER Sim
  fake   - fake_agv: simulated AGVs in pure Python (default, starts in seconds)
  docker - one AGV running the real robot software (ROS 2, Nav2, agent) in Docker (needs Docker Desktop)
  gazebo - the same robot software on a physics-simulated AGV in Gazebo Harmonic (Docker; slower start)
  none   - no simulator (real AGVs on the network)
.PARAMETER Ui
  desktop - the Tauri desktop app (default; the first build takes several minutes)
  browser - the same UI in the default browser at http://127.0.0.1:1420
.PARAMETER Count
  Number of simulated AGVs. 0 (default) = 5 for fake, 1 for docker and gazebo. docker allows 1-5 (each runs the
  full robot stack; they share one map of the hall); gazebo is always 1.
.EXAMPLE
  .\start.bat                     # fake AGVs + backend + desktop app
  .\start.bat browser             # ... UI in the browser
  .\start.bat docker browser      # real robot stack in Docker + backend + browser UI
  .\start.bat docker 3            # three AGVs with the real robot stack on one map
#>
[CmdletBinding()]
param(
    [ValidateSet("fake", "docker", "gazebo", "none")]
    [string]$Sim = "fake",
    [ValidateSet("desktop", "browser")]
    [string]$Ui = "desktop",
    [ValidateRange(0, 20)]
    [int]$Count = 0
)
if ($Count -eq 0) { $Count = if ($Sim -eq "fake") { 5 } else { 1 } }
if ($Sim -eq "gazebo") { $Count = 1 }
if ($Sim -eq "docker" -and $Count -gt 5) { $Count = 5 }
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
$py = Join-Path $root ".venv\Scripts\python.exe"
$runDir = Join-Path $root ".run"
$pidFile = Join-Path $runDir "pids.txt"
New-Item -ItemType Directory -Force $runDir | Out-Null

$BackendPort = 8470
$UiPort = 1420
$FakeAgvPort = 7447     # fake_agv listens here; the backend connects to it by default
$DockerAgvPort = 7448   # robot.ps1 sim-serve publishes the agent's fleet API here

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }

function Stop-Start([string]$Reason) {
    Write-Host ""
    Write-Host "Cannot start: $Reason" -ForegroundColor Red
    exit 1
}

function Test-Port([int]$Port) {
    return $null -ne (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Wait-Until([scriptblock]$Condition, [int]$TimeoutS, [string]$What) {
    $deadline = (Get-Date).AddSeconds($TimeoutS)
    while ((Get-Date) -lt $deadline) {
        if (& $Condition) { return $true }
        Start-Sleep -Milliseconds 500
    }
    Write-Host "    $What did not come up within $TimeoutS s - check its window." -ForegroundColor Yellow
    return $false
}

function Start-Window([string]$Title, [string]$Command) {
    # A new PowerShell window that stays open, so errors stay visible. Its PID is recorded for stop.bat.
    $full = "`$host.UI.RawUI.WindowTitle = 'FCS - $Title'; Set-Location '$root'; $Command"
    $p = Start-Process powershell -PassThru -WorkingDirectory $root `
        -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-NoExit", "-Command", $full)
    Add-Content -Path $pidFile -Value "$($p.Id) $Title"
    Write-Host "    started '$Title' (window pid $($p.Id))"
}

Write-Host ""
Write-Host "Fleet Control Station - starting (simulator: $Sim, UI: $Ui)" -ForegroundColor Green
Write-Host ""

# ---------------------------------------------------------------- prerequisites
Write-Step "Checking prerequisites"
if (-not (Test-Path $py)) {
    Write-Host "    No Python environment yet - running scripts\setup.ps1 (one time, a few minutes)"
    & (Join-Path $PSScriptRoot "setup.ps1")
    if (-not (Test-Path $py)) { Stop-Start "setup.ps1 did not create .venv - see the messages above" }
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Stop-Start "npm not found - install Node.js LTS (docs/dev_setup_windows.md)"
}
if (-not (Test-Path (Join-Path $root "ui\node_modules"))) {
    Write-Host "    Installing UI packages (one time)"
    Push-Location (Join-Path $root "ui")
    try { npm ci --silent; if ($LASTEXITCODE -ne 0) { throw "npm ci failed" } } finally { Pop-Location }
}
if ($Ui -eq "desktop" -and -not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    Write-Host "    Rust (cargo) not found - the desktop app needs it. Using the browser UI instead." -ForegroundColor Yellow
    $Ui = "browser"
}
if ($Sim -in "docker", "gazebo") {
    $dockerOk = $false
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        $ErrorActionPreference = "Continue"
        docker info *> $null
        $dockerOk = $LASTEXITCODE -eq 0
        $ErrorActionPreference = "Stop"
    }
    if (-not $dockerOk) { Stop-Start "Docker Desktop is not running - start it and try again (or use the fake simulator)" }
}

# A running backend talks to the simulator it was started for: never mix (e.g. Gazebo AGV + fake_agv backend).
$backendSimFile = Join-Path $runDir "backend_sim.txt"
$backendNote = "started outside start.bat"
if (Test-Port $BackendPort) {
    $running = if (Test-Path $backendSimFile) { (Get-Content $backendSimFile -TotalCount 1).Trim() } else { "" }
    if ($running -and $running -ne $Sim) {
        Stop-Start "A backend for the '$running' simulator is already running. Run stop.bat first, or start with '$running'."
    }
    if ($running) { $backendNote = "for '$running'" }
    elseif ($Sim -ne "fake") {
        Stop-Start "A backend started outside start.bat is running on port $BackendPort; stop it before using '$Sim'."
    }
}

# ---------------------------------------------------------------- simulator
$zenohConnect = $null
switch ($Sim) {
    "fake" {
        Write-Step "Simulated AGVs (fake_agv, $Count AGVs)"
        if (Test-Port $FakeAgvPort) { Write-Host "    already running on port $FakeAgvPort" }
        else { Start-Window "simulated AGVs" "& '.\scripts\sim.ps1' --count $Count --auto-start" }
        $zenohConnect = "tcp/127.0.0.1:$FakeAgvPort"
    }
    { $_ -in "docker", "gazebo" } {
        $label = if ($Sim -eq "gazebo") { "in Gazebo" } else { "2D simulation" }
        $gz = if ($Sim -eq "gazebo") { " -Gazebo" } else { "" }
        Write-Step "Simulated AGVs with the real robot software (Docker, $label, $Count AGV(s))"
        if (Test-Port $DockerAgvPort) { Write-Host "    already running on port $DockerAgvPort" }
        else { Start-Window "robot stack (Docker)" "& '.\scripts\robot.ps1' sim-serve$gz -Count $Count" }
        # AGV i publishes its fleet API on port 7447+i
        $zenohConnect = (1..$Count | ForEach-Object { "tcp/127.0.0.1:$($DockerAgvPort - 1 + $_)" }) -join ","
    }
    "none" { Write-Step "No simulator: the backend looks for real AGVs (server config)" }
}

# ---------------------------------------------------------------- backend
Write-Step "Backend (http://127.0.0.1:$BackendPort)"
if (Test-Port $BackendPort) {
    Write-Host "    already running ($backendNote) - reusing it"
} else {
    $envCmd = if ($zenohConnect) { "`$env:FCS_ZENOH_CONNECT = '$zenohConnect'; " } else { "" }
    Start-Window "backend" "$envCmd& '.\scripts\backend.ps1'"
    Set-Content -Path $backendSimFile -Value $Sim -Encoding ascii
    $ready = Wait-Until {
        try { (Invoke-WebRequest "http://127.0.0.1:$BackendPort/api/v1/openapi.json" -UseBasicParsing -TimeoutSec 2).StatusCode -eq 200 }
        catch { $false }
    } 90 "the backend"
    if ($ready) { Write-Host "    backend is up" }
}

# ---------------------------------------------------------------- UI
if ($Ui -eq "browser") {
    Write-Step "UI in the browser (http://127.0.0.1:$UiPort)"
    if (-not (Test-Port $UiPort)) {
        Start-Window "UI (browser)" "Set-Location ui; npm run dev"
        $null = Wait-Until { Test-Port $UiPort } 60 "the UI dev server"
    }
    Start-Process "http://127.0.0.1:$UiPort"
} else {
    Write-Step "Desktop app (Tauri) - the first start compiles the app and takes several minutes"
    if (Test-Port $UiPort) {
        Write-Host "    a UI dev server is already running on port $UiPort - open http://127.0.0.1:$UiPort or stop it first"
    } else {
        Start-Window "desktop app" "Set-Location ui; npm run tauri dev"
    }
}

# ---------------------------------------------------------------- summary
$pwFile = Join-Path $root "server\data\initial_admin_password.txt"
Write-Host ""
Write-Host "Fleet Control Station is starting." -ForegroundColor Green
Write-Host "  Login: user 'admin'."
if (Test-Path $pwFile) {
    Write-Host "  First login password: in server\data\initial_admin_password.txt (change it, then delete the file)."
}
if ($Sim -in "docker", "gazebo") {
    Write-Host "  The Docker AGV boots in about a minute; it has no map yet: use Map Studio > Start mapping."
}
Write-Host "  API docs: http://127.0.0.1:$BackendPort/api/v1/docs"
Write-Host "  Stop everything: stop.bat"
Write-Host ""
