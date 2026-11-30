"""Running the backend as an OS service (P4.3).

`serve()` runs the FastAPI app with uvicorn until a stop event is set (service stop) or Ctrl+C.

Windows: the installer (deploy/windows, WiX ServiceInstall) registers `fcs-backend.exe service` as the
auto-start service `FCSBackend` (LocalSystem). Started by the service manager, `run_windows_service()` hands
control to pywin32's dispatcher. Its files live in `%ProgramData%\\FCS`: `fcs_server.toml` (written with
defaults on the first start), `data\\` (database, JWT secret, initial admin password) and `logs\\backend.log`
(rotating). Linux: the systemd unit (deploy/linux) runs `fcs-backend run --config /etc/fcs/fcs_server.toml`
instead.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path
from typing import Any

import uvicorn

from .app import create_app
from .config import ENV_PREFIX, Settings, load_settings

SERVICE_NAME = "FCSBackend"
SERVICE_DISPLAY = "Fleet Control Station backend"
SERVICE_DESCRIPTION = (
    "FCS PC backend: fleet registry, REST API, telemetry, audit log. AGVs never depend on it."
)
LOG_BYTES = 5_000_000
LOG_BACKUPS = 5

DEFAULT_CONFIG_TEXT = """# Fleet Control Station backend, written on the first service start.
# Edit, then restart the FCSBackend service.
# All keys, units and defaults: server/config/fcs_server.example.toml in the source, or docs/runbooks.
data_dir = "{data_dir}"
bind_host = "127.0.0.1"   # "0.0.0.0" for browser access from the LAN
bind_port = 8470
zenoh_mode = "peer"
zenoh_multicast_scouting = true   # find AGVs on the LAN; or list them in zenoh_connect
zenoh_connect = []
"""


def program_data_dir() -> Path:
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "FCS"


def prepare_program_data(root: Path) -> Path:
    """Create the service folders and a default config on the first start; returns the config path."""
    (root / "data").mkdir(parents=True, exist_ok=True)
    (root / "logs").mkdir(parents=True, exist_ok=True)
    cfg = root / "fcs_server.toml"
    if not cfg.exists():
        cfg.write_text(DEFAULT_CONFIG_TEXT.format(data_dir=(root / "data").as_posix()), encoding="utf-8")
    return cfg


def log_to_file(path: Path, verbose: bool = False) -> None:
    handler = logging.handlers.RotatingFileHandler(
        path, maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.DEBUG if verbose else logging.INFO)


def serve(
    settings: Settings,
    connect_fleet: bool = True,
    stop: threading.Event | None = None,
    own_logging: bool = False,
) -> None:
    """Run until `stop` is set (or the process is interrupted). With `own_logging` uvicorn keeps the caller's
    logging setup (service: log file, no console)."""
    app = create_app(settings, connect_fleet=connect_fleet)
    config = uvicorn.Config(
        app,
        host=settings.bind_host,
        port=settings.bind_port,
        log_level="info",
        log_config=None if own_logging else uvicorn.config.LOGGING_CONFIG,
    )
    server = uvicorn.Server(config)
    if stop is not None:

        def watch() -> None:
            stop.wait()
            server.should_exit = True

        threading.Thread(target=watch, name="fcs-service-stop", daemon=True).start()
    server.run()


def run_windows_service() -> int:  # pragma: no cover - needs the Windows service manager
    import servicemanager  # type: ignore[import-untyped]
    import win32event  # type: ignore[import-untyped]
    import win32service  # type: ignore[import-untyped]
    import win32serviceutil  # type: ignore[import-untyped]

    class FcsService(win32serviceutil.ServiceFramework):  # type: ignore[misc]
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = SERVICE_DISPLAY
        _svc_description_ = SERVICE_DESCRIPTION

        def __init__(self, args: Any) -> None:
            super().__init__(args)
            self.stop_event = threading.Event()
            self.h_stop = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self) -> None:  # noqa: N802 - pywin32 API
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            self.stop_event.set()
            win32event.SetEvent(self.h_stop)

        def SvcDoRun(self) -> None:  # noqa: N802 - pywin32 API
            root = program_data_dir()
            cfg = prepare_program_data(root)
            os.environ[ENV_PREFIX + "CONFIG"] = str(cfg)
            log_to_file(root / "logs" / "backend.log")
            log = logging.getLogger("fcs_server.service")
            try:
                settings = load_settings(cfg)
                log.info("service starting: config %s, data %s", cfg, settings.data_dir)
                serve(settings, stop=self.stop_event, own_logging=True)
                log.info("service stopped")
            except Exception:
                log.exception("backend failed")
                raise

    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(FcsService)
    servicemanager.StartServiceCtrlDispatcher()
    return 0


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
