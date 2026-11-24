# docs — specifications and runbooks

| Document | Content |
|---|---|
| `architecture.md` | system overview, deployment, data flows, failure behaviour |
| `serial_protocol.md` | Pi <-> Arduino Mega framing, messages, rates, watchdog |
| `hub_motor_bus.md` | `HubMotorBus` interface, mock, M0601 stub |
| `ros_interfaces.md` | `agv_interfaces` msgs / srvs / actions and topic map |
| `route_graph_format.md` | route graph YAML + msg, versioning and checksum |
| `mission_format.md` | mission program YAML + msg |
| `traffic_protocol.md` | peer broadcast, zone-lock leases, following, overtaking |
| `fleet_api.md` | PC <-> AGV fleet API over Zenoh (key expressions, schemas, rates) |
| `backend_api.md` | REST `/api/v1`, WebSocket `/ws/telemetry`, auth and roles |
| `dev_setup_windows.md` | Windows developer setup (native tools + Docker Desktop) |
