#!/usr/bin/env bash
# Test bot profile check in the dev container (Windows: .\scripts\robot.ps1 sim-testbot, docs/testbot.md):
# agv.launch.py sim:=true robot_type:=testbot (mock Mega, skid kinematics, no LiDAR fault expected), then
# enable motion and drive with teleop over ROS. Logs: robot/docker/out/testbot_launch.log. Exit 0 = pass.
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
fail=0
check() {  # check NAME CONDITION-TEXT VALUE EXPECTED-REGEX
  if [[ "$3" =~ $4 ]]; then echo "PASS $1: $2"; else echo "FAIL $1: $2 (got: $3)"; fail=1; fi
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
check drive_type "base driver runs skid kinematics" "$(timeout -s KILL 20 ros2 param get $NS/base_driver drive_type 2>&1)" "skid"
check lidar "agent expects no LiDAR" "$(timeout -s KILL 20 ros2 param get $NS/agv_agent lidar_fitted 2>&1)" "False"

allowed=""
for _ in $(seq 1 10); do
  timeout -s KILL 15 ros2 service call $NS/motion_enable std_srvs/srv/SetBool "{data: true}" > /dev/null 2>&1
  sleep 1
  allowed=$(timeout -s KILL 10 ros2 topic echo --once $NS/base_status --field motion_allowed 2>/dev/null | head -1)
  [ "$allowed" = "True" ] && break
done
check enable "motion enabled" "$allowed" "^True$"
# Forward + sideways: sideways must be dropped.
timeout -s KILL 14 ros2 topic pub -r 20 $NS/cmd_vel_teleop geometry_msgs/msg/Twist "{linear: {x: 0.2, y: 0.3}}" > /dev/null 2>&1 &
PUB=$!
sleep 5
odom=$(timeout -s KILL 10 ros2 topic echo --once $NS/odom --field twist.twist.linear 2>&1)
vx=$(echo "$odom" | awk '/^x:/{print $2}')
vy=$(echo "$odom" | awk '/^y:/{print $2}')
check forward "drives forward at ~0.2 m/s" "$vx" "^0\.(1[89]|2[01])"
crab=$(awk -v y="$vy" 'BEGIN { print (y*y < 1e-6) ? "none" : "sideways" }')
check no_crab "no sideways motion (vy $vy)" "$crab" "^none$"
steer=$(timeout -s KILL 10 ros2 topic echo --once $NS/steering_state --field angle_rad 2>&1 | tr '\n' ' ')
check steering "steering stays at 0" "$steer" "^\[0\. +0\.\]"
wait "$PUB"  # only the publisher, not the launch
sleep 1
# Spin in place: left side backwards, right side forwards.
timeout -s KILL 14 ros2 topic pub -r 20 $NS/cmd_vel_teleop geometry_msgs/msg/Twist "{angular: {z: 0.8}}" > /dev/null 2>&1 &
PUB=$!
sleep 5
rpm=$(timeout -s KILL 10 ros2 topic echo --once $NS/steering_state --field wheel_speed_rpm 2>&1 | tr '\n' ' ')
check spin "left wheels backwards, right forwards" "$rpm" "^\[-[0-9.]+ +[0-9.]+\]"
wait "$PUB"  # only the publisher, not the launch
sleep 1  # teleop stopped: dead-man timeout
vx=$(timeout -s KILL 10 ros2 topic echo --once $NS/odom --field twist.twist.linear.x 2>&1 | head -1)
wz=$(timeout -s KILL 10 ros2 topic echo --once $NS/odom --field twist.twist.angular.z 2>&1 | head -1)
still=$(awk -v a="$vx" -v b="$wz" 'BEGIN { print (a*a < 1e-6 && b*b < 1e-6) ? "stopped" : "moving" }')
check deadman "stops when teleop stops (vx $vx, wz $wz)" "$still" "^stopped$"

echo "--- errors in testbot_launch.log:"
grep -E "\[(ERROR|FATAL)\]|process has died" "$OUT/testbot_launch.log" | cut -c1-200 | sort | uniq -c | sort -rn | head -15
disown -a
kill -INT "$LAUNCH" 2>/dev/null; sleep 5; kill -9 "$LAUNCH" 2>/dev/null
echo "testbot_check exit=$fail"
exit "$fail"
