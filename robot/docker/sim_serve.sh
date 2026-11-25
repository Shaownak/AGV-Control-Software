#!/usr/bin/env bash
# Serve one simulated AGV (full ROS stack + agv_agent) to the Windows backend / UI. Windows: .\scripts\robot.ps1 sim-serve
# The agent listens for the fleet API on tcp/0.0.0.0:7448 (published to the host); start the backend with
#   $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448"; .\scripts\backend.ps1
# SIM_MODE=gazebo serves a Gazebo-simulated AGV instead of the 2D simulator.
# Data (config store, maps, navigation.log) persists in robot/docker/out/serve_data. Ctrl+C stops everything.
set -uo pipefail
OUT=/ws/src/robot/docker/out
DATA=${FCS_SIM_DATA:-$OUT/serve_data}
AGV_ID=${AGV_ID:-1}
mkdir -p "$OUT" "$DATA"
cd /ws
colcon build --base-paths /ws/src/robot /ws/src/sim_gazebo > "$OUT/build.log" 2>&1 || { echo "colcon build failed (see build.log)"; exit 2; }
set +u
# shellcheck disable=SC1091
source /ws/install/setup.bash
set -u
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
ros2 run rmw_zenoh_cpp rmw_zenohd > "$OUT/zenohd.log" 2>&1 &
sleep 2
echo "AGV $AGV_ID: fleet API on tcp/0.0.0.0:7448, data in $DATA, launch log in $OUT/serve_launch.log"
trap 'kill -INT %2 2>/dev/null; sleep 5; kill -9 %1 %2 2>/dev/null; pkill -9 -f navigation.launch.py; pkill -9 -f "gz sim"; exit 0' INT TERM
if [ "${SIM_MODE:-2d}" = "gazebo" ]; then
  echo "simulator: Gazebo Harmonic (one AGV, agv_01)"
  ros2 launch agv_gazebo gazebo.launch.py data_dir:="$DATA" \
    zenoh_listen:=tcp/0.0.0.0:7448 zenoh_multicast:=false > "$OUT/serve_launch.log" 2>&1 &
else
  echo "simulator: 2D (mock hardware + sim_scan)"
  ros2 launch agv_bringup agv.launch.py sim:=true agv_id:="$AGV_ID" data_dir:="$DATA" \
    zenoh_listen:=tcp/0.0.0.0:7448 zenoh_multicast:=false > "$OUT/serve_launch.log" 2>&1 &
fi
wait
