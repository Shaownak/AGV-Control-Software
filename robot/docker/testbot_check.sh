#!/usr/bin/env bash
# Test bot profile check in the dev container (Windows: .\scripts\robot.ps1 sim-testbot, docs/testbot.md):
# agv.launch.py sim:=true robot_type:=testbot (mock Mega, skid kinematics, no LiDAR fault expected), then
# enable motion and drive with teleop over ROS; then the same bot with lidar:=true (simulated scan, SLAM, no Nav2).
# Logs: robot/docker/out/testbot_launch.log, testbot_lidar_launch.log. Exit 0 = pass.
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
NS=/agv_01
NODES='ros2 launch|/lib/agv_|robot_state_publisher|ekf_node|mediamtx'
fail=0
check() {  # check NAME CONDITION-TEXT VALUE EXPECTED-REGEX
  if [[ "$3" =~ $4 ]]; then echo "PASS $1: $2"; else echo "FAIL $1: $2 (got: $3)"; fail=1; fi
}
param() {  # param NODE NAME: the ros2 CLI sometimes misses a node on a busy PC, so ask again
  local v=""
  for _ in 1 2 3 4 5; do
    v=$(timeout -s KILL 20 ros2 param get "$NS/$1" "$2" 2>&1)
    [[ "$v" == *"value is"* ]] && break
    sleep 2
  done
  echo "$v"
}
ros2 launch agv_bringup agv.launch.py sim:=true robot_type:=testbot traffic_mode:=solo > "$OUT/testbot_launch.log" 2>&1 &
LAUNCH=$!
state=""
for _ in $(seq 1 30); do  # up to ~2.5 min: handshake + agent boot (slow under Docker on Windows)
  state=$(timeout -s KILL 10 ros2 topic echo --once $NS/status --field state.value 2>/dev/null | head -1)
  [ "$state" = "2" ] && break
  sleep 3
done
check boot "agent booted without a LiDAR fault (state 2 = IDLE)" "$state" "^2$"
check drive_type "base driver runs skid kinematics" "$(param base_driver drive_type)" "skid"
check lidar "agent expects no LiDAR" "$(param agv_agent lidar_fitted)" "False"

allowed=""
for _ in $(seq 1 10); do
  timeout -s KILL 15 ros2 service call $NS/motion_enable std_srvs/srv/SetBool "{data: true}" > /dev/null 2>&1
  sleep 1
  allowed=$(timeout -s KILL 10 ros2 topic echo --once $NS/base_status --field motion_allowed 2>/dev/null | head -1)
  [ "$allowed" = "True" ] && break
done
check enable "motion enabled" "$allowed" "^True$"
# Forward + sideways: sideways must be dropped.
timeout -s KILL 90 ros2 topic pub -r 20 $NS/cmd_vel_teleop geometry_msgs/msg/Twist "{linear: {x: 0.2, y: 0.3}}" > /dev/null 2>&1 &
PUB=$!
for _ in $(seq 1 6); do  # the publisher needs a few seconds to connect and the bot to accelerate
  sleep 3
  odom=$(timeout -s KILL 10 ros2 topic echo --once $NS/odom --field twist.twist.linear 2>&1)
  vx=$(echo "$odom" | awk '/^x:/{print $2}')
  vy=$(echo "$odom" | awk '/^y:/{print $2}')
  [[ "$vx" =~ ^0\.(1[89]|2[01]) ]] && break
