# AGV runtime image for the Raspberry Pi 5 (linux/arm64). Build from the repo root on the dev PC:
#   .\scripts\robot.ps1 pi-image            (docker buildx, QEMU emulation; slow the first time)
# Runs on the Pi with robot/docker/pi.compose.yaml (devices, host network, /data volume).
# HailoRT / vision are added in P2.2.

ARG ROS_DISTRO=jazzy

# ---- build stage ----------------------------------------------------------------------------------
FROM ros:${ROS_DISTRO}-ros-base AS build
ARG DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3-colcon-common-extensions \
        ros-jazzy-vision-msgs \
    && rm -rf /var/lib/apt/lists/*
# RPLIDAR driver from Slamtec's release, not apt: the packaged 2.1.0 writes past its buffer when angle_compensate is on
# in a dense scan mode (A2M12 "Sensitivity") and dies on the first scan; 2.1.4 has the bounds check.
ARG RPLIDAR_ROS_VERSION=2.1.4
ARG RPLIDAR_ROS_COMMIT=f0ace62de964af87f8b47f2d91cbd7b5d677f2ca
RUN git clone --quiet --depth 1 --branch "${RPLIDAR_ROS_VERSION}" https://github.com/Slamtec/rplidar_ros.git /rplidar/src/rplidar_ros \
    && test "$(git -C /rplidar/src/rplidar_ros rev-parse HEAD)" = "${RPLIDAR_ROS_COMMIT}" \
    && source /opt/ros/${ROS_DISTRO}/setup.bash && cd /rplidar \
    && colcon build --merge-install --install-base /opt/fcs/ws --cmake-args -DCMAKE_BUILD_TYPE=Release
WORKDIR /ws
COPY robot/agv_interfaces src/agv_interfaces
COPY robot/agv_base_driver src/agv_base_driver
COPY robot/agv_navigation src/agv_navigation
COPY robot/agv_bringup src/agv_bringup
COPY robot/agv_agent src/agv_agent
COPY robot/agv_vision src/agv_vision
COPY robot/agv_route src/agv_route
COPY robot/agv_traffic src/agv_traffic
RUN source /opt/ros/${ROS_DISTRO}/setup.bash \
    && colcon build --merge-install --install-base /opt/fcs/ws --cmake-args -DBUILD_TESTING=OFF

# ---- runtime stage --------------------------------------------------------------------------------
FROM ros:${ROS_DISTRO}-ros-base
ARG DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-o", "pipefail", "-c"]
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3-pip \
        python3-serial \
        python3-numpy \
        python3-yaml \
        ros-jazzy-rmw-zenoh-cpp \
        ros-jazzy-vision-msgs \
        ros-jazzy-navigation2 \
        ros-jazzy-slam-toolbox \
        ros-jazzy-robot-localization \
        ros-jazzy-rplidar-ros \
        ros-jazzy-xacro \
        ros-jazzy-robot-state-publisher \
        python3-opencv \
        ffmpeg \
        curl \
    && rm -rf /var/lib/apt/lists/*
# MediaMTX for on-demand WebRTC video (pinned official release). HailoRT for the AI HAT+: TODO(hardware) - install
# the HailoRT .deb + Python wheel from the Hailo developer zone matching the host driver, and mount /dev/hailo0.
ARG MEDIAMTX_VERSION=1.9.3
RUN arch="$(dpkg --print-architecture)"; case "$arch" in amd64) m=amd64;; arm64) m=arm64v8;; *) exit 1;; esac; \
    curl -fsSL "https://github.com/bluenviron/mediamtx/releases/download/v${MEDIAMTX_VERSION}/mediamtx_v${MEDIAMTX_VERSION}_linux_${m}.tar.gz" \
      | tar -xz -C /usr/local/bin mediamtx
COPY fleet_api /opt/fcs/fleet_api
RUN pip3 install --no-cache-dir --break-system-packages "/opt/fcs/fleet_api[zenoh]"
COPY --from=build /opt/fcs/ws /opt/fcs/ws
# The workspace's rplidar_ros must win over the apt one, with the executable agv.launch.py starts.
RUN source /opt/ros/${ROS_DISTRO}/setup.bash && source /opt/fcs/ws/setup.bash \
    && test "$(ros2 pkg prefix rplidar_ros)" = /opt/fcs/ws \
    && ros2 pkg executables rplidar_ros | grep -qx "rplidar_ros rplidar_composition"
COPY robot/docker/pi_entrypoint.sh /usr/local/bin/pi_entrypoint.sh
RUN chmod +x /usr/local/bin/pi_entrypoint.sh

# Site settings come from the environment (pi.compose.yaml / .env on the Pi).
# rmw_zenoh peer-to-peer between AGVs, no router (agv_bringup/config/rmw_zenoh_peer.json5).
ENV RMW_IMPLEMENTATION=rmw_zenoh_cpp \
    ZENOH_SESSION_CONFIG_URI=/opt/fcs/ws/share/agv_bringup/config/rmw_zenoh_peer.json5 \
    ZENOH_ROUTER_CHECK_ATTEMPTS=-1 \
    ROS_DOMAIN_ID=0 \
    AGV_ID=1 \
    NAV_MODE=localization \
    MAP_YAML="" \
    FCS_DATA=/data
VOLUME ["/data"]
ENTRYPOINT ["/usr/local/bin/pi_entrypoint.sh"]
CMD ["launch"]
