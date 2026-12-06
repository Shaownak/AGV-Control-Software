<#
.SYNOPSIS
  Collect everything a Raspberry Pi needs into one folder to copy to the Pi (USB stick or scp).
.DESCRIPTION
  build\pi-bundle-<type>\ gets: setup.sh, backup.sh, restore.sh, the udev rules, network profile examples,
  pi.compose.yaml, agv-pi.tar (from robot\docker\out, made by `robot.ps1 pi-image`) and, for the test bot,
  install-testbot.sh + base_driver.yaml + INSTALL.txt. Shell scripts are written with LF line endings.
.PARAMETER RobotType
  testbot (default; docs/testbot.md) or agv (deploy/README.md).
.EXAMPLE
  .\scripts\robot.ps1 pi-image; .\scripts\pi-bundle.ps1
#>
param(
    [ValidateSet("testbot", "agv")]
    [string]$RobotType = "testbot"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$tar = Join-Path $root "robot\docker\out\agv-pi.tar"
if (-not (Test-Path $tar)) { throw "robot\docker\out\agv-pi.tar not found: run .\scripts\robot.ps1 pi-image first" }
$out = Join-Path $root "build\pi-bundle-$RobotType"
New-Item -ItemType Directory -Force $out, (Join-Path $out "network") | Out-Null

function Copy-Lf([string]$Src, [string]$Dst) {
    # The Pi runs these with bash: CRLF from a Windows checkout would break them.
    $text = [IO.File]::ReadAllText((Join-Path $root $Src)) -replace "`r`n", "`n"
    [IO.File]::WriteAllText((Join-Path $out $Dst), $text, (New-Object Text.UTF8Encoding $false))
}

$files = @{
    "deploy\pi\setup.sh" = "setup.sh"; "deploy\pi\backup.sh" = "backup.sh"; "deploy\pi\restore.sh" = "restore.sh"
    "deploy\pi\99-fcs-agv.rules" = "99-fcs-agv.rules"; "robot\docker\pi.compose.yaml" = "pi.compose.yaml"
    "deploy\pi\network\README.md" = "network\README.md"
    "deploy\pi\network\agv-wifi.nmconnection.example" = "network\agv-wifi.nmconnection.example"
    "deploy\pi\network\agv-wired.nmconnection.example" = "network\agv-wired.nmconnection.example"
}
if ($RobotType -eq "testbot") {
    $files["deploy\pi\install-testbot.sh"] = "install-testbot.sh"
    $files["robot\agv_base_driver\config\base_driver_testbot.yaml"] = "base_driver.yaml"
}
foreach ($src in $files.Keys) { Copy-Lf $src $files[$src] }

$dst = Join-Path $out "agv-pi.tar"
if (-not (Test-Path $dst) -or (Get-Item $dst).LastWriteTime -ne (Get-Item $tar).LastWriteTime) {
    Write-Host "copying agv-pi.tar ($([math]::Round((Get-Item $tar).Length / 1MB)) MB)..."
    Copy-Item $tar $dst -Force
}

if ($RobotType -eq "testbot") {
    $install = @"
FCS test bot - install on the Raspberry Pi 5 (64-bit Pi OS). Full guide: docs/testbot.md

1. Flash the Arduino Mega with the testbot firmware (on the PC):
     cd firmware\agv_mega; ..\..\.venv\Scripts\pio.exe run -e testbot -t upload
2. Plug the Mega and the USB webcam into the Pi.
3. Copy this whole folder to the Pi, e.g.:  scp -r pi-bundle-testbot <user>@<pi-ip>:~/
4. On the Pi:
     cd ~/pi-bundle-testbot
     sudo bash install-testbot.sh            (add --dry-run first to only see the plan)
     sudo reboot
5. Set your bot's measurements, then restart the stack:
     sudo nano /var/lib/fcs/config/base_driver.yaml
     docker compose -f /opt/fcs/pi.compose.yaml restart
6. On the PC:
     `$env:FCS_ZENOH_CONNECT="tcp/<pi-ip>:7447"; .\start.bat none desktop
"@
    [IO.File]::WriteAllText((Join-Path $out "INSTALL.txt"), ($install -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
}
Write-Host "bundle ready: $out"
Get-ChildItem $out -Recurse -File | ForEach-Object { "  {0,-45} {1,8:N0} KB" -f $_.FullName.Substring($out.Length + 1), ($_.Length / 1KB) }
