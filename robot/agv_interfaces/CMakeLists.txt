cmake_minimum_required(VERSION 3.8)
project(agv_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(builtin_interfaces REQUIRED)
find_package(std_msgs REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(action_msgs REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/AgvState.msg"
  "msg/AgvStatus.msg"
  "msg/BaseStatus.msg"
  "msg/Alarm.msg"
  "msg/HealthCheck.msg"
  "msg/HealthReport.msg"
  "msg/LockAck.msg"
  "msg/MissionProgram.msg"
  "msg/MissionRule.msg"
  "msg/MissionStep.msg"
  "msg/PeerState.msg"
  "msg/RouteGraph.msg"
  "msg/RouteLane.msg"
  "msg/RouteNode.msg"
  "msg/SonarArray.msg"
  "msg/SteeringState.msg"
  "msg/ZoneLockGrant.msg"
  "msg/ZoneLockRelease.msg"
  "msg/ZoneLockRequest.msg"
  "srv/HomeSteering.srv"
  "srv/LoadMission.srv"
  "srv/LoadRouteGraph.srv"
  "srv/RunSelfTest.srv"
  "srv/SetSpeedLimit.srv"
  "srv/SetState.srv"
  "srv/StartMission.srv"
  "action/Calibrate.action"
  "action/Dock.action"
  "action/GoToNode.action"
  DEPENDENCIES builtin_interfaces std_msgs geometry_msgs action_msgs
)

ament_export_dependencies(rosidl_default_runtime)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  # Copyright headers are not used in this repository (license placeholder).
  set(ament_cmake_copyright_FOUND TRUE)
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()
endif()

ament_package()