done
check forward "drives forward at ~0.2 m/s" "$vx" "^0\.(1[89]|2[01])"
crab=$(awk -v y="$vy" 'BEGIN { print (y*y < 1e-6) ? "none" : "sideways" }')
check no_crab "no sideways motion (vy $vy)" "$crab" "^none$"
steer=$(timeout -s KILL 10 ros2 topic echo --once $NS/steering_state --field angle_rad 2>&1 | tr '\n' ' ')
check steering "steering stays at 0" "$steer" "^\[0\. +0\.\]"
kill "$PUB"; wait "$PUB" 2>/dev/null  # only the publisher, not the launch
sleep 1
# Spin in place: left side backwards, right side forwards.
timeout -s KILL 90 ros2 topic pub -r 20 $NS/cmd_vel_teleop geometry_msgs/msg/Twist "{angular: {z: 0.8}}" > /dev/null 2>&1 &
PUB=$!
for _ in $(seq 1 6); do
  sleep 3
  rpm=$(timeout -s KILL 10 ros2 topic echo --once $NS/steering_state --field wheel_speed_rpm 2>&1 | tr '\n' ' ')
  [[ "$rpm" =~ ^\[-[0-9.]+\ +[0-9.]+\] ]] && break
done
check spin "left wheels backwards, right forwards" "$rpm" "^\[-[0-9.]+ +[0-9.]+\]"
kill "$PUB"; wait "$PUB" 2>/dev/null
sleep 1  # teleop stopped: dead-man timeout
vx=$(timeout -s KILL 10 ros2 topic echo --once $NS/odom --field twist.twist.linear.x 2>&1 | head -1)
wz=$(timeout -s KILL 10 ros2 topic echo --once $NS/odom --field twist.twist.angular.z 2>&1 | head -1)
still=$(awk -v a="$vx" -v b="$wz" 'BEGIN { print (a*a < 1e-6 && b*b < 1e-6) ? "stopped" : "moving" }')
check deadman "stops when teleop stops (vx $vx, wz $wz)" "$still" "^stopped$"

echo "--- errors in testbot_launch.log:"
grep -E "\[(ERROR|FATAL)\]|process has died" "$OUT/testbot_launch.log" | cut -c1-200 | sort | uniq -c | sort -rn | head -15
kill -INT "$LAUNCH" 2>/dev/null
for _ in $(seq 1 20); do pgrep -f "$NODES" > /dev/null || break; sleep 1; done
pkill -9 -f "$NODES"; sleep 2  # a leftover node of the first launch would answer for the second one
check clean_stop "first launch is gone" "$(pgrep -cf "$NODES")" "^0$"

# With a LiDAR: mapping while driving by hand, no Nav2.
check lidar_driver "rplidar_ros has the executable agv.launch.py starts" \
  "$(ros2 pkg executables rplidar_ros | tr '\n' ' ')" "rplidar_composition"
ros2 launch agv_bringup agv.launch.py sim:=true robot_type:=testbot lidar:=true nav_mode:=slam \
  > "$OUT/testbot_lidar_launch.log" 2>&1 &
LAUNCH=$!
state=""
for _ in $(seq 1 30); do
  state=$(timeout -s KILL 10 ros2 topic echo --once $NS/status --field state.value 2>/dev/null | head -1)
  [ "$state" = "2" ] && break
  sleep 3
done
check lidar_boot "agent booted with a LiDAR, without Nav2 (state 2 = IDLE)" "$state" "^2$"
check lidar_fitted "agent expects the LiDAR" "$(param agv_agent lidar_fitted)" "True"
slam=""
for _ in $(seq 1 12); do
  slam=$(timeout -s KILL 10 ros2 topic echo --once --qos-durability transient_local $NS/map --field info.width 2>/dev/null | head -1)
  [ -n "$slam" ] && break
  sleep 3
done
check slam_map "SLAM publishes a map (width in cells)" "$slam" "^[1-9][0-9]*$"
check no_nav2 "Nav2 is not running" "$(timeout -s KILL 20 ros2 node list 2>/dev/null | grep -c bt_navigator)" "^0$"
echo "--- errors in testbot_lidar_launch.log:"
grep -E "\[(ERROR|FATAL)\]|process has died" "$OUT/testbot_lidar_launch.log" | cut -c1-200 | sort | uniq -c | sort -rn | head -15
disown -a
kill -INT "$LAUNCH" 2>/dev/null; sleep 5; kill -9 "$LAUNCH" 2>/dev/null
echo "testbot_check exit=$fail"
exit "$fail"
