# PyInstaller spec for the frozen backend: executable `fcs-backend` (Windows: fcs-backend.exe, one folder) that runs the
# backend in the foreground, as the Windows service (`service`), and does backup / restore. Used by
# deploy/windows/build.ps1 and deploy/linux/build_deb.sh:  pyinstaller --noconfirm deploy/common/fcs-backend.spec
# -*- mode: python -*-
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

datas = collect_data_files("fcs_server", include_py_files=True, includes=["migrations/**/*", "py.typed"])
datas += copy_metadata("fcs_server") + copy_metadata("fleet_api")
hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("fcs_server")
    + collect_submodules("fleet_api")
    + ["zenoh", "alembic.runtime.migration", "alembic.ddl.sqlite"]
)
if sys.platform == "win32":
    hidden += ["win32timezone", "servicemanager", "win32serviceutil", "win32service", "win32event"]

a = Analysis(
    ["fcs_backend_entry.py"],
    pathex=[],
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "pytest", "IPython"],
)
pyz = PYZ(a.pure)
# One folder (fcs-backend/fcs-backend[.exe] + _internal/), not one file: a one-file build runs as a launcher plus a
# child process, which the Windows service manager cannot control (and which leaves the child behind when the
# launcher is killed). It also starts faster (nothing to unpack).
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="fcs-backend", console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="fcs-backend", upx=False)
