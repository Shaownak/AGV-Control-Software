#!/usr/bin/env bash
# FCS AGV setup for a Raspberry Pi 5 (P4.3). Idempotent: run it again after changes.
#
#   sudo ./setup.sh --agv-id 3 --image-tar agv-pi.tar [options]
#
# Steps: checks (64-bit Raspberry Pi OS bookworm or Ubuntu 24.04, arm64) -> packages (Docker CE from Docker's apt
# repository, chrony) -> user groups -> udev rules (/dev/agv_mega, /dev/agv_lidar, /dev/agv_rs485) -> boot config
# (PCIe gen 3 for the Hailo-8, hardware watchdog) -> HailoRT (from your .deb files) -> NTP from the PC -> network
# profiles -> /var/lib/fcs data, /opt/fcs compose + .env -> AGV image -> start (restarts by itself at boot).
#
# Options:
#   --agv-id N               fleet id 1..999 (required)
#   --image-tar FILE         image saved by `scripts/robot.ps1 pi-image` (docker load), or
#   --image NAME             image to pull (default fcs/agv-pi:jazzy, used as is when already present)
#   --nav-mode MODE          localization (default) | slam | odom_only
#   --robot-type TYPE        agv (default) | testbot (skid-steer test bot, docs/testbot.md)
#   --lidar true|false       test bot only: RPLIDAR fitted (default: true when /dev/agv_lidar is connected now)
#   --lidar-baud N           256000 (default, A2M12) | 115200 (A2M8)
#   --pc-ntp HOST            time source (the PC); AGV journals and logs carry the AGV clock
#   --hailort-deb FILE       HailoRT runtime .deb (Hailo developer zone, login needed); repeat for the PCIe driver
#   --nm-profile FILE        NetworkManager profile (deploy/pi/network/*.nmconnection); repeatable
#   --dry-run                print what would be done, change nothing (also works off the Pi)
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
AGV_ID="" IMAGE_TAR="" IMAGE="fcs/agv-pi:jazzy" NAV_MODE="localization" ROBOT_TYPE="agv" PC_NTP="" DRY=0
LIDAR="" LIDAR_BAUD=256000
HAILO_DEBS=() NM_PROFILES=()
DATA=/var/lib/fcs OPT=/opt/fcs
BOOT_CONFIG=/boot/firmware/config.txt
REBOOT_NEEDED=0
DEVICES=(/dev/agv_mega /dev/agv_rs485 /dev/agv_lidar /dev/video0 /dev/video2 /dev/hailo0)

usage() { sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }
say() { printf '==> %s\n' "$*"; }
warn() { printf 'WARNING: %s\n' "$*" >&2; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
run() { if [ "$DRY" = 1 ]; then printf '   + %s\n' "$*"; else "$@"; fi; }
# write_file PATH MODE <<< content: only rewritten when the content changed
write_file() {
  local path="$1" mode="$2" content
  content="$(cat)"
  if [ "$DRY" = 1 ]; then printf '   + write %s (%s)\n' "$path" "$mode"; return; fi
  if [ -f "$path" ] && [ "$(cat "$path")" = "$content" ]; then return; fi
  mkdir -p "$(dirname "$path")"
  printf '%s\n' "$content" > "$path"
  chmod "$mode" "$path"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --agv-id) AGV_ID="$2"; shift 2 ;;
    --image-tar) IMAGE_TAR="$2"; shift 2 ;;
    --image) IMAGE="$2"; shift 2 ;;
    --nav-mode) NAV_MODE="$2"; shift 2 ;;
    --robot-type) ROBOT_TYPE="$2"; shift 2 ;;
    --lidar) LIDAR="$2"; shift 2 ;;
    --lidar-baud) LIDAR_BAUD="$2"; shift 2 ;;
    --pc-ntp) PC_NTP="$2"; shift 2 ;;
    --hailort-deb) HAILO_DEBS+=("$(readlink -f "$2" 2>/dev/null || echo "$2")"); shift 2 ;;  # apt needs a path
    --nm-profile) NM_PROFILES+=("$2"); shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) usage 0 ;;
    *) warn "unknown option $1"; usage 2 ;;
  esac
done

