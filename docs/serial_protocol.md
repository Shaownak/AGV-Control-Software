# Pi ↔ Arduino Mega serial protocol (v1)

Link: USB serial (Mega 2560 on-board USB-UART), **1 000 000 baud 8N1**, fallback **115 200** (selected by a
config flag on the Pi and a compile-time option on the Mega). Protocol version: **1**.

## 1. Framing

```
wire:     COBS( packet ) 0x00
packet:   msg_id:u8 | seq:u8 | len:u8 | payload[len] | crc16:u16le
```

- **COBS** (Consistent Overhead Byte Stuffing); `0x00` is the frame delimiter.
- `seq` increments per sender per packet (wraps at 255); receivers count gaps as lost packets.
- `len` = payload length, **max 96 bytes**; max encoded frame ≤ 104 bytes.
- **CRC16-CCITT-FALSE** (poly `0x1021`, init `0xFFFF`, no reflect, xorout `0x0000`) over
  `msg_id | seq | len | payload`, appended little-endian. Check value of ASCII `"123456789"` = `0x29B1`.
- All multi-byte fields are **little-endian**. Signed integers are two's complement.
- Frames with bad CRC, bad length or unknown `msg_id` are dropped and counted (`crc_errors`, `unknown_msgs`).
- Pi → Mega IDs `0x01–0x3F`; Mega → Pi IDs `0x80–0xBF`.

## 2. Pi → Mega (down)

| ID | Name | Payload | When |
|---|---|---|---|
| 0x01 | `HEARTBEAT` | `pi_time_ms:u32, agv_state:u8, vx_mm_s:i16, vy_mm_s:i16, wz_mrad_s:i16` | ≥ 20 Hz (every 50 ms) |
| 0x02 | `STEER_TARGET` | `angle_cdeg[2]:i16` (module 0 = left, 1 = right; centi-degrees, 0 = straight ahead) | on change, ≤ 50 Hz |
| 0x03 | `MOTION_ENABLE` | `enable:u8` (1 = request contactor closed) | on change |
| 0x04 | `LIGHT_STATE` | `pattern:u8, tower_bits:u8` | on change |
| 0x05 | `CONFIG_SET` | `key:u8, value:i32` | at start-up, on change |
| 0x06 | `HOME_REQUEST` | `module_mask:u8` (bit0 left, bit1 right) | on request |
| 0x07 | `FAULT_CLEAR` | `fault_mask:u32` | on operator request |
| 0x08 | `HELLO` | `protocol_version:u8` | on connect, until `HELLO_ACK` |
| 0x09 | `CONFIG_GET` | `key:u8` | on request |
| 0x0A | `WHEEL_DUTY` | `duty_permille[2]:i16` (0 = left, 1 = right side; -1000..1000, + = forward) | **test bot only** (firmware `env:testbot`, docs/testbot.md): on change and every 50 ms; the Mega zeroes the PWM after 200 ms without one. The AGV firmware ignores it. |

The velocity in `HEARTBEAT` is the commanded body velocity; the Mega uses it to decide "moving" and which
sonars face the direction of travel for the sonar stop rule.

## 3. Mega → Pi (up)

| ID | Name | Payload | Rate |
|---|---|---|---|
| 0x81 | `STATUS` | `mega_time_ms:u32, steer_angle_cdeg[2]:i16, homing_state[2]:u8, bumpers:u8, estop_inputs:u8, contactor_closed:u8, fault_bits:u32, crc_errors:u16` | 50 Hz |
| 0x82 | `IMU` | `accel_mg[3]:i16, gyro_cdeg_s[3]:i16, temp_cdeg_c:i16` | 50 Hz |
| 0x83 | `BATTERY` | `voltage_mv:u16, current_ma:i32, power_mw:u32` | 10 Hz |
| 0x84 | `SONAR` | `range_mm[8]:u16` (`0xFFFF` = no echo / out of range) | per full sweep (~4 Hz) |
| 0x85 | `HELLO_ACK` | `protocol_version:u8, fw_major:u8, fw_minor:u8, fw_patch:u8, config_crc:u16` | reply to `HELLO` |
| 0x86 | `CONFIG_VALUE` | `key:u8, value:i32, status:u8` (0 ok, 1 unknown key, 2 out of range, 3 locked while enabled) | reply to `CONFIG_SET` / `CONFIG_GET` |
| 0x87 | `LOG` | `level:u8, text[≤ 95]:char` | events |

