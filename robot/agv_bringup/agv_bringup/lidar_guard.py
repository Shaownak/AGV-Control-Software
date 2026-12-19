"""When to restart the LiDAR driver (ROS-free logic of lidar_guard_node.py). rplidar_ros keeps waiting on a dead serial
port after a USB drop: it neither reconnects nor exits. The node ends the process and launch respawn starts
a new one, which opens /dev/agv_lidar again. It only touches the driver: the agent still raises LIDAR-FAIL and nothing
resumes by itself.
"""

from __future__ import annotations

import signal
from pathlib import Path

DRIVER = "rplidar_composition"


class GuardLogic:
    """Decides when to signal the driver. Times in seconds on one monotonic clock."""

    def __init__(self, timeout_s: float, start_grace_s: float, kill_after_s: float) -> None:
        if not (0.5 <= timeout_s <= 60.0 and 1.0 <= start_grace_s <= 120.0 and 1.0 <= kill_after_s <= 60.0):
            raise ValueError("lidar_guard: timeout_s 0.5-60, start_grace_s 1-120, kill_after_s 1-60")
        self.timeout_s, self.start_grace_s, self.kill_after_s = timeout_s, start_grace_s, kill_after_s
        self._pid: int | None = None
        self._seen_at = 0.0
        self._scan_at: float | None = None  # last scan of the current process
        self._term_at: float | None = None

    def on_scan(self, now: float) -> None:
        self._scan_at = now

    def tick(self, now: float, pid: int | None) -> signal.Signals | None:
        """Signal to send to `pid` (the running driver, None = not running) now, if any."""
        if pid != self._pid:
            self._pid, self._seen_at, self._scan_at, self._term_at = pid, now, None, None
        if pid is None:
            return None
        if self._term_at is not None:  # asked to stop: force it when it does not
            return KILL if now - self._term_at >= self.kill_after_s else None
        # A new process needs time to connect and spin up before its first scan.
        silent = (now - self._scan_at >= self.timeout_s if self._scan_at is not None
                  else now - self._seen_at >= self.start_grace_s)
        if not silent:
            return None
        self._term_at = now
        return signal.SIGTERM


KILL = getattr(signal, "SIGKILL", signal.SIGTERM)  # SIGKILL does not exist on Windows (unit tests only)


def find_driver(namespace: str, proc: Path = Path("/proc")) -> int | None:
    """Process id of the LiDAR driver started by the launch file in this ROS namespace."""
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue  # ended in the meantime
        if argv[0].rsplit("/", 1)[-1] == DRIVER and f"__ns:={namespace}" in argv:
            return int(entry.name)
    return None