# ------------------------------------------------------------------ checks
[[ "$AGV_ID" =~ ^[0-9]+$ ]] && [ "$AGV_ID" -ge 1 ] && [ "$AGV_ID" -le 999 ] || die "--agv-id 1..999 is required"
case "$NAV_MODE" in localization|slam|odom_only) ;; *) die "--nav-mode must be localization, slam or odom_only" ;; esac
case "$ROBOT_TYPE" in agv|testbot) ;; *) die "--robot-type must be agv or testbot" ;; esac
case "$LIDAR" in ""|true|false) ;; *) die "--lidar must be true or false" ;; esac
[[ "$LIDAR_BAUD" =~ ^[0-9]+$ ]] || die "--lidar-baud must be a number"
[ "$ROBOT_TYPE" = testbot ] || [ "$LIDAR" != false ] || die "--lidar false is only for the test bot"
[ -z "$IMAGE_TAR" ] || [ -f "$IMAGE_TAR" ] || [ "$DRY" = 1 ] || die "image tar $IMAGE_TAR not found"
for f in "${HAILO_DEBS[@]}" "${NM_PROFILES[@]}"; do [ -f "$f" ] || [ "$DRY" = 1 ] || die "$f not found"; done
if [ "$DRY" = 0 ]; then
  [ "$(id -u)" = 0 ] || die "run with sudo"
  [ "$(uname -m)" = aarch64 ] || die "needs 64-bit Raspberry Pi OS / Ubuntu (aarch64), found $(uname -m)"
fi
say "AGV $AGV_ID ($ROBOT_TYPE), image ${IMAGE_TAR:-$IMAGE}, nav mode $NAV_MODE$([ "$DRY" = 1 ] && echo ' (dry run)')"
if [ -r /proc/device-tree/model ] && ! grep -q "Raspberry Pi 5" /proc/device-tree/model; then
  warn "not a Raspberry Pi 5 ($(tr -d '\0' < /proc/device-tree/model)): continuing"
fi
. /etc/os-release 2>/dev/null || true
case "${ID:-}:${VERSION_CODENAME:-}" in
  debian:bookworm|raspbian:bookworm|debian:trixie|ubuntu:noble) ;;
  *) warn "untested OS ${PRETTY_NAME:-unknown}: continuing" ;;
esac
OS_ID="${ID:-debian}" OS_CODENAME="${VERSION_CODENAME:-bookworm}"
[ "$OS_ID" = raspbian ] && OS_ID=debian

# ------------------------------------------------------------------ packages
say "packages: Docker CE (Docker's apt repository), chrony"
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1 || [ "$DRY" = 1 ]; then
  run apt-get update -qq
  run apt-get install -y -qq ca-certificates curl gnupg chrony
  run install -m 0755 -d /etc/apt/keyrings
  run curl -fsSL "https://download.docker.com/linux/$OS_ID/gpg" -o /etc/apt/keyrings/docker.asc
  write_file /etc/apt/sources.list.d/docker.list 0644 <<EOF
