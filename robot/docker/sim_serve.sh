#!/usr/bin/env bash
# Serve simulated AGVs (full ROS stack + agv_agent each) to the Windows backend / UI.
# Windows: .\scripts\robot.ps1 sim-serve [-Count N] [-Gazebo]
#   AGV_COUNT=N   number of AGVs (2D simulator; Gazebo serves one). AGV i gets namespace /agv_0i and its fleet API on
#                 tcp/0.0.0.0:(7447+i), published to the host; start the backend with
#                 $env:FCS_ZENOH_CONNECT = "tcp/127.0.0.1:7448,tcp/127.0.0.1:7449,..."; .\scripts\backend.ps1
#   With N > 1 every AGV starts localized on one shared map of the hall (seed_sim), at its own start pose.
#   SIM_MODE=gazebo serves a Gazebo-simulated AGV instead of the 2D simulator.
#   SIM_BATTERY_PCT  start charge of the simulated batteries (default 80; the hall has a dock at (5, 15))
#   START_POSE    one AGV: start pose in the hall 'x,y,yaw' (default: the world's (3, 3, 0))
#   SIM_ARGS      extra launch arguments, e.g. simulated sensor errors for the calibration wizards:
#                 "sim_encoder_scale:=1.05 sim_gyro_bias_rad_s:=0.01 sim_lidar_yaw_error_rad:=0.035"
#   TRAFFIC_MODE  zone locks: solo (default for one AGV: every zone is free) | peer (default for N > 1: the AGVs
#                 coordinate zone locks, following and passing among themselves; roster 1..N)
# rmw_zenoh runs peer-to-peer (no router) like on the AGVs. Data persists in robot/docker/out/serve_data/agv_0i.
# Ctrl+C stops everything.
set -uo pipefail
OUT=/ws/src/robot/docker/out
DATA_ROOT=${FCS_SIM_DATA:-$OUT/serve_data}
COUNT=${AGV_COUNT:-1}
TRAFFIC=${TRAFFIC_MODE:-$([ "$COUNT" -gt 1 ] && echo peer || echo solo)}
ROSTER=$(seq -s, 1 "$COUNT")
BATTERY=${SIM_BATTERY_PCT:-80}   # start charge of the simulated batteries (%)
WORLD=/ws/src/robot/agv_bringup/worlds/hall.yaml
mkdir -p "$OUT" "$DATA_ROOT"
cd /ws
colcon build --base-paths /ws/src/robot /ws/src/sim_gazebo > "$OUT/build.log" 2>&1 || { echo "colcon build failed (see build.log)"; exit 2; }
set +u
# shellcheck disable=SC1091
source /ws/install/setup.bash
set -u
cleanup() { kill -INT $(jobs -p) 2>/dev/null; sleep 5; kill -9 $(jobs -p) 2>/dev/null; pkill -9 -f navigation.launch.py; pkill -9 -f "gz sim"; exit 0; }
trap cleanup INT TERM

if [ "${SIM_MODE:-2d}" = "gazebo" ]; then
  echo "simulator: Gazebo Harmonic, AGV 1 on tcp/0.0.0.0:7448 (log: $OUT/serve_launch.log)"
  ros2 launch agv_gazebo gazebo.launch.py data_dir:="$DATA_ROOT/agv_01" video_host:=127.0.0.1 \
    zenoh_listen:=tcp/0.0.0.0:7448 zenoh_multicast:=false traffic_mode:="$TRAFFIC" > "$OUT/serve_launch.log" 2>&1 &
else
  for i in $(seq 1 "$COUNT"); do
    id2=$(printf "%02d" "$i")
    data="$DATA_ROOT/agv_$id2"
    y=$(( 1 + 2 * i ))   # start poses (3, 3), (3, 5), (3, 7) ... along the free strip of the hall
    pose_arg=""
    if [ "$COUNT" -eq 1 ] && [ -n "${START_POSE:-}" ]; then
      pose_arg="start_pose:=$START_POSE"
    fi
    if [ "$COUNT" -gt 1 ]; then
      ros2 run agv_bringup seed_sim --data "$data" --world "$WORLD" --map-id hall --pose 3.0 "$y" 0.0
      pose_arg="start_pose:=3.0,$y,0.0"
    fi
    port=$(( 7447 + i ))
    mtx=$([ "$i" -eq 1 ] && echo true || echo false)   # one MediaMTX serves every AGV in this container
    echo "simulator: 2D, AGV $i (/agv_$id2) on tcp/0.0.0.0:$port (log: $OUT/serve_agv_$id2.log)"
    ros2 launch agv_bringup agv.launch.py sim:=true agv_id:="$i" data_dir:="$data" $pose_arg \
      zenoh_listen:=tcp/0.0.0.0:$port zenoh_multicast:=false video_host:=127.0.0.1 mediamtx:="$mtx" traffic_mode:="$TRAFFIC" roster:="$ROSTER" sim_battery_pct:="$BATTERY" ${SIM_ARGS:-} \
      > "$OUT/serve_agv_$id2.log" 2>&1 &
    sleep 3
  done
fi
wait
