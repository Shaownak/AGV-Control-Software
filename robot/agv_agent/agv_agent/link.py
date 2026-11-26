"""Network link monitor (wired / Wi-Fi) for the agent. Linux /proc and /sys only, no ROS.

Failover itself is done by Linux routing: both links stay up, the wired route has the lower metric (preferred),
the Wi-Fi route takes over when the cable is unplugged (deploy/pi/network). Zenoh listens on every interface and
reconnects by itself, so the fleet API and rmw_zenoh follow automatically. This monitor tells the agent which link
carries traffic (the default route with the lowest metric among interfaces that are up), its IP and the Wi-Fi
signal, so the PC can show it and the agent can log failovers and raise NETWORK-WEAK.
"""

from __future__ import annotations

import socket
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

from fleet_api.models import LinkInfo, LinkType

SIOCGIFADDR = 0x8915  # Linux ioctl: interface IPv4 address
DEFAULT_WEAK_RSSI_DBM = -75.0


@dataclass(frozen=True)
class LinkStatus:
    info: LinkInfo
    wired_up: bool
    wifi_up: bool


class LinkMonitor:
    def __init__(self, wired_ifaces: list[str], wifi_ifaces: list[str], sys_net: str = "/sys/class/net",
                 proc_net: str = "/proc/net") -> None:
        self.wired = list(wired_ifaces)
        self.wifi = list(wifi_ifaces)
        self.sys_net = Path(sys_net)
        self.proc_net = Path(proc_net)

    def _read(self, path: Path) -> str:
        try:
            return path.read_text(encoding="ascii")
        except OSError:
            return ""

    def _is_up(self, iface: str) -> bool:
        state = self._read(self.sys_net / iface / "operstate").strip()
        carrier = self._read(self.sys_net / iface / "carrier").strip()
        return state == "up" or (state in ("unknown", "") and carrier == "1")

    def _default_routes(self) -> list[tuple[int, str]]:
        """(metric, iface) of every IPv4 default route, best first."""
        out: list[tuple[int, str]] = []
        for line in self._read(self.proc_net / "route").splitlines()[1:]:
            f = line.split()
            # Iface Destination Gateway Flags RefCnt Use Metric Mask ...: default = destination and mask 0
            if len(f) >= 8 and f[1] == "00000000" and f[7] == "00000000":
                try:
                    out.append((int(f[6]), f[0]))
                except ValueError:
                    continue
        return sorted(out)

    def _rssi_dbm(self, iface: str) -> float | None:
        for line in self._read(self.proc_net / "wireless").splitlines()[2:]:
            name, _, rest = line.partition(":")
            if name.strip() == iface:
                f = rest.split()
                try:
                    return float(f[2].rstrip("."))  # status, link quality, signal level (dBm), noise ...
                except (IndexError, ValueError):
                    return None
        return None

    @staticmethod
    def _ipv4(iface: str) -> str:
        if sys.platform != "linux":
            return ""
        import fcntl

        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                packed = fcntl.ioctl(s.fileno(), SIOCGIFADDR, struct.pack("256s", iface[:15].encode()))
            return socket.inet_ntoa(packed[20:24])
        except OSError:
            return ""

    def sample(self) -> LinkStatus:
        wired_up = any(self._is_up(i) for i in self.wired)
        wifi_up = any(self._is_up(i) for i in self.wifi)
        active = next((iface for _, iface in self._default_routes() if self._is_up(iface)), "")
        if active in self.wired:
            info = LinkInfo(type=LinkType.WIRED, ip=self._ipv4(active))
        elif active in self.wifi:
            info = LinkInfo(type=LinkType.WIFI, rssi_dbm=self._rssi_dbm(active), ip=self._ipv4(active))
        else:
            info = LinkInfo(type=LinkType.UNKNOWN, ip=self._ipv4(active) if active else "")
        return LinkStatus(info, wired_up, wifi_up)
