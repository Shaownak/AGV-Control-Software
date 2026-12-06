# deploy — packaging, installation, backup (P4.3)

| Target | Build | Result |
|---|---|---|
| Windows PC (primary) | `.\deploy\windows\build.ps1` | `build\windows\Fleet Control Station_<ver>_x64_en-US.msi`: desktop app + backend as the Windows service `FCSBackend` |
| Linux PC (secondary) | `deploy/linux/build_deb.sh` (on Linux) | `build/linux/fcs-backend_<ver>_<arch>.deb` (backend + systemd unit); desktop app: `cd ui && npm run tauri build -- --bundles deb` |
| AGV (Raspberry Pi 5) | `.\scripts\robot.ps1 pi-image` (arm64 image tar) | `deploy/pi/setup.sh` installs everything on the Pi |

The backend is frozen once with PyInstaller (`deploy/common/fcs-backend.spec`) into a folder `fcs-backend/` with
the executable `fcs-backend[.exe]`. It runs the backend (`run`), backs up and restores (`backup`, `restore`), and on
Windows is the service host (`service`).

## Windows PC

Build (developer PC: `.\scripts\setup.ps1` done, Node, Rust, MSVC):
```powershell
.\deploy\windows\build.ps1             # PyInstaller backend + Tauri app -> one .msi
.\deploy\windows\build.ps1 -BackendOnly
```
The first `tauri build` downloads the WiX 3.14 toolset into `%LOCALAPPDATA%\tauri`.

Install on the site PC: run the `.msi` (needs admin). It installs to `C:\Program Files\Fleet Control Station\`
(app + `backend\`), registers the service **FCSBackend** (automatic start, LocalSystem) and starts it.
- Config: `C:\ProgramData\FCS\fcs_server.toml` (written with defaults on the first start; edit, then restart the
  service: `Restart-Service FCSBackend`). Example with every key: `server\config\fcs_server.example.toml`.
- Data: `C:\ProgramData\FCS\data\` (database, sign-in secret). First admin password:
  `C:\ProgramData\FCS\data\initial_admin_password.txt`.
- Log: `C:\ProgramData\FCS\logs\backend.log` (rotating, 5 x 5 MB).
- Upgrade: install the newer `.msi`; the service is stopped, replaced and started; data stays.
- Uninstall: Apps and features. The service is removed; `C:\ProgramData\FCS` stays (delete it by hand to wipe).
- LAN browser access: `bind_host = "0.0.0.0"` in the config, allow TCP 8470 in the Windows firewall.
- AGV time: the AGV journals carry the AGV clock. Let the PC serve NTP (`w32tm /config /reliable:yes
  /syncfromflags:manual`, `Set-Service W32Time -StartupType Automatic`, allow UDP 123) and pass `--pc-ntp` to the
  Pi setup.

## Linux PC

```bash
deploy/linux/build_deb.sh                      # on Linux; needs python3-venv, dpkg-deb
sudo apt install ./build/linux/fcs-backend_0.1.0_amd64.deb
```
Service `fcs-backend` (user `fcs`), config `/etc/fcs/fcs_server.toml` (kept on upgrade), data `/var/lib/fcs-server`
(first admin password there), logs `journalctl -u fcs-backend`. `apt remove` keeps the data, `apt purge` deletes it.

## AGV (Raspberry Pi 5)

On the developer PC: `.\scripts\robot.ps1 pi-image` -> `robot/docker/out/agv-pi.tar`. Copy `deploy/pi/` and the
tar to the Pi (64-bit Raspberry Pi OS bookworm or Ubuntu 24.04), then:
```bash
sudo ./setup.sh --agv-id 3 --image-tar agv-pi.tar --pc-ntp 192.168.10.2 \
     --nm-profile agv-wired.nmconnection --nm-profile agv-wifi.nmconnection \
     --hailort-deb hailort_4.20.0_arm64.deb --hailort-deb hailort-pcie-driver_4.20.0_all.deb
sudo ./setup.sh --help        # all options;  --dry-run shows the plan and changes nothing
```
It installs Docker CE (Docker's apt repository) and chrony, adds the user to `docker`/`dialout`, installs the udev
rules (`/dev/agv_mega`, `/dev/agv_lidar`, `/dev/agv_rs485`), enables PCIe gen 3 (Hailo-8) and the hardware watchdog,
installs HailoRT from the given `.deb` files (Hailo developer zone, login needed), sets the PC as time source, copies
the network profiles, creates `/var/lib/fcs` and `/opt/fcs` (`pi.compose.yaml`, `.env`), loads the image and starts
the stack; Docker restarts it at every boot. Devices that are not connected yet are left out of the compose file
(run setup again once they are). A reboot is needed after the first run (boot config, Hailo driver).

Then, from the PC: publish the map, route graph, missions and the site roster to the AGV (Map Studio, Settings).

Test bot (small skid-steer robot for manual-drive tests, docs/testbot.md): same image, `--robot-type testbot`.
`.\scripts\pi-bundle.ps1` collects the image and scripts into `build/pi-bundle-testbot/`; on the Pi run
`sudo bash install-testbot.sh` from that folder.

## Backup and restore

| What | Backup | Restore |
|---|---|---|
| PC backend: database (users, audit log, maps, routes, missions, parameter versions, uploaded AGV journals), sign-in secret, config | UI Settings > Backup (admin), `GET /api/v1/admin/backup`, or `fcs-backend backup --out D:\backups` (safe while running) | Stop the service (`Stop-Service FCSBackend`), `fcs-backend restore FILE.zip`, start it. Replaced files go to `data\pre-restore-<time>\`. |
| AGV: config store, maps, last pose, `.env` (journal only with `--with-journal`) | `sudo deploy/pi/backup.sh [--with-journal] OUT_DIR` | `sudo deploy/pi/restore.sh FILE.tar.gz` (stops and restarts the stack; previous data kept in `/var/lib/fcs.pre-restore-<time>`) |

Restore refuses damaged backups (SHA-256 per file), a backup from a newer database schema than the installed
backend, and a running backend. Since the PC keeps every version it published, an AGV can also be refilled from the
PC instead of from its own backup.

Packaged `fcs-backend.exe` lives in `C:\Program Files\Fleet Control Station\backend\`; on Linux `fcs-backend` is on
the PATH. Restore with the service's config: `fcs-backend restore FILE.zip --config C:\ProgramData\FCS\fcs_server.toml`.