deb [arch=arm64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$OS_ID $OS_CODENAME stable
EOF
  run apt-get update -qq
  run apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin
fi
run systemctl enable --now docker
if [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != root ]; then
  run usermod -aG docker,dialout "$SUDO_USER"
fi

# ------------------------------------------------------------------ udev
say "udev rules for the serial devices (TODO(hardware): confirm the adapter IDs)"
run install -m 0644 "$here/99-fcs-agv.rules" /etc/udev/rules.d/99-fcs-agv.rules
run udevadm control --reload
run udevadm trigger --subsystem-match=tty

if [ "$ROBOT_TYPE" = testbot ]; then
  if [ -z "$LIDAR" ]; then
    [ "$DRY" = 1 ] || udevadm settle --timeout=5 || true
    if [ -e /dev/agv_lidar ]; then LIDAR=true; else LIDAR=false; fi
  fi
  if [ "$LIDAR" = true ]; then NAV_MODE=auto; else NAV_MODE=odom_only; fi  # auto = the stored map, if any
  say "test bot LiDAR: $LIDAR"
fi

# ------------------------------------------------------------------ boot config
say "boot config: PCIe gen 3 (Hailo-8 AI HAT+), hardware watchdog"
add_boot_line() {
  if [ "$DRY" = 1 ]; then printf '   + ensure "%s" in %s\n' "$1" "$BOOT_CONFIG"; return; fi
  [ -f "$BOOT_CONFIG" ] || { warn "$BOOT_CONFIG not found: add '$1' by hand"; return; }
  grep -qxF "$1" "$BOOT_CONFIG" || { printf '%s\n' "$1" >> "$BOOT_CONFIG"; REBOOT_NEEDED=1; }
}
add_boot_line "dtparam=pciex1_gen=3"
add_boot_line "dtparam=watchdog=on"
# systemd feeds the hardware watchdog: a hung kernel reboots the Pi (the Mega has already stopped the motors).
write_file /etc/systemd/system.conf.d/fcs-watchdog.conf 0644 <<'EOF'
[Manager]
RuntimeWatchdogSec=15
RebootWatchdogSec=2min
EOF

# ------------------------------------------------------------------ Hailo
if [ "${#HAILO_DEBS[@]}" -gt 0 ]; then
  say "HailoRT from ${HAILO_DEBS[*]}"
  run apt-get install -y -qq dkms "${HAILO_DEBS[@]}"
  REBOOT_NEEDED=1
else
  warn "no --hailort-deb: the detector falls back to the CPU (see progress.md blockers: HailoRT + HEF)"
fi

# ------------------------------------------------------------------ time
if [ -n "$PC_NTP" ]; then
  say "NTP from the PC ($PC_NTP)"
  write_file /etc/chrony/conf.d/fcs.conf 0644 <<EOF
# FCS: the site PC is the preferred time source (AGV journals, logs and replay carry the AGV clock)
server $PC_NTP iburst prefer
EOF
  run systemctl restart chrony
else
  warn "no --pc-ntp: the Pi uses the default internet time servers (journal and replay times need a right clock)"
fi

# ------------------------------------------------------------------ network
for profile in "${NM_PROFILES[@]}"; do
  say "network profile $(basename "$profile")"
  run install -m 0600 "$profile" "/etc/NetworkManager/system-connections/$(basename "$profile")"
done
[ "${#NM_PROFILES[@]}" -eq 0 ] || run nmcli connection reload

# ------------------------------------------------------------------ files
say "data $DATA, stack $OPT"
run install -d -m 0755 "$DATA" "$DATA/config" "$DATA/maps" "$OPT"
compose_src="$here/pi.compose.yaml"  # next to this script when copied to the Pi without the repository
[ -f "$compose_src" ] || compose_src="$repo/robot/docker/pi.compose.yaml"
run install -m 0644 "$compose_src" "$OPT/pi.compose.yaml"
write_file "$OPT/.env" 0644 <<EOF
AGV_ID=$AGV_ID
ROBOT_TYPE=$ROBOT_TYPE
LIDAR=$LIDAR
LIDAR_BAUD=$LIDAR_BAUD
NAV_MODE=$NAV_MODE
MAP_YAML=
ROS_DOMAIN_ID=0
FLEET_API_LISTEN=tcp/0.0.0.0:7447
EOF
missing=()
for dev in "${DEVICES[@]}"; do
  # --lidar false: leave it out even when connected, so it can be unplugged without blocking the next start
  if [ "$dev" = /dev/agv_lidar ] && [ "$LIDAR" = false ]; then :
  elif [ "$DRY" = 1 ] || [ -e "$dev" ]; then continue; fi
  missing+=("$dev")
  # compose refuses to start with a missing device: leave it out until it is connected (run setup again then)
  run sed -i "s#^\(\s*\)- $dev:$dev#\1\# - $dev:$dev  (not used at setup)#" "$OPT/pi.compose.yaml"
done
[ "${#missing[@]}" -eq 0 ] || warn "not connected or turned off, left out of the stack: ${missing[*]}"

# ------------------------------------------------------------------ image + start
if [ -n "$IMAGE_TAR" ]; then
  say "loading image $IMAGE_TAR"
  run docker load -i "$IMAGE_TAR"
elif [ "$DRY" = 1 ] || ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
  say "pulling $IMAGE"
  run docker pull "$IMAGE"
fi
say "starting the AGV stack (restarts by itself at boot)"
run docker compose --project-directory "$OPT" -f "$OPT/pi.compose.yaml" up -d

say "done: AGV $AGV_ID. Backup: $here/backup.sh; logs: docker compose -f $OPT/pi.compose.yaml logs -f"
[ "$REBOOT_NEEDED" = 0 ] || warn "reboot needed for the boot config / Hailo driver: sudo reboot"