**Homing state:** 0 `UNHOMED`, 1 `HOMING`, 2 `HOMED`, 3 `FAILED`.
**Bumpers bits:** bit0 front-left, bit1 front-right, bit2 rear-left, bit3 rear-right (1 = pressed).
**E-stop bits:** bit0 E-stop A, bit1 E-stop B (1 = pressed / chain open).

### Fault bits (`fault_bits`)

| Bit | Name | Latching | Clears when |
|---|---|---|---|
| 0 | `ESTOP_A` | yes | input released **and** `FAULT_CLEAR` |
| 1 | `ESTOP_B` | yes | input released **and** `FAULT_CLEAR` |
| 2 | `BUMPER` | yes | all bumpers released **and** `FAULT_CLEAR` |
| 3 | `SONAR_STOP` | yes | range clear **and** `FAULT_CLEAR` |
| 4 | `HEARTBEAT_LOST` | yes | heartbeats resumed **and** `FAULT_CLEAR` |
| 5 | `HOMING_FAILED` | yes | successful re-home |
| 6 | `STEER_LIMIT` | no | target back inside limits |
| 7 | `IMU_FAIL` | no | IMU responds |
| 8 | `BATTERY_MON_FAIL` | no | INA226 responds |
| 9 | `BATTERY_LOW` | no | voltage above threshold + hysteresis |
| 10 | `BATTERY_CRITICAL` | yes | voltage above low threshold **and** `FAULT_CLEAR` |
| 11 | `CONFIG_INVALID` | no | valid config received |
| 12 | `LINK_ERRORS` | no | CRC error rate below threshold |

## 4. Contactor and watchdog rules (Mega, independent of the Pi)

The contactor MOSFET is **closed only if** `MOTION_ENABLE = 1` was received **after** the last fault and
no latching fault is active and both modules are `HOMED`. It is **opened immediately** when:

1. any E-stop input is active;
2. any bumper is pressed;
3. while moving (`|v| > moving_threshold_mm_s`), a sonar facing the direction of travel reads below
   `sonar_stop_mm`;
4. **no valid `HEARTBEAT` for 200 ms** (`heartbeat_timeout_ms`, not configurable above 200);
5. `BATTERY_CRITICAL`.

After any of these, the contactor stays open until the cause is gone, `FAULT_CLEAR` is received, **and** a
new `MOTION_ENABLE = 1` arrives. The Mega never re-closes the contactor by itself. On watchdog trip the
lights switch to the fault pattern.

Details fixed by the implementation (`firmware/agv_mega/lib/fcs_logic/src/fcs_safety.cpp`, unit-tested):

- A `MOTION_ENABLE = 1` that arrives while any stop condition is active is ignored; so is one that arrives
  before homing finished. Any stop condition (including starting a new homing) withdraws the enable.
- Before the first heartbeat since boot the contactor is open but `HEARTBEAT_LOST` is **not** latched
  (no fault on every power-up). Once heartbeats were seen, a 200 ms gap latches it.
- When heartbeats stop, the last commanded velocity is discarded (treated as standing still).
- "Moving" = `|v| > moving_threshold_mm_s` **or** `|wz| x spin_radius_mm > moving_threshold_mm_s`.
  Translating: only sonars within `sonar_cone_cdeg` of the direction of travel count. Spinning in place:
  every sonar counts. A range of 0 counts as an obstacle (fail safe). If no complete sonar sweep arrived for
  1 s while moving, `SONAR_STOP` is raised (moving blind).
- E-stop and bumper inputs act on the first sample; only their release is debounced (50 ms).
- While an E-stop input is active the stepper drivers are disabled and homing is refused/aborted; while
  heartbeats are missing the steering holds position.
- The Mega's own AVR watchdog (120 ms) resets the MCU if the loop hangs; during reset the contactor pin is
  an input, so the MOSFET gate needs a pull-down (`TODO(hardware)`, see `include/pins.h`).

## 5. Config keys (`CONFIG_SET`)

Values are rejected (status 2) outside the stated range. Keys that move hardware are locked (status 3)
while the contactor is closed. **Required** keys (R) have no trustworthy default: until the Pi has sent
every required key since boot, `CONFIG_INVALID` is set, homing is refused and the contactor stays open.
Cross-key rules: `steer_min_cdeg < steer_max_cdeg`, `battery_critical_mv < battery_low_mv`.
Source of truth: `firmware/agv_mega/lib/fcs_logic/src/fcs_config.cpp`.

