# Published on /fleet/locks/request; repeated at 2 Hz as lease renewal.
builtin_interfaces/Time stamp
uint16 agv_id
string zone_id
bool loaded
uint32 request_seq
float32 lease_s                      # default 1.5
