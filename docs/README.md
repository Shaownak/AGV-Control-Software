# docs — specifications and runbooks

## For people running a site (P4.5)

| Document | For | Content |
|---|---|---|
| `operator_manual.md` | operators, shift leads | safety, the screens, missions, manual drive, what to do when something goes wrong, Replay |
| `engineer_guide.md` | site engineers | install PC and AGVs, commission a site (roster, map, routes, missions, rules, calibration), recovery, updates, backups, troubleshooting |
| `hardware_bringup.md` | engineers, per AGV | checklist from inspection over the Arduino bench test and the safety-chain sign-off to release into the fleet |
| `pilot_test_plan.md` | pilot lead, safety officer | scope, entry criteria, test cases with pass criteria, metrics, incidents, exit criteria |

Installation and packaging: [../deploy/README.md](../deploy/README.md).

## Specifications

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
