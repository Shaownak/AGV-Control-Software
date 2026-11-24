string name                          # e.g. "lidar", "arduino_link", "hailo", "camera_front"
uint8 OK=0
uint8 WARN=1
uint8 ERROR=2
uint8 STALE=3
uint8 level
string message
float32 value                        # optional metric (Hz, degC, %), NaN = none
