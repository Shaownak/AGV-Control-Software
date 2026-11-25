# ROS 2 Jazzy development image for everything under robot/ (amd64 on the dev PC / CI).
# The Pi runtime image (arm64, buildx) is added in P1.3 and shares this base.
#
#   docker compose -f robot/docker/compose.yaml build dev
#   .\scripts\robot.ps1 test
FROM ros:jazzy-ros-base

ARG DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        cmake \
        git \
        python3-colcon-common-extensions \
        python3-pip \
        python3-pytest \
        python3-serial \
        python3-rosdep \
        ros-jazzy-ament-lint-auto \
        ros-jazzy-ament-lint-common \
        ros-jazzy-rmw-zenoh-cpp \
        ros-jazzy-vision-msgs \
        ros-jazzy-navigation2 \
        ros-jazzy-nav2-bringup \
        ros-jazzy-slam-toolbox \
        ros-jazzy-robot-localization \
        ros-jazzy-rplidar-ros \
        ros-jazzy-xacro \
        ros-jazzy-robot-state-publisher \
        ros-jazzy-rmw-fastrtps-cpp \
        ros-jazzy-ros-gz \
        libegl1 \
        libgl1-mesa-dri \
        python3-numpy \
        python3-yaml \
    && rm -rf /var/lib/apt/lists/*

# fleet_api is used by agv_agent's bridge (zenoh-python + msgpack + pydantic, no ROS on the PC side).
COPY fleet_api /opt/fcs/fleet_api
RUN pip3 install --no-cache-dir --break-system-packages "/opt/fcs/fleet_api[zenoh]"

ENV RMW_IMPLEMENTATION=rmw_zenoh_cpp \
    ROS_DOMAIN_ID=0 \
    COLCON_HOME=/ws/.colcon

WORKDIR /ws
COPY robot/docker/dev_entrypoint.sh /usr/local/bin/dev_entrypoint.sh
RUN chmod +x /usr/local/bin/dev_entrypoint.sh
ENTRYPOINT ["/usr/local/bin/dev_entrypoint.sh"]
CMD ["bash"]
