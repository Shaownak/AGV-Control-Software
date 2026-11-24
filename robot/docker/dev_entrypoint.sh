#!/usr/bin/env bash
# Source ROS 2 and (if built) the workspace overlay, then run the given command.
set -e
# shellcheck disable=SC1091
source /opt/ros/jazzy/setup.bash
if [ -f /ws/install/setup.bash ]; then
  # shellcheck disable=SC1091
  source /ws/install/setup.bash
fi
exec "$@"
