#!/usr/bin/env bash
# End-to-end agent check in the dev container (Windows: .\scripts\robot.ps1 sim-agent):
# full stack in simulation + agv_agent (fleet API on tcp/0.0.0.0:7448), driven by agent_e2e.py like the PC.
# SIM_MODE=gazebo runs it in Gazebo instead of the 2D simulator. Logs: robot/docker/out/agent_launch.log. Exit code 0 = all steps passed.
set -uo pipefail
OUT=/ws/src/robot/docker/out
DATA=$OUT/e2e_data   # on the host too: config store, maps, navigation.log
mkdir -p "$OUT"
rm -rf "$DATA"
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
if [ "${SIM_MODE:-2d}" = "gazebo" ]; then
  echo "simulator: Gazebo Harmonic (physics, joints, GPU LiDAR)"
  ros2 launch agv_gazebo gazebo.launch.py data_dir:="$DATA" zenoh_listen:=tcp/0.0.0.0:7448 \
    zenoh_multicast:=false video_host:=127.0.0.1 > "$OUT/agent_launch.log" 2>&1 &
else
  echo "simulator: 2D (mock hardware + sim_scan)"
  ros2 launch agv_bringup agv.launch.py sim:=true data_dir:="$DATA" zenoh_listen:=tcp/0.0.0.0:7448 \
    zenoh_multicast:=false video_host:=127.0.0.1 > "$OUT/agent_launch.log" 2>&1 &
fi
LAUNCH=$!
timeout 900 python3 /ws/src/robot/docker/agent_e2e.py tcp/127.0.0.1:7448
rc=$?
echo "--- errors in agent_launch.log:"
grep -E "\[(ERROR|FATAL)\]|process has died|Traceback" "$OUT/agent_launch.log" | cut -c1-200 | sort | uniq -c | sort -rn | head -15
disown -a
kill -INT "$LAUNCH" 2>/dev/null; sleep 8; kill -9 "$LAUNCH" "$ZENOHD" 2>/dev/null
pkill -9 -f navigation.launch.py 2>/dev/null
pkill -9 -f "gz sim" 2>/dev/null
echo "agent_e2e exit=$rc"
exit "$rc"
