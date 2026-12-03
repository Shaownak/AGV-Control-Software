# agv_mega — Arduino Mega 2560 firmware

**Purpose:** real-time I/O and the safety backstop of the AGV. Steering steppers (TB6600 via AccelStepper)
with zig-zag homing on the inductive sensors and steering limits; 8 × HC-SR04 round robin (~4 Hz sweep);
4 bumpers; MPU9250 (gyro + accel); INA226 battery monitor; 2 E-stop state inputs; WS2812B strip and
signal tower mirroring the AGV state; and the MOSFET that drives the motor contactor coil. The contactor
opens on bumper, sonar stop distance while moving, E-stop input, battery critical, or Pi heartbeat lost
for 200 ms, independently of the Pi (CLAUDE.md safety rules 1–2). Protocol: `docs/serial_protocol.md`.

## Layout

| Path | Content | Tested |
|---|---|---|
| `lib/fcs_protocol/` | COBS, CRC16-CCITT-FALSE, frames, every message (portable C++) | natively |
| `lib/fcs_logic/` | contactor/fault logic (`fcs_safety`), config store, steering maths + homing, sonar scheduler, debounce, lights, sensor unit conversions | natively |
| `src/` | Arduino glue: main loop, MPU9250/INA226 over I2C, sonar echo timing (port-K pin-change interrupt) | build only — `TODO(hardware)` bench test |
| `include/pins.h` | **proposed** pin map (`TODO(hardware)`), electrical notes | — |
| `include/fw_config.h` | compile-time constants (rates, LED count, INA226 shunt …) | — |
| `test/` | Unity tests: `test_protocol`, `test_safety`, `test_logic` (41 cases) | — |

All decisions live in `lib/` so they run on the PC; `src/` only moves data between hardware and logic.
The loop never calls `delay()`; the only busy-wait is the 10 µs HC-SR04 trigger pulse.

## Build and test (Windows, from the repo root)

```powershell
.\scripts\setup.ps1                     # installs PlatformIO + clang-format into .venv
cd firmware\agv_mega
..\..\.venv\Scripts\pio.exe test -e native     # unit tests on the PC (needs g++, see below)
..\..\.venv\Scripts\pio.exe run -e mega        # firmware for the robot (1 Mbaud)
..\..\.venv\Scripts\pio.exe run -e mega_115200 # same with the 115200 baud fallback
..\..\.venv\Scripts\pio.exe run -e mega -t upload
```

Native tests need a host GCC. On Windows: `winget install --id BrechtSanders.WinLibs.POSIX.UCRT -e --scope user`
(portable, no admin), then open a new terminal. `.\scripts\test.ps1` runs format check, native tests and the
Mega build together.

## Test bot build (`env:testbot`)

`pio run -e testbot -t upload` builds `src/testbot/main.cpp` instead of `src/main.cpp`: a small skid-steer bot with
two IBT-2 (BTS7960) H-bridges (pins in `include/pins_testbot.h`), 115200 baud. It reuses the protocol, the
safety monitor (heartbeat watchdog, latching faults, MOTION_ENABLE) and the config store; the bridges' enable pins
take the contactor's place, and `lib/fcs_logic/fcs_drive` (native-tested) turns `WHEEL_DUTY` into PWM with a
200 ms command timeout. No steering, sonars, bumpers, IMU, battery monitor or lights. Full guide: docs/testbot.md.

## Parameters

- **Runtime (from the Pi, `CONFIG_SET`):** keys 1–27 in `docs/serial_protocol.md` §5. Hardware-dependent keys
  are *required*: until the Pi sends them after boot, `CONFIG_INVALID` keeps the contactor open and homing is
  refused, so placeholder defaults can never move the robot.
- **Compile time:** `include/fw_config.h` (telemetry periods, debounce, LED count/refresh, INA226 shunt and
  current LSB, I2C clock, sonar timing) and `include/pins.h`.

## Before the first power-up (`TODO(hardware)`)

1. Confirm every pin in `include/pins.h` against the wiring; fix polarity constants (E-stop sensing, bumper
   NO/NC, TB6600 ENA).
2. Contactor MOSFET gate **must** have a pull-down so the contactor opens during MCU reset.
3. LJ12A3-4-Z/BX sensors run on 6–36 V: use a level interface to the Mega pins.
4. Set `kInaShuntMohm` and `kLedCount` to the real hardware.
5. Measure steps/deg, steering limits (cable), home offsets and sonar mounting angles; send them from the Pi.

Known limitation: FastLED disables interrupts while writing the strip (~30 µs/LED), which can drop serial
bytes at 1 Mbaud. The strip is only rewritten when the frame changes (≤ 20 Hz) and never while a sonar echo is
being timed; dropped bytes are caught by CRC and the 200 ms watchdog tolerates a lost heartbeat. Measure the
error rate on the bench (`crc_errors` in STATUS).
