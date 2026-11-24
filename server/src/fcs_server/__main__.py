"""Run the backend: python -m fcs_server [--config fcs_server.toml] [--host H] [--port P]."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import uvicorn

from .app import create_app
from .config import load_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fcs_server", description=__doc__)
    parser.add_argument(
        "--config", type=Path, help="TOML config file (default: $FCS_CONFIG or fcs_server.toml)"
    )
    parser.add_argument("--host", help="bind address (overrides config)")
    parser.add_argument("--port", type=int, help="bind port (overrides config)")
    parser.add_argument(
        "--no-fleet", action="store_true", help="do not connect to Zenoh (UI work without AGVs)"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    overrides: dict[str, object] = {}
    if args.host:
        overrides["bind_host"] = args.host
    if args.port:
        overrides["bind_port"] = args.port
    settings = load_settings(args.config, **overrides)
    app = create_app(settings, connect_fleet=not args.no_fleet)
    uvicorn.run(app, host=settings.bind_host, port=settings.bind_port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
