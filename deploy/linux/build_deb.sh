#!/usr/bin/env bash
# Build the Linux backend package fcs-backend_<version>_<arch>.deb (secondary PC target, P4.3).
# Run on Linux (or in a Linux container) from the repository root:  deploy/linux/build_deb.sh [OUT_DIR]
#   - freezes the backend with PyInstaller (deploy/common/fcs-backend.spec) in a throw-away venv
#   - /opt/fcs/backend/ (fcs-backend + _internal/), /etc/fcs/fcs_server.toml (conffile), systemd unit fcs-backend.service,
#     system user "fcs", data in /var/lib/fcs-server
# The desktop app is a separate package from Tauri:  cd ui && npm run tauri build -- --bundles deb
# Needs: python3 (>= 3.11) with venv, dpkg-deb.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
out="${1:-$root/build/linux}"
version="$(tr -d '\r' < "$root/server/pyproject.toml" | sed -n 's/^version = "\(.*\)"$/\1/p' | head -1)"  # CRLF checkouts too
arch="$(dpkg --print-architecture)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

echo "==> venv + PyInstaller"
python3 -m venv "$work/venv"
"$work/venv/bin/pip" install -q --upgrade pip
"$work/venv/bin/pip" install -q "$root/fleet_api[zenoh]" "$root/server[package]"
(cd "$root/deploy/common" && "$work/venv/bin/pyinstaller" --noconfirm --log-level WARN \
  --distpath "$work/dist" --workpath "$work/build" fcs-backend.spec)
"$work/dist/fcs-backend/fcs-backend" --help >/dev/null

echo "==> package tree"
pkg="$work/pkg"
mkdir -p "$pkg/opt/fcs/backend"
cp -a "$work/dist/fcs-backend/." "$pkg/opt/fcs/backend/"   # one folder: fcs-backend + _internal/
install -Dm644 "$root/deploy/linux/fcs_server.deb.toml" "$pkg/etc/fcs/fcs_server.toml"
install -Dm644 "$root/deploy/linux/fcs-backend.service" "$pkg/lib/systemd/system/fcs-backend.service"
install -Dm644 "$root/server/config/fcs_server.example.toml" "$pkg/usr/share/doc/fcs-backend/fcs_server.example.toml"
install -Dm644 "$root/deploy/README.md" "$pkg/usr/share/doc/fcs-backend/README.md"
mkdir -p "$pkg/usr/bin" "$pkg/DEBIAN"
ln -s /opt/fcs/backend/fcs-backend "$pkg/usr/bin/fcs-backend"
cat > "$pkg/DEBIAN/control" <<CTRL
Package: fcs-backend
Version: $version
Section: misc
Priority: optional
Architecture: $arch
Maintainer: FCS team <fcs@localhost>
Depends: adduser, systemd
Description: Fleet Control Station backend
 PC backend for the FCS AGV fleet: fleet registry, REST API, WebSocket telemetry, audit log,
 AGV journal upload and replay. Runs as the systemd service fcs-backend. AGVs never depend on it.
CTRL
echo "/etc/fcs/fcs_server.toml" > "$pkg/DEBIAN/conffiles"
install -m755 "$root/deploy/linux/postinst" "$pkg/DEBIAN/postinst"
install -m755 "$root/deploy/linux/prerm" "$pkg/DEBIAN/prerm"
install -m755 "$root/deploy/linux/postrm" "$pkg/DEBIAN/postrm"

mkdir -p "$out"
deb="$out/fcs-backend_${version}_${arch}.deb"
dpkg-deb --root-owner-group --build "$pkg" "$deb" >/dev/null
echo "==> $deb"
