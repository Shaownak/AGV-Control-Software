# agv_interfaces

**Purpose:** ROS 2 messages, services and actions used on the AGVs and between AGVs (`PeerState`, zone
locks). The PC never uses these: `agv_agent` maps them to the fleet API (`fleet_api/`).
Spec: `docs/ros_interfaces.md`.

**Build / test** (Docker dev container, from Windows):
```powershell
.\scripts\robot.ps1 test
```

**Quick check without ROS** (syntax, names, types, deps, CMake list): `python scripts/check_ros_interfaces.py robot/agv_interfaces`

**Parameters:** none (interface-only package).
