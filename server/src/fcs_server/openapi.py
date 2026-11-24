"""Write the backend's OpenAPI schema without starting the server (input for the UI's TS types).

Usage: python -m fcs_server.openapi [output.json]      (default: ../ui/openapi.json)
       python -m fcs_server.openapi --check [output.json]
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from .app import create_app
from .config import load_settings

DEFAULT_OUT = Path(__file__).resolve().parents[3] / "ui" / "openapi.json"
DUMMY_SECRET = "openapi-dump-only-" + "x" * 32


def schema() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        settings = load_settings(Path(tmp) / "none.toml", data_dir=tmp, jwt_secret=DUMMY_SECRET)
        app = create_app(settings, connect_fleet=False)
        result: dict[str, Any] = app.openapi()
        app.state.fcs.db.dispose()
        return result


def render() -> str:
    return json.dumps(schema(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str]) -> int:
    check = "--check" in argv
    args = [a for a in argv if a != "--check"]
    out = Path(args[0]) if args else DEFAULT_OUT
    text = render()
    if check:
        current = out.read_text(encoding="utf-8") if out.exists() else ""
        if current != text:
            print(f"{out} is out of date; run python -m fcs_server.openapi", file=sys.stderr)
            return 1
        return 0
    out.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
