"""Battery policy on the AGV (P3.4): when to go and charge by itself, and when not to start new work.

Mission programs have their own `charge_below_pct` rule (checked at step boundaries by the runner). This policy
covers the AGV without a mission: an idle AGV whose battery drops below `auto_charge_below_pct` reserves the
nearest free charger, docks and charges to `auto_charge_resume_pct`, then stays there.

It never moves an AGV that a person may be working at: motion must be enabled and nothing may have happened for
`auto_charge_quiet_s` (no E-stop, fault, manual control, pause or operator command). An AGV released from an
E-stop therefore never drives off by itself right away (safety rule 4 spirit).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BatteryParams:
    auto_charge: bool = True  # go and charge without a mission
    auto_charge_below_pct: float = 25.0  # idle and below this -> charge
    auto_charge_resume_pct: float = 80.0  # charge up to this
    auto_charge_quiet_s: float = 60.0  # idle, motion enabled and nothing happened for this long first
    min_start_pct: float = 10.0  # below this, missions are refused (goto to a charger stays allowed)

    def __post_init__(self) -> None:
        if not 0.0 < self.auto_charge_below_pct < self.auto_charge_resume_pct <= 100.0:
            raise ValueError("need 0 < auto_charge_below_pct < auto_charge_resume_pct <= 100")
        if not 0.0 <= self.min_start_pct < self.auto_charge_below_pct:
            raise ValueError("min_start_pct must be below auto_charge_below_pct")
        if not self.auto_charge_quiet_s > 0:
            raise ValueError("auto_charge_quiet_s must be > 0")


def wants_auto_charge(p: BatteryParams, *, now: float, idle: bool, motion_enabled: bool, battery_pct: float,
                      quiet_since: float, docked_charging: bool, has_charger: bool) -> bool:
    """Start an automatic charging run now?"""
    if not p.auto_charge or not idle or not motion_enabled or not has_charger:
        return False
    if battery_pct <= 0.0:  # unknown (no battery reading yet)
        return False
    if docked_charging:
        return False  # already on a charger
    return battery_pct < p.auto_charge_below_pct and now - quiet_since >= p.auto_charge_quiet_s
