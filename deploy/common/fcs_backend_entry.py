"""Entry point of the frozen `fcs-backend` executable (PyInstaller, deploy/common/fcs-backend.spec)."""

from fcs_server.__main__ import main

raise SystemExit(main())
