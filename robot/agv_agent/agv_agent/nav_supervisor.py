"""Runs the navigation stack (agv_navigation/navigation.launch.py) as a child process and switches its mode.

The agent owns the mode because the PC changes it at run time (Map Studio "Start SLAM" -> slam, "Stop" ->
localization on the new map). Switching restarts the child: the old process group gets SIGINT, then SIGKILL
after `stop_timeout_s`. If the child dies on its own it is restarted after `restart_delay_s` (and the agent's
health check shows navigation down meanwhile).
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

log = logging.getLogger("agv_agent.nav")
MODES = ("slam", "localization", "odom_only")


@dataclass(frozen=True)
class NavLaunch:
    mode: str
    map_yaml: str = ""

    def __post_init__(self) -> None:
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        if self.mode == "localization" and not self.map_yaml:
            raise ValueError("localization needs a map")


def ros2_launch_command(agv_id: int, launch: NavLaunch, nav2: bool = True, extra: Sequence[str] = ()) -> list[str]:
    """`extra` = more arguments of navigation.launch.py (robot profile)."""
    cmd = ["ros2", "launch", "agv_navigation", "navigation.launch.py", f"agv_id:={agv_id}", f"mode:={launch.mode}"]
    if not nav2:
        cmd.append("nav2:=false")
    if launch.map_yaml:
        cmd.append(f"map:={launch.map_yaml}")
    return [*cmd, *extra]


class NavSupervisor:
    def __init__(self, command_for: Callable[[NavLaunch], Sequence[str]], stop_timeout_s: float = 10.0,
                 restart_delay_s: float = 3.0, log_path: str | None = None) -> None:
        self.command_for = command_for
        self.stop_timeout_s = stop_timeout_s
        self.restart_delay_s = restart_delay_s
        self.log_path = log_path
        self.current: NavLaunch | None = None
        self.proc: subprocess.Popen[bytes] | None = None
        self.restarts = 0
        self._died_at: float | None = None

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self, launch: NavLaunch) -> None:
        """Start (or restart in another mode). Blocks while the old stack shuts down."""
        self.stop()
        self.current = launch
        self._spawn()

    def _spawn(self) -> None:
        assert self.current is not None
        cmd = list(self.command_for(self.current))
        out = open(self.log_path, "ab") if self.log_path else subprocess.DEVNULL  # noqa: SIM115 (lives with proc)
        kwargs: dict[str, object] = {}
        if sys.platform != "win32":
            kwargs["start_new_session"] = True  # own process group: signal the whole launch tree
        self.proc = subprocess.Popen(cmd, stdout=out, stderr=subprocess.STDOUT, **kwargs)  # type: ignore[call-overload]
        self._died_at = None
        log.info("navigation started: %s (pid %d)", self.current.mode, self.proc.pid)

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None or proc.poll() is not None:
            return
        self._signal(proc, signal.SIGINT)
        try:
            proc.wait(timeout=self.stop_timeout_s)
        except subprocess.TimeoutExpired:
            self._signal(proc, signal.SIGKILL if hasattr(signal, "SIGKILL") else signal.SIGTERM)
            proc.wait(timeout=5.0)

    @staticmethod
    def _signal(proc: subprocess.Popen[bytes], sig: int) -> None:
        try:
            if sys.platform != "win32":
                os.killpg(proc.pid, sig)
            else:
                proc.terminate()
        except (ProcessLookupError, PermissionError):
            pass

    def poll(self, now: float | None = None) -> None:
        """Call periodically: restarts a child that exited unexpectedly."""
        if self.current is None or self.proc is None or self.proc.poll() is None:
            return
        now = time.monotonic() if now is None else now
        if self._died_at is None:
            self._died_at = now
            log.error("navigation exited with code %s; restarting in %.0f s", self.proc.returncode,
                      self.restart_delay_s)
        elif now - self._died_at >= self.restart_delay_s:
            self.restarts += 1
            self._spawn()
