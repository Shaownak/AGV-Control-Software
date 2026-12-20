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
  sim-testbot - test bot profile check: robot_type:=testbot on mock hardware, skid drive by teleop
             (robot/docker/testbot_check.sh, docs/testbot.md)
  sim-testbot-auto - test bot with self-driving: auto mapping of a furnished flat, goal, route, stops (about 12 min,
             robot/docker/testbot_auto_check.sh, docs/testbot.md section 9)
  sim-agent - end-to-end agent check: full sim stack + agv_agent driven over the fleet API
             (robot/docker/agent_e2e.sh / agent_e2e.py; logs in robot/docker/out/)
  sim-serve - serve one simulated AGV (full stack + agent) to the Windows backend on tcp/127.0.0.1:7448;
             then: $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448"; .\scripts\backend.ps1
  pi-image - build the arm64 AGV runtime image fcs/agv-pi:jazzy (buildx + QEMU; slow) and save it to
             robot/docker/out/agv-pi.tar for copying to the Pi
.PARAMETER Gazebo
  With sim-agent / sim-serve: simulate the AGV in Gazebo Harmonic (physics, steering and wheel joints,
  GPU LiDAR; package sim/gazebo) instead of the fast 2D simulator.
.PARAMETER Count
  With sim-serve (2D simulator): number of AGVs, 1-5. AGV i publishes its fleet API on 127.0.0.1:(7447+i); with
  more than one they all start localized on one shared map of the hall.
.PARAMETER StartPose
  With sim-serve and one AGV: start pose "x,y,yaw" in the hall (default: the world's 3,3,0).
.PARAMETER SimArgs
  With sim-serve: extra launch arguments, e.g. simulated sensor errors for the calibration wizards
  "sim_encoder_scale:=1.05 sim_gyro_bias_rad_s:=0.01 sim_lidar_yaw_error_rad:=0.035".
.EXAMPLE
  .\scripts\robot.ps1 test
  .\scripts\robot.ps1 sim-agent -Gazebo
  .\scripts\robot.ps1 sim-serve -Count 3
#>
[CmdletBinding()]
param(
    [ValidateSet("image", "build", "test", "shell", "clean", "sim-nav", "sim-testbot", "sim-testbot-auto", "sim-agent", "sim-serve", "pi-image")]
    [string]$Action = "test",
    [switch]$Gazebo,
    [ValidateRange(1, 5)]
    [int]$Count = 1,
    [ValidateRange(1, 100)]
    [int]$Battery = 80,  # sim-serve: start charge of the simulated batteries (%)
    [string]$StartPose = "",  # sim-serve, one AGV: start pose "x,y,yaw" in the hall
    [string]$SimArgs = ""  # sim-serve: extra launch args, e.g. "sim_encoder_scale:=1.05 sim_gyro_bias_rad_s:=0.01"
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
    "sim-testbot-auto" { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/testbot_auto_check.sh }
    "sim-testbot" { docker compose -f $compose run --rm dev bash /ws/src/robot/docker/testbot_check.sh }
    "sim-agent" {
        docker compose -f $compose run --rm -e "SIM_MODE=$simMode" dev bash /ws/src/robot/docker/agent_e2e.sh
    }
    "sim-serve" {
        $n = if ($Gazebo) { 1 } else { $Count }
        $ports = @(1..$n | ForEach-Object { "-p"; "$(7447 + $_):$(7447 + $_)" })
        # MediaMTX video (WHEP on 8889, WebRTC media on 8189/udp); the container IP is not reachable from Windows,
        # so the WebRTC candidate is 127.0.0.1 (published ports)
        $ports += @("-p", "8889:8889", "-p", "8189:8189/udp", "-e", "MTX_WEBRTCADDITIONALHOSTS=127.0.0.1")
        docker compose -f $compose run --rm --name fcs-sim-serve @ports -e "SIM_MODE=$simMode" -e "AGV_COUNT=$n" `
            -e "SIM_BATTERY_PCT=$Battery" -e "START_POSE=$StartPose" -e "SIM_ARGS=$SimArgs" `
            dev bash /ws/src/robot/docker/sim_serve.sh
    }
    "pi-image" {
        $out = Join-Path $root "robot/docker/out"
        New-Item -ItemType Directory -Force $out | Out-Null
        docker buildx build --platform linux/arm64 -f (Join-Path $root "robot/docker/pi.Dockerfile") `
            -t fcs/agv-pi:jazzy --output "type=docker,dest=$(Join-Path $out 'agv-pi.tar')" $root
    }
}
exit $LASTEXITCODE
