<#
.SYNOPSIS
  Build, test or open a shell in the ROS 2 Jazzy dev container (Docker Desktop required).
.PARAMETER Action
  image  - build the dev image
  build  - colcon build
  test   - colcon build + colcon test + results
  shell  - interactive bash in the container
  clean  - delete the build/install/log volumes
  sim-nav  - headless navigation check: mock hardware + simulated LiDAR + SLAM + Nav2, drives goals
             (robot/docker/sim_nav_check.sh; logs in robot/docker/out/)
  sim-agent - end-to-end agent check: full sim stack + agv_agent driven over the fleet API
             (robot/docker/agent_e2e.sh / agent_e2e.py; logs in robot/docker/out/)
  sim-serve - serve one simulated AGV (full stack + agent) to the Windows backend on tcp/127.0.0.1:7448;
             then: $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448"; .\scripts\backend.ps1
  pi-image - build the arm64 AGV runtime image fcs/agv-pi:jazzy (buildx + QEMU; slow) and save it to
             robot/docker/out/agv-pi.tar for copying to the Pi
.PARAMETER Gazebo
  With sim-agent / sim-serve: simulate the AGV in Gazebo Harmonic (physics, steering and wheel joints,
  GPU LiDAR; package sim/gazebo) instead of the fast 2D simulator.
.EXAMPLE
  .\scripts\robot.ps1 test
  .\scripts\robot.ps1 sim-agent -Gazebo
#>
[CmdletBinding()]
param(
    [ValidateSet("image", "build", "test", "shell", "clean", "sim-nav", "sim-agent", "sim-serve", "pi-image")]
    [string]$Action = "test",
    [switch]$Gazebo
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "docker not found - install Docker Desktop (docs/dev_setup_windows.md section 2)"
}
$compose = Join-Path $root "robot/docker/compose.yaml"
$simMode = if ($Gazebo) { "gazebo" } else { "2d" }
# docker writes progress to stderr; with "Stop", Windows PowerShell 5.1 turns that into a terminating error.
$ErrorActionPreference = "Continue"
switch ($Action) {
    "image" { docker compose -f $compose build dev }
    "build" { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/colcon.sh build }
    "test"  { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/colcon.sh test }
    "shell" { docker compose -f $compose run --rm dev bash }
    "clean" { docker compose -f $compose down --volumes }
    "sim-nav" { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/sim_nav_check.sh }
    "sim-agent" {
        docker compose -f $compose run --rm -e "SIM_MODE=$simMode" dev bash /ws/src/robot/docker/agent_e2e.sh
    }
    "sim-serve" {
        docker compose -f $compose run --rm --name fcs-sim-serve -p 7448:7448 -e "SIM_MODE=$simMode" dev `
            bash /ws/src/robot/docker/sim_serve.sh
    }
    "pi-image" {
        $out = Join-Path $root "robot/docker/out"
        New-Item -ItemType Directory -Force $out | Out-Null
        docker buildx build --platform linux/arm64 -f (Join-Path $root "robot/docker/pi.Dockerfile") `
            -t fcs/agv-pi:jazzy --output "type=docker,dest=$(Join-Path $out 'agv-pi.tar')" $root
    }
}
exit $LASTEXITCODE
