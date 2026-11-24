# deploy — packaging and setup

- `windows/` — PC installer: Windows `.msi` (Tauri bundle) + backend packaged with PyInstaller and
  registered as a Windows service. Primary PC target. (P4.3)
- `linux/` — secondary PC target: `.deb` + systemd units. (P4.3)
- `pi/` — Raspberry Pi 5 setup script: OS config, Docker, HailoRT, udev rules for serial devices and
  cameras, MediaMTX. (P4.3)
