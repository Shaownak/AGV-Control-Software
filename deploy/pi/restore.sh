#!/usr/bin/env bash
# Restore an AGV backup made by backup.sh (P4.3). Stops the AGV stack, keeps the current data in
# /var/lib/fcs.pre-restore-<UTC time>, unpacks the backup, starts the stack again. Check the checksum first when a
# .sha256 file lies next to the backup. The AGV must stand still and be safe to stop (its motors lose power).
#
#   sudo ./restore.sh agv_3_20261130T120000Z.tar.gz
set -euo pipefail
DATA="${FCS_DATA:-/var/lib/fcs}" OPT="${FCS_OPT:-/opt/fcs}"
backup="${1:-}"
[ -f "$backup" ] || { sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
if [ -f "$backup.sha256" ]; then
  (cd "$(dirname "$backup")" && sha256sum -c "$(basename "$backup").sha256") || { echo "ERROR: checksum mismatch" >&2; exit 1; }
fi
tar -tzf "$backup" | grep -q '^\./data/' || { echo "ERROR: not an AGV backup (no ./data/)" >&2; exit 1; }
compose=(docker compose --project-directory "$OPT" -f "$OPT/pi.compose.yaml")
if [ -f "$OPT/pi.compose.yaml" ] && command -v docker >/dev/null; then "${compose[@]}" stop || true; fi
keep="$DATA.pre-restore-$(date -u +%Y%m%dT%H%M%SZ)"
[ -d "$DATA" ] && mv "$DATA" "$keep"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
tar -C "$stage" -xzf "$backup"
mv "$stage/data" "$DATA"
if [ -f "$stage/env" ]; then mkdir -p "$OPT" && cp "$stage/env" "$OPT/.env"; fi
if [ -f "$OPT/pi.compose.yaml" ] && command -v docker >/dev/null; then "${compose[@]}" up -d; fi
echo "restored $backup into $DATA (previous data: ${keep})"