| Key | Name | Unit | Default | Range |
|---|---|---|---|---|
| 1 | `steps_per_deg_x1000` (R) | steps/° × 1000 | placeholder 17 778 (`TODO(hardware)`: TB6600 microstep × 200 steps/rev × 4:1 belt / 360) | 1 000 – 1 000 000 |
| 2 | `steer_min_cdeg` (R) | c° | placeholder −9 000 (`TODO(hardware)`: measure cable limit) | −18 000 – 0 |
| 3 | `steer_max_cdeg` (R) | c° | placeholder 9 000 (`TODO(hardware)`) | 0 – 18 000 |
| 4 | `steer_max_rate_cdeg_s` | c°/s | 18 000 | 100 – 72 000 |
| 5 | `steer_max_accel_cdeg_s2` | c°/s² | 36 000 | 100 – 360 000 |
| 6 | `home_offset_cdeg_0` (R) | c° (angle of the sensor edge, left module) | placeholder 0 | −18 000 – 18 000 |
| 7 | `home_offset_cdeg_1` (R) | c° (right module) | placeholder 0 | −18 000 – 18 000 |
| 8 | `sonar_stop_mm` | mm | 250 | 50 – 2 000 |
| 9 | `moving_threshold_mm_s` | mm/s | 20 | 1 – 200 |
| 10 | `battery_low_mv` | mV | 14 000 | 10 000 – 17 000 |
| 11 | `battery_critical_mv` | mV | 13 200 | 10 000 – 17 000 |
| 12 | `home_timeout_ms` | ms | 15 000 | 1 000 – 60 000 |
| 13 | `sonar_max_range_mm` | mm | 4 000 | 500 – 4 000 |
| 14 | `sonar_cone_cdeg` | c° (half-angle around the direction of travel) | 6 000 | 1 000 – 18 000 |
| 15 | `battery_hysteresis_mv` | mV (BATTERY_LOW clears above low + this) | 200 | 0 – 2 000 |
| 16 | `spin_radius_mm` | mm (for the "moving" test while spinning; half diagonal of 600 × 450) | 375 | 50 – 1 000 |
| 17 | `home_speed_cdeg_s` | c°/s | 3 000 | 100 – 18 000 |
| 18 | `home_step_cdeg` | c° (zig-zag search increment) | 1 000 | 100 – 9 000 |
| 19 | `home_search_cdeg` | c° (max search amplitude around the start angle) | 9 000 (`TODO(hardware)`: within the cable range) | 500 – 18 000 |
| 20–27 | `sonar_angle_cdeg_0..7` (R) | c° (mounting direction of each sonar, 0 = forward, CCW) | placeholders 0, 4 500, … 31 500 (`TODO(hardware)`) | 0 – 35 999 |

Homing (`HOME_REQUEST`): each module sweeps an expanding zig-zag around its start angle (±1, ±2, … ×
`home_step_cdeg` up to `home_search_cdeg`) and takes the reference on the sensor's inactive→active edge while
moving in the negative direction, then drives to 0°. Timeout or no edge within the span → `FAILED` /
`HOMING_FAILED`.

Battery thresholds assume 4S LiPo (3.5 V / 3.3 V per cell). `config_crc` in `HELLO_ACK` lets the Pi detect a
stale configuration and resend it.

## 6. Light patterns (`LIGHT_STATE.pattern`)

0 `OFF`, 1 `BOOTING` (white pulse), 2 `IDLE` (solid blue), 3 `RUNNING` (solid green), 4 `MANUAL` (cyan),
5 `PAUSED` (amber slow blink), 6 `CHARGING` (amber breathing), 7 `WARNING` (amber fast blink),
8 `FAULT` (red blink), 9 `ESTOP` (solid red), 10 `HOMING` (white chase).
`tower_bits`: bit0 red, bit1 amber, bit2 green, bit3 buzzer.
The Mega overrides the pattern with `FAULT`/`ESTOP` whenever it opens the contactor.

## 7. Start-up sequence

1. Pi sends `HELLO` every 200 ms until `HELLO_ACK`; checks protocol version (mismatch ⇒ FAULT, no motion).
2. Pi sends all `CONFIG_SET` keys; checks every `CONFIG_VALUE` status and `config_crc`.
3. Pi starts `HEARTBEAT` at 20 Hz and sends `HOME_REQUEST 0x03`.
4. When both modules report `HOMED`, the agent may send `MOTION_ENABLE 1` (an enable sent earlier is ignored).

## 8. Pin map

`TODO(hardware)`: pin assignments come from the wiring diagram (not yet provided). Defined in
`firmware/agv_mega/include/pins.h` as named constants only.
