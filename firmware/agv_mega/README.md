# agv_mega — Arduino Mega 2560 firmware

**Purpose:** real-time I/O and the safety backstop of the AGV: steering steppers (TB6600, AccelStepper)
with inductive homing and range limits, 8 × HC-SR04 round robin, 4 bumpers, MPU9250 (gyro + accel),
INA226 battery monitor, 2 E-stop state inputs, WS2812B strip, signal tower, and the MOSFET that drives
the motor contactor coil. Opens the contactor on bumper, sonar stop distance while moving, E-stop input,
or Pi heartbeat lost for 200 ms — independently of the Pi.

**Protocol:** `docs/serial_protocol.md` (COBS + CRC16, 1 Mbaud, fallback 115200).

**Build / test (native on Windows, PlatformIO):** `pio run -e mega` · `pio test -e native` (Phase 1, P1.1)

**Parameters:** see `include/config.h` (to be created in P1.1); pinout is `TODO(hardware)`.
