"""P4.1 failure-injection tests: Wi-Fi loss (one / all), PC off and on, Pi reboot mid-mission, Arduino disconnect, a
stale peer. Real agent cores, simulated hardware, no ROS."""

import pytest

from fcs_scenarios.faults import FAULT_CHECKS
from fcs_scenarios.world import WorldParams


@pytest.mark.parametrize("name", list(FAULT_CHECKS))
def test_fault(name: str) -> None:
    run, check = FAULT_CHECKS[name]
    res = run(None)
    assert check(res) == [], res.summary()


@pytest.mark.parametrize("name", ["wifi-one", "pi-reboot"])
def test_fault_with_message_loss(name: str) -> None:
    """The same with 20 % of all peer messages lost on top."""
    run, check = FAULT_CHECKS[name]
    res = run(WorldParams(message_loss=0.2, seed=3))
    assert check(res) == [], res.summary()


def test_world_fault_params_are_validated() -> None:
    with pytest.raises(ValueError):
        WorldParams(mega_heartbeat_timeout_s=0.0)
    with pytest.raises(ValueError):
        WorldParams(pc_heartbeat_s=-1.0)
