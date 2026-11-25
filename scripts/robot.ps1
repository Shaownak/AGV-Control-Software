<#
.SYNOPSIS
  Build, test or open a shell in the ROS 2 Jazzy dev container (Docker Desktop required).
.PARAMETER Action
  image  - build the dev image
  build  - colcon build
  test   - colcon build + colcon test + results
  shell  - interactive bash in the container
  clean  - delete the build/install/log volumes
.EXAMPLE
  .\scripts\robot.ps1 test
#>
[CmdletBinding()]
param(
    [ValidateSet("image", "build", "test", "shell", "clean")]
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
}
exit $LASTEXITCODE
