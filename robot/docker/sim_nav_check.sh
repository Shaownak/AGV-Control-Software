#!/usr/bin/env bash
# Headless navigation acceptance check in the dev container (Windows: .\scripts\robot.ps1 sim-nav):
# full stack with mock hardware + sim LiDAR + SLAM + Nav2 over rmw_zenoh, then drive goals with sim_nav_check.
# Logs: robot/docker/out/ (launch.log, zenohd.log). Exit code 0 = all goals reached within tolerance.
set -uo pipefail
OUT=/ws/src/robot/docker/out
mkdir -p "$OUT"
cd /ws
colcon build --base-paths /ws/src/robot /ws/src/sim_gazebo > "$OUT/build.log" 2>&1 || { echo "colcon build failed (see build.log)"; exit 2; }
set +u
# shellcheck disable=SC1091
source /ws/install/setup.bash
set -u
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
# rmw_zenoh runs peer-to-peer (no router): ZENOH_SESSION_CONFIG_URI from compose.yaml
ZENOHD=
sleep 2
ros2 launch agv_bringup agv.launch.py sim:=true agent:=false nav_mode:=slam > "$OUT/launch.log" 2>&1 &
LAUNCH=$!
sleep 40   # handshake, homing, lifecycle bring-up
echo "--- lifecycle: bt_navigator $(ros2 lifecycle get /agv_01/bt_navigator), slam_toolbox $(ros2 lifecycle get /agv_01/slam_toolbox)"
timeout 400 ros2 run agv_bringup sim_nav_check --ros-args -r __ns:=/agv_01 2>&1 | grep -v "^\s*$"
rc=${PIPESTATUS[0]}
echo "--- map: $(timeout -s KILL 15 ros2 topic echo --once /agv_01/map --field info 2>&1 | grep -E 'width|height' | tr '\n' ' ')"
echo "--- errors in launch.log:"
grep -E "\[(ERROR|FATAL)\]|process has died" "$OUT/launch.log" | cut -c1-200 | sort | uniq -c | sort -rn | head -15
disown -a
kill -INT "$LAUNCH" 2>/dev/null; sleep 5; kill -9 "$LAUNCH" "$ZENOHD" 2>/dev/null
echo "sim_nav_check exit=$rc"
exit "$rc"
