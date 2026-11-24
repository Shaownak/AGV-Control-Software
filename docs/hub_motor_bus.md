# `HubMotorBus` — hub motor interface

The two M0601 direct-drive hub motors (102 mm wheel, 18 V, 115 rpm, built-in FOC driver + encoder) share one
RS485 bus via a USB-RS485 adapter on the Pi (`/dev/agv_rs485`). **The M0601 RS485 command protocol is not
known yet** (`TODO(hardware)`, blocker logged in `progress.md`). All code depends only on this interface.

## 1. Interface (Python, `agv_base_driver/hub_motor_bus.py`)

```python
class MotorFault(IntFlag):
    NONE = 0; OVERCURRENT = 1; OVERVOLTAGE = 2; UNDERVOLTAGE = 4; OVERTEMP = 8
    ENCODER = 16; STALL = 32; COMM_TIMEOUT = 64; UNKNOWN = 128

@dataclass(frozen=True)
class MotorFeedback:
    speed_rpm: float          # signed, + = wheel forward in module frame
    position_rev: float       # accumulated wheel revolutions (signed)
    current_a: float
    faults: MotorFault
    stamp_s: float            # monotonic time of the reading

class HubMotorBus(Protocol):
    def open(self) -> None: ...
    def close(self) -> None: ...
    def enable(self, motor_id: int) -> None: ...
    def disable(self, motor_id: int) -> None: ...
    def set_speed(self, motor_id: int, rpm: float) -> None: ...      # clamped to ±max_rpm
    def get_feedback(self, motor_id: int) -> MotorFeedback: ...
```

- `motor_id`: 0 = left module, 1 = right module (bus addresses mapped in config).
- `set_speed` must clamp to `max_rpm` (default **115**, never above the configured value) and is the only
  way to command motion. Callers send zero on timeout (300 ms manual / 500 ms autonomous).
- `get_feedback` must not block longer than `feedback_timeout_ms`; on timeout it returns the last reading
  with `COMM_TIMEOUT` set.
- Implementations are polled from one thread at `bus_rate_hz` (default 50 Hz per motor).

## 2. Implementations

| Class | Status | Notes |
|---|---|---|
| `MockHubMotorBus` | complete | first-order lag speed model (`tau_s`), integrates position, current ∝ accel + speed, fault injection (`inject_fault(id, fault)`), optional comm drop rate |
| `M0601Bus` | **stub** | raises `NotImplementedError` with `TODO(hardware)` until the protocol document arrives; serial settings placeholders |

## 3. Parameters

| Name | Default | Unit | Validation |
|---|---|---|---|
| `port` | `/dev/agv_rs485` | — | non-empty |
| `baud` | `TODO(hardware)` | baud | > 0 |
| `motor_addresses` | `[1, 2]` (`TODO(hardware)`) | — | two distinct ints |
| `max_rpm` | 115 | rpm | 0 < x ≤ 115 |
| `wheel_diameter_m` | 0.102 | m | > 0 |
| `invert` | `[false, true]` | — | mounting direction per module (`TODO(hardware)`: confirm) |
| `bus_rate_hz` | 50 | Hz | 1–200 |
| `feedback_timeout_ms` | 20 | ms | 1–200 |
| `mock_tau_s` | 0.15 | s | > 0 |

Top speed check: 115 rpm × π × 0.102 m / 60 = **0.614 m/s** wheel surface speed, above the 0.5 m/s fleet
limit — so the configured velocity limit (0.5 m/s ⇒ 93.6 rpm) is what bounds motion, not the motor.

## 4. Questions for the motor vendor (blocker)

Command set and framing (Modbus RTU or proprietary?), baud rate, addressing, speed command units/resolution,
enable/disable, feedback registers (speed, position, current, temperature, fault bits), watchdog/timeout
behaviour inside the motor driver, and braking behaviour on disable.
