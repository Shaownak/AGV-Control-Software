#!/usr/bin/env bash
# One-command install of the test bot (docs/testbot.md) on a Raspberry Pi 5 with 64-bit Pi OS.
# Run it from the bundle folder made by scripts/pi-bundle.ps1 (setup.sh, pi.compose.yaml, agv-pi.tar and
# base_driver.yaml next to this script):
#
#   sudo ./install-testbot.sh                      # AGV id 1
#   sudo ./install-testbot.sh --agv-id 2 --pc-ntp 192.168.1.10
#   sudo ./install-testbot.sh --dry-run            # show what would happen, change nothing
#
# Plug the Arduino Mega (testbot firmware) and the USB webcam in first. Any other option is passed to setup.sh.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
AGV_ID=1 DRY=0 PASS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --agv-id) AGV_ID="$2"; shift 2 ;;
    --dry-run) DRY=1; PASS+=("$1"); shift ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) PASS+=("$1"); shift ;;
  esac
done

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
for f in setup.sh pi.compose.yaml agv-pi.tar base_driver.yaml 99-fcs-agv.rules; do
  [ -f "$here/$f" ] || die "$f is missing next to this script (copy the whole bundle folder)"
done
if [ "$DRY" = 0 ]; then
  [ "$(id -u)" = 0 ] || die "run with sudo"
  [ "$(uname -m)" = aarch64 ] || die "needs 64-bit Pi OS (aarch64), found $(uname -m): reflash with the 64-bit image"
  [ -e /dev/ttyACM0 ] || [ -e /dev/ttyUSB0 ] || [ -e /dev/agv_mega ] \
    || printf 'WARNING: no Arduino found on USB; plug it in, or run this again later\n' >&2
  [ -e /dev/video0 ] || printf 'WARNING: no webcam found (/dev/video0); plug it in, or run this again later\n' >&2
fi

# The robot's measurements: installed once, then kept (edit /var/lib/fcs/config/base_driver.yaml).
CFG=/var/lib/fcs/config/base_driver.yaml
if [ -f "$CFG" ]; then
  echo "==> keeping your $CFG"
elif [ "$DRY" = 1 ]; then
  echo "   + install $here/base_driver.yaml -> $CFG"
else
  install -d -m 0755 /var/lib/fcs/config
  install -m 0644 "$here/base_driver.yaml" "$CFG"
  echo "==> installed $CFG (set track_m, wheel_diameter_m, pwm_full_duty_rpm for your bot)"
fi

bash "$here/setup.sh" --agv-id "$AGV_ID" --robot-type testbot --image-tar "$here/agv-pi.tar" "${PASS[@]}"

cat <<EOF

Test bot installed. Next:
  1. sudo reboot   (needed after the first install)
  2. check:        docker compose -f /opt/fcs/pi.compose.yaml logs -f
  3. measurements: sudo nano $CFG
                   then: docker compose -f /opt/fcs/pi.compose.yaml restart
  4. on the PC:    \$env:FCS_ZENOH_CONNECT="tcp/$(hostname -I 2>/dev/null | awk '{print $1}'):7447"; .\\start.bat none desktop
EOF
