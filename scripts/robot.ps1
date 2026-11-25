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
  pi-image - build the arm64 AGV runtime image fcs/agv-pi:jazzy (buildx + QEMU; slow) and save it to
             robot/docker/out/agv-pi.tar for copying to the Pi
.EXAMPLE
  .\scripts\robot.ps1 test
#>
[CmdletBinding()]
param(
    [ValidateSet("image", "build", "test", "shell", "clean", "sim-nav", "pi-image")]
    [string]$Action = "test"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "docker not found - install Docker Desktop (docs/dev_setup_windows.md section 2)"
}
$compose = Join-Path $root "robot/docker/compose.yaml"
# docker writes progress to stderr; with "Stop", Windows PowerShell 5.1 turns that into a terminating error.
$ErrorActionPreference = "Continue"
switch ($Action) {
    "image" { docker compose -f $compose build dev }
    "build" { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/colcon.sh build }
    "test"  { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/colcon.sh test }
    "shell" { docker compose -f $compose run --rm dev bash }
    "clean" { docker compose -f $compose down --volumes }
    "sim-nav" { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/sim_nav_check.sh }
    "pi-image" {
        $out = Join-Path $root "robot/docker/out"
        New-Item -ItemType Directory -Force $out | Out-Null
        docker buildx build --platform linux/arm64 -f (Join-Path $root "robot/docker/pi.Dockerfile") `
            -t fcs/agv-pi:jazzy --output "type=docker,dest=$(Join-Path $out 'agv-pi.tar')" $root
    }
}
exit $LASTEXITCODE
