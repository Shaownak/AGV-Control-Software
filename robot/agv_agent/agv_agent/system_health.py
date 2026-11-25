"""Pi system metrics for the health report: CPU load, CPU temperature, memory, disk, uptime.

Reads Linux /proc and /sys (no psutil dependency). Missing files (other OSes, containers without /sys) give 0,
so the agent still runs; the health check then says "unknown" instead of failing.
"""

from __future__ import annotations

import shutil
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SystemSample:
    cpu_pct: float = 0.0
    cpu_temp_c: float = 0.0
    mem_pct: float = 0.0
    disk_pct: float = 0.0
    uptime_s: float = 0.0


class SystemMonitor:
    def __init__(self, data_dir: str = "/data", proc: str = "/proc",
                 thermal: str = "/sys/class/thermal/thermal_zone0/temp") -> None:
        self.data_dir = data_dir
        self.proc = Path(proc)
        self.thermal = Path(thermal)
        self._last_cpu: tuple[int, int] | None = None
        self._start = time.monotonic()

    def _read(self, path: Path) -> str:
        try:
            return path.read_text(encoding="ascii")
        except OSError:
            return ""

    def _cpu_pct(self) -> float:
        line = self._read(self.proc / "stat").split("\n", 1)[0].split()
        if len(line) < 5 or line[0] != "cpu":
            return 0.0
        values = [int(v) for v in line[1:]]
        idle = values[3] + (values[4] if len(values) > 4 else 0)  # idle + iowait
        total = sum(values)
        last, self._last_cpu = self._last_cpu, (idle, total)
        if last is None or total <= last[1]:
            return 0.0
        return max(0.0, min(100.0, 100.0 * (1.0 - (idle - last[0]) / (total - last[1]))))

    def _mem_pct(self) -> float:
        info: dict[str, int] = {}
        for line in self._read(self.proc / "meminfo").splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                info[parts[0].rstrip(":")] = int(parts[1])
        total, avail = info.get("MemTotal", 0), info.get("MemAvailable", 0)
        return 100.0 * (1.0 - avail / total) if total > 0 else 0.0

    def _temp_c(self) -> float:
        raw = self._read(self.thermal).strip()
        return int(raw) / 1000.0 if raw.lstrip("-").isdigit() else 0.0

    def _uptime_s(self) -> float:
        raw = self._read(self.proc / "uptime").split()
        try:
            return float(raw[0])
        except (IndexError, ValueError):
            return time.monotonic() - self._start

    def _disk_pct(self) -> float:
        try:
            usage = shutil.disk_usage(self.data_dir)
        except OSError:
            return 0.0
        return 100.0 * usage.used / usage.total if usage.total else 0.0

    def sample(self) -> SystemSample:
        return SystemSample(self._cpu_pct(), self._temp_c(), self._mem_pct(), self._disk_pct(), self._uptime_s())
