#!/usr/bin/env bash
# Back up an AGV (P4.3): its config store, maps and last pose (/var/lib/fcs) and the stack settings (/opt/fcs/.env).
# The journal (events, logs, track; up to 200 MB) is left out unless --with-journal: the PC holds an uploaded copy.
# The PC also keeps every map, route graph, mission and parameter version it published, so an AGV can be refilled
# from the PC as well.
#
#   sudo ./backup.sh [--with-journal] [OUT_DIR]      -> OUT_DIR/agv_<id>_<UTC time>.tar.gz (+ .sha256)
set -euo pipefail
DATA="${FCS_DATA:-/var/lib/fcs}" OPT="${FCS_OPT:-/opt/fcs}"
WITH_JOURNAL=0 OUT="."
for a in "$@"; do
  case "$a" in
    --with-journal) WITH_JOURNAL=1 ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) OUT="$a" ;;
  esac
done
[ -d "$DATA" ] || { echo "ERROR: no AGV data in $DATA" >&2; exit 1; }
agv_id="$(sed -n 's/^AGV_ID=//p' "$OPT/.env" 2>/dev/null || true)"
name="agv_${agv_id:-unknown}_$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
mkdir -p "$OUT"
excludes=()
[ "$WITH_JOURNAL" = 1 ] || excludes+=(--exclude=./data/journal)
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT
ln -s "$DATA" "$stage/data"
[ -f "$OPT/.env" ] && cp "$OPT/.env" "$stage/env"
tar -C "$stage" -czhf "$OUT/$name" "${excludes[@]}" .
(cd "$OUT" && sha256sum "$name" > "$name.sha256")
echo "backup written: $OUT/$name"
