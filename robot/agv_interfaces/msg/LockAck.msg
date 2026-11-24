# Zone-lock acknowledgement carried in PeerState.acks (docs/traffic_protocol.md section 2).
uint16 agv_id                        # requester being acknowledged
string zone_id
uint32 request_seq
