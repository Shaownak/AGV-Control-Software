uint8 GO_TO=0
uint8 WAIT_S=1
uint8 WAIT_FOR_SIGNAL=2
uint8 DOCK=3
uint8 CHARGE_UNTIL_PCT=4
uint8 LOOP=5
uint8 type
string target                        # node id (GO_TO, DOCK) or signal name (WAIT_FOR_SIGNAL)
float32 value                        # seconds (WAIT_S), percent (CHARGE_UNTIL_PCT), count (LOOP, 0 = forever)
float32 timeout_s                    # WAIT_FOR_SIGNAL only, 0 = forever
int8 loaded_after                    # -1 = unchanged, 0 = empty, 1 = loaded (for traffic priority)
