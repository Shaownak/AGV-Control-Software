#include "fcs_safety.h"

#include <math.h>
#include <stdlib.h>

namespace fcs {

namespace {
constexpr float kPi = 3.14159265358979f;
constexpr float kCdegPerRad = 18000.0f / kPi;
constexpr int32_t kFullTurnCdeg = 36000;
constexpr uint16_t kSonarNone = 0xFFFF;

int32_t angle_diff_cdeg(int32_t a, int32_t b) {
  int32_t d = (a - b) % kFullTurnCdeg;
  if (d > kFullTurnCdeg / 2) d -= kFullTurnCdeg;
  if (d < -kFullTurnCdeg / 2) d += kFullTurnCdeg;
  return labs(d);
}
}  // namespace

void SafetyMonitor::on_heartbeat(uint32_t now_ms, int16_t vx_mm_s, int16_t vy_mm_s, int16_t wz_mrad_s) {
  have_heartbeat_ = true;
  last_heartbeat_ms_ = now_ms;
  vx_ = vx_mm_s;
  vy_ = vy_mm_s;
  wz_ = wz_mrad_s;
}

void SafetyMonitor::request_enable(bool enable) {
  if (!enable) {
    enable_requested_ = false;
    contactor_ = false;
    return;
  }
  // "MOTION_ENABLE received after the last fault": ignore it while anything would stop us.
  if ((latched_ | (active_ & kStoppingFaults)) == 0 && heartbeat_ok_) enable_requested_ = true;
}

void SafetyMonitor::clear_faults(uint32_t mask) {
  // HOMING_FAILED is cleared by a successful re-home, not by FAULT_CLEAR.
  const uint32_t clearable = mask & kLatchingFaults & ~kFaultHomingFailed & ~causes_;
  latched_ &= ~clearable;
}

bool SafetyMonitor::sonar_blocks(const SafetyInputs& in) const {
  if (!moving_) return false;
  if (!in.sonar_fresh || in.sonar_mm == nullptr) return true;  // cannot see: fail safe
  const float linear = sqrtf(static_cast<float>(vx_) * vx_ + static_cast<float>(vy_) * vy_);
  const bool translating = linear > params_.moving_threshold_mm_s;
  const int32_t travel_cdeg =
      static_cast<int32_t>(lroundf(atan2f(static_cast<float>(vy_), static_cast<float>(vx_)) * kCdegPerRad));
  for (uint8_t i = 0; i < kSafetySonars; ++i) {
    const uint16_t r = in.sonar_mm[i];
    if (r == kSonarNone || r >= params_.sonar_stop_mm) continue;
    // Translating: only sonars facing the direction of travel. Spinning in place: every sonar.
    if (!translating || angle_diff_cdeg(params_.sonar_angle_cdeg[i], travel_cdeg) <= params_.sonar_cone_cdeg) {
      return true;
    }
  }
  return false;
}

void SafetyMonitor::update(const SafetyInputs& in) {
  heartbeat_ok_ = have_heartbeat_ && (in.now_ms - last_heartbeat_ms_) <= kHeartbeatTimeoutMs;
  if (!heartbeat_ok_) {
    vx_ = vy_ = wz_ = 0;  // the commanded velocity is no longer trustworthy
  }
  const float linear = sqrtf(static_cast<float>(vx_) * vx_ + static_cast<float>(vy_) * vy_);
  const float spin_mm_s = fabsf(static_cast<float>(wz_)) * params_.spin_radius_mm / 1000.0f;
  moving_ = linear > params_.moving_threshold_mm_s || spin_mm_s > params_.moving_threshold_mm_s;

  // Battery thresholds with hysteresis.
  if (in.battery_valid) {
    if (in.battery_mv < params_.battery_low_mv) {
      battery_low_ = true;
    } else if (in.battery_mv >= params_.battery_low_mv + params_.battery_hysteresis_mv) {
      battery_low_ = false;
    }
  }

  uint32_t causes = 0;
  if (in.estop_bits & 0x01) causes |= kFaultEstopA;
  if (in.estop_bits & 0x02) causes |= kFaultEstopB;
  if (in.bumper_bits & 0x0F) causes |= kFaultBumper;
  if (sonar_blocks(in)) causes |= kFaultSonarStop;
  if (have_heartbeat_ && !heartbeat_ok_) causes |= kFaultHeartbeatLost;
  if (in.homing_failed) causes |= kFaultHomingFailed;
  if (in.battery_valid && in.battery_mv < params_.battery_critical_mv) causes |= kFaultBatteryCritical;
  // BATTERY_CRITICAL may only be cleared once the voltage is back above the low threshold.
  if ((latched_ & kFaultBatteryCritical) && in.battery_valid && in.battery_mv < params_.battery_low_mv) {
    causes |= kFaultBatteryCritical;
  }
  if (in.battery_fitted && !in.battery_valid) causes |= kFaultBatteryMon;
  if (in.battery_valid && battery_low_) causes |= kFaultBatteryLow;
  if (!in.config_valid) causes |= kFaultConfigInvalid;
  if (!in.imu_ok) causes |= kFaultImu;
  if (in.steer_limited) causes |= kFaultSteerLimit;
  if (in.link_errors) causes |= kFaultLinkErrors;
  causes_ = causes;

  latched_ |= causes & kLatchingFaults;
  if (in.both_homed) latched_ &= ~kFaultHomingFailed;  // cleared by a successful re-home
  active_ = causes & ~kLatchingFaults;

  const bool stop =
      (latched_ & kStoppingFaults) != 0 || (active_ & kStoppingFaults) != 0 || !heartbeat_ok_ || !in.both_homed;
  if (stop) {
    enable_requested_ = false;  // a fresh MOTION_ENABLE is required afterwards
  }
  contactor_ = enable_requested_ && !stop;
}

}  // namespace fcs
