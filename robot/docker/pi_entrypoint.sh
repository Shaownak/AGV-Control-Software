#!/usr/bin/env bash
# Entrypoint of the Pi runtime image. "launch" (default) starts the AGV stack; anything else is executed
# in the sourced ROS environment (e.g. `docker compose run agv bash`).
set -eo pipefail
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
# shellcheck disable=SC1091
source /opt/fcs/ws/setup.bash

if [ "${1:-launch}" = "launch" ]; then
  shift || true
  # Fleet API (PC link) on a fixed port, so a PC without multicast can list the AGV in zenoh_connect.
  args=("agv_id:=${AGV_ID}" "nav_mode:=${NAV_MODE}" "zenoh_listen:=${FLEET_API_LISTEN:-tcp/0.0.0.0:7447}"
        "robot_type:=${ROBOT_TYPE:-agv}" "lidar_baud:=${LIDAR_BAUD:-256000}")
  if [ -n "${LIDAR:-}" ]; then
    args+=("lidar:=${LIDAR}")
  fi
  if [ -n "${MAP_YAML}" ]; then
    args+=("map:=${MAP_YAML}")
  fi
  if [ -f "${FCS_DATA}/config/base_driver.yaml" ]; then
    args+=("base_params:=${FCS_DATA}/config/base_driver.yaml")   # per-robot measured values
  fi
  if [ -f "${FCS_DATA}/config/launch_args" ]; then   # per-robot launch arguments, e.g. lidar_x_m:=0.11 (# = comment)
    mapfile -t -O "${#args[@]}" args < <(sed 's/#.*//' "${FCS_DATA}/config/launch_args" | tr -s '[:space:]' '\n' | sed '/^$/d')
  fi
  exec ros2 launch agv_bringup agv.launch.py "${args[@]}" "$@"
fi
exec "$@"
