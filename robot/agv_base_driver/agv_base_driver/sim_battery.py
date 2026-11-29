"""Simulated battery for hardware:=mock (2D simulation): drains with time and driving, charges on dock contacts.

The mock Mega reports it like the INA226 would: pack voltage (linear in the state of charge between the base
driver's battery_empty_v and battery_full_v) and current (negative = discharging, positive = charging). Rates are
simulation settings (a full charge in minutes), not pack data.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SimBattery:
    soc_pct: float = 80.0
    empty_mv: int = 13200  # = base driver battery_empty_v
    full_mv: int = 16800  # = base driver battery_full_v
    idle_drain_pct_min: float = 0.05  # standing (electronics)
    drive_drain_pct_min: float = 0.5  # extra at 0.5 m/s, proportional to speed
    charge_pct_min: float = 10.0  # on the dock contacts
    idle_current_ma: int = 800
    drive_current_ma: int = 4000  # extra at 0.5 m/s
    charge_current_ma: int = 5000
    full_speed_m_s: float = 0.5
    charging: bool = False  # dock contacts closed (sim_scan)
    _frac: float = field(default=0.0, init=False, repr=False)  # speed fraction of the last step

    def __post_init__(self) -> None:
        if not 0.0 <= self.soc_pct <= 100.0:
            raise ValueError("soc_pct must be 0..100")
        if not 0 < self.empty_mv < self.full_mv:
            raise ValueError("empty_mv must be below full_mv")
        for name in ("idle_drain_pct_min", "drive_drain_pct_min", "charge_pct_min", "full_speed_m_s"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")

    def step(self, dt_s: float, speed_m_s: float) -> None:
        frac = min(1.0, abs(speed_m_s) / self.full_speed_m_s) if self.full_speed_m_s > 0 else 0.0
        drain = self.idle_drain_pct_min + self.drive_drain_pct_min * frac
        rate = self.charge_pct_min if self.charging else -drain
        self.soc_pct = min(100.0, max(0.0, self.soc_pct + rate * dt_s / 60.0))
        self._frac = frac

    @property
    def voltage_mv(self) -> int:
        return round(self.empty_mv + (self.full_mv - self.empty_mv) * self.soc_pct / 100.0)

    @property
    def current_ma(self) -> int:
        if self.charging and self.soc_pct < 100.0:
            return self.charge_current_ma
        return -round(self.idle_current_ma + self.drive_current_ma * self._frac)
