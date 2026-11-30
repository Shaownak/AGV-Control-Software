"""FCS backend command line (also the packaged `fcs-backend` executable).

fcs-server [run] [--config FILE] [--host H] [--port P] [--no-fleet]   run in the foreground (default)
fcs-server backup [--config FILE] [--out FILE_OR_DIR]                 write a backup zip (backend may run)
fcs-server restore FILE [--config FILE] [--force]                     restore a backup (backend stopped)
fcs-server service                                                    Windows: started by the service manager
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from . import backup
from .app import VERSION
from .config import config_path, load_settings
from .service import run_windows_service, serve

COMMANDS = ("run", "backup", "restore", "service")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="fcs-server", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="command")
    run = sub.add_parser("run", help="run the backend (default)")
    run.add_argument("--config", type=Path, help="TOML config file (default: $FCS_CONFIG or fcs_server.toml)")
    run.add_argument("--host", help="bind address (overrides config)")
    run.add_argument("--port", type=int, help="bind port (overrides config)")
    run.add_argument("--no-fleet", action="store_true", help="do not connect to Zenoh (UI work without AGVs)")
    run.add_argument("-v", "--verbose", action="store_true")
    b = sub.add_parser("backup", help="write a backup zip (safe while the backend runs)")
    b.add_argument("--config", type=Path)
    b.add_argument("--out", type=Path, help="file or folder (default: ./fcs_backup_<UTC time>.zip)")
    r = sub.add_parser("restore", help="restore a backup zip (stop the backend first)")
    r.add_argument("file", type=Path)
    r.add_argument("--config", type=Path)
    r.add_argument("--force", action="store_true", help="restore even if the backend port answers")
    r.add_argument("--port", type=int, help="port the backend runs on, if not the configured one")
    sub.add_parser("service", help="Windows service entry point (used by the installer)")
    return p


def main(argv: list[str] | None = None) -> int:
    args_in = list(sys.argv[1:] if argv is None else argv)
    if not args_in or args_in[0] not in (*COMMANDS, "-h", "--help"):
        args_in = ["run", *args_in]  # old form: fcs-server --config X
    args = _parser().parse_args(args_in)
    if args.command == "service":
        return run_windows_service()
    logging.basicConfig(
        level=logging.DEBUG if getattr(args, "verbose", False) else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    if args.command in ("backup", "restore"):
        # schema checks: no Alembic plugin chatter on the console
        logging.getLogger("alembic").setLevel(logging.WARNING)
    cfg = config_path(args.config)
    if args.command == "backup":
        settings = load_settings(args.config)
        out = backup.create(settings, args.out, cfg, VERSION)
        print(f"backup written: {out}")
        return 0
    if args.command == "restore":
        settings = load_settings(args.config, **({"bind_port": args.port} if args.port else {}))
        try:
            kept = backup.restore(settings, args.file, cfg, force=args.force)
        except backup.BackupError as exc:
            print(f"restore refused: {exc}", file=sys.stderr)
            return 2
        print(f"restored {args.file} into {settings.data_dir}; replaced files kept in {kept}")
        return 0
    overrides: dict[str, object] = {}
    if args.host:
        overrides["bind_host"] = args.host
    if args.port:
        overrides["bind_port"] = args.port
    settings = load_settings(args.config, **overrides)
    serve(settings, connect_fleet=not args.no_fleet)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
