#!/usr/bin/env bash
# Self-driving test bot in simulation (Windows: .\scripts\robot.ps1 sim-testbot-auto, docs/testbot.md section 9):
# full stack in the flat of worlds/flat.yaml with wheels that report 30 % more movement than there is, driven by
# testbot_auto_e2e.py like the PC.  Logs: robot/docker/out/testbot_auto_<part>_*.log.
set -uo pipefail
OUT=/ws/src/robot/docker/out
PART=${1:-all}   # all | drive | stops
DATA=/tmp/testbot_auto
WORLD=/ws/src/robot/agv_bringup/worlds/flat.yaml
mkdir -p "$OUT"; rm -rf "$DATA"
cd /ws
colcon build --base-paths /ws/src/robot /ws/src/sim_gazebo > "$OUT/build.log" 2>&1 || { echo "colcon build failed (see build.log)"; exit 2; }
set +u
# shellcheck disable=SC1091
source /ws/install/setup.bash
set -u
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
export ROS_DOMAIN_ID=$(( 20 + $(hostname -i | awk -F. '{print $4}') % 80 ))   # other simulations on this network must not mix in
ros2 launch agv_bringup agv.launch.py sim:=true robot_type:=testbot lidar:=true autonomy:=true \
  body_length_m:=0.40 body_width_m:=0.32 track_m:=0.255 lidar_x_m:=0.11 lidar_z_m:=0.18 \
  world:="$WORLD" sim_encoder_scale:="${SIM_ENCODER_SCALE:-1.3}" data_dir:="$DATA" \
  zenoh_listen:=tcp/0.0.0.0:7448 zenoh_multicast:=false video_host:=127.0.0.1 > "$OUT/testbot_auto_${PART}_launch.log" 2>&1 &
LAUNCH=$!
timeout 1500 python3 /ws/src/robot/docker/testbot_auto_e2e.py tcp/127.0.0.1:7448 "$WORLD" "$PART"
rc=$?
cp "$DATA/logs/navigation.log" "$OUT/testbot_auto_${PART}_navigation.log" 2>/dev/null
echo "--- errors:"
grep -hE "\[(ERROR|FATAL)\]|process has died|Traceback" "$OUT/testbot_auto_${PART}_launch.log" "$OUT/testbot_auto_${PART}_navigation.log" \
  | sed -E 's/\[[0-9.]+\]//' | cut -c1-180 | sort | uniq -c | sort -rn | head -15
disown -a
kill -INT "$LAUNCH" 2>/dev/null; sleep 5; kill -9 "$LAUNCH" 2>/dev/null
echo "testbot_auto exit=$rc"
exit "$rc"
