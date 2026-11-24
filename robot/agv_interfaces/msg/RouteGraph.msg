# Route graph (docs/route_graph_format.md).
string graph_id
uint32 version
string map_id
string checksum                      # sha256 hex, see route_graph_format.md section 3
RouteNode[] nodes
RouteLane[] lanes
