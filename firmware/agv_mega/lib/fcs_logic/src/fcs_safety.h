// Contactor and fault logic of the Mega (docs/serial_protocol.md section 4, CLAUDE.md safety rules 1-2).
// Pure logic: the main loop feeds inputs and drives the contactor MOSFET from `contactor_closed()`.
//
// The contactor is closed only if MOTION_ENABLE=1 arrived while no stop condition was active (i.e. after
// the last fault), no stop condition is active now, both steering modules are homed, the configuration
// is valid, and heartbeats are arriving. Any stop condition opens it immediately and withdraws the enable
// request, so the Mega never re-closes the contactor by itself.
#pragma once

#include <stdint.h>

namespace fcs {

enum FaultBit : uint32_t {
  kFaultEstopA = 1UL << 0,
  kFaultEstopB = 1UL << 1,
  kFaultBumper = 1UL << 2,
  kFaultSonarStop = 1UL << 3,
  kFaultHeartbeatLost = 1UL << 4,
  kFaultHomingFailed = 1UL << 5,
  kFaultSteerLimit = 1UL << 6,
  kFaultImu = 1UL << 7,
  kFaultBatteryMon = 1UL << 8,
  kFaultBatteryLow = 1UL << 9,
  kFaultBatteryCritical = 1UL << 10,
  kFaultConfigInvalid = 1UL << 11,
  kFaultLinkErrors = 1UL << 12,
};

// Latched until the cause is gone AND the Pi sends FAULT_CLEAR (HOMING_FAILED: until re-homed).
constexpr uint32_t kLatchingFaults = kFaultEstopA | kFaultEstopB | kFaultBumper | kFaultSonarStop |
                                     kFaultHeartbeatLost | kFaultHomingFailed | kFaultBatteryCritical;
// Any of these keeps the contactor open.
constexpr uint32_t kStoppingFaults = kLatchingFaults | kFaultConfigInvalid;

constexpr uint32_t kHeartbeatTimeoutMs = 200;  // rule 2: fixed, not configurable above 200 ms
constexpr uint8_t kSafetySonars = 8;

struct SafetyParams {
  uint16_t sonar_stop_mm = 250;
  uint16_t moving_threshold_mm_s = 20;
  uint16_t battery_low_mv = 14000;
  uint16_t battery_critical_mv = 13200;
  uint16_t battery_hysteresis_mv = 200;
  uint16_t spin_radius_mm = 375;
  uint16_t sonar_cone_cdeg = 6000;  // half-angle around the direction of travel
  uint16_t sonar_angle_cdeg[kSafetySonars] = {0, 4500, 9000, 13500, 18000, 22500, 27000, 31500};
};

struct SafetyInputs {
  uint32_t now_ms = 0;
  uint8_t estop_bits = 0;              // bit0 A, bit1 B (1 = pressed / chain open)
  uint8_t bumper_bits = 0;             // bit0..3 (1 = pressed)
  const uint16_t* sonar_mm = nullptr;  // kSafetySonars ranges, 0xFFFF = no echo
  bool sonar_fresh = true;             // false if the sonar sweep stalled
  bool both_homed = false;
  bool homing_failed = false;
  bool config_valid = false;
  bool battery_fitted = true;  // false on the test bot (no INA226): no BATTERY_MON fault for a missing monitor
  bool battery_valid = false;
  uint16_t battery_mv = 0;
  bool imu_ok = true;
  bool steer_limited = false;
  bool link_errors = false;
};

class SafetyMonitor {
 public:
  void set_params(const SafetyParams& p) { params_ = p; }
  const SafetyParams& params() const { return params_; }

  void on_heartbeat(uint32_t now_ms, int16_t vx_mm_s, int16_t vy_mm_s, int16_t wz_mrad_s);
  // MOTION_ENABLE. Enabling only takes effect if no stop condition is active right now.
  void request_enable(bool enable);
  // FAULT_CLEAR: clears latched bits in `mask` whose cause is gone.
  void clear_faults(uint32_t mask);
  void update(const SafetyInputs& in);

  bool contactor_closed() const { return contactor_; }
  uint32_t fault_bits() const { return latched_ | active_; }
  bool heartbeat_ok() const { return heartbeat_ok_; }
  bool ever_heartbeat() const { return have_heartbeat_; }
  bool moving() const { return moving_; }

 private:
  bool sonar_blocks(const SafetyInputs& in) const;

  SafetyParams params_;
  uint32_t latched_ = 0;
  uint32_t active_ = 0;  // non-latched bits whose cause is present now
  uint32_t causes_ = 0;  // raw causes of the last update (for clear_faults)
  bool enable_requested_ = false;
  bool contactor_ = false;
  bool have_heartbeat_ = false;
  bool heartbeat_ok_ = false;
  uint32_t last_heartbeat_ms_ = 0;
  int16_t vx_ = 0, vy_ = 0, wz_ = 0;
  bool moving_ = false;
  bool battery_low_ = false;
};

}  // namespace fcs
