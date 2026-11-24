"""fake_agv: pure-Python simulator of N swerve AGVs speaking the FCS fleet API (no ROS)."""

from .sim_agv import FaultKind, SimAgv, SimParams

__all__ = ["FaultKind", "SimAgv", "SimParams"]
