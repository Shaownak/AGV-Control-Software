#!/usr/bin/env bash
# colcon build / test inside the dev container. Usage: colcon.sh build|test
# Runs in Linux only (Docker); Windows users call scripts/robot.ps1.
set -euo pipefail
cd /ws
action="${1:-test}"

colcon build --base-paths /ws/src/robot /ws/src/sim_gazebo --event-handlers console_direct+ --cmake-args -DBUILD_TESTING=ON
if [ "$action" = "test" ]; then
  # ROS setup scripts read unset variables (e.g. COLCON_TRACE), so relax `set -u` while sourcing.
  set +u
  # shellcheck disable=SC1091
  source /ws/install/setup.bash
  set -u
  colcon test --base-paths /ws/src/robot /ws/src/sim_gazebo --event-handlers console_direct+
  colcon test-result --verbose
fi
