#include "fcs_steering.h"

#include <stdlib.h>

namespace fcs {

namespace {
constexpr int64_t kCdegX1000PerDeg = 100000;  // cdeg (1/100 deg) x steps_per_deg_x1000 (1/1000 step)

int32_t div_round(int64_t num, int64_t den) {
  return static_cast<int32_t>(num >= 0 ? (num + den / 2) / den : -((-num + den / 2) / den));
}
}  // namespace

int32_t cdeg_to_steps(int32_t cdeg, int32_t steps_per_deg_x1000) {
  return div_round(static_cast<int64_t>(cdeg) * steps_per_deg_x1000, kCdegX1000PerDeg);
}

int32_t steps_to_cdeg(int32_t steps, int32_t steps_per_deg_x1000) {
  if (steps_per_deg_x1000 <= 0) return 0;
  return div_round(static_cast<int64_t>(steps) * kCdegX1000PerDeg, steps_per_deg_x1000);
}

int16_t clamp_steer(int32_t target_cdeg, int32_t min_cdeg, int32_t max_cdeg, bool& limited) {
  limited = false;
  if (target_cdeg < min_cdeg) {
    limited = true;
    return static_cast<int16_t>(min_cdeg);
  }
  if (target_cdeg > max_cdeg) {
    limited = true;
    return static_cast<int16_t>(max_cdeg);
  }
  return static_cast<int16_t>(target_cdeg);
}

void Homing::start(const HomingParams& p, uint32_t now_ms, int32_t current_steps, bool sensor_active) {
  p_ = p;
  state_ = kSearching;
  started_ms_ = now_ms;
  origin_steps_ = current_steps;
  leg_ = -1;
  prev_sensor_ = sensor_active;
  next_leg();
}

bool Homing::next_leg() {
  ++leg_;
  const int32_t amplitude = (leg_ / 2 + 1) * p_.step_cdeg;
  if (amplitude > p_.search_cdeg) return false;
  negative_leg_ = (leg_ % 2) == 1;
  const int32_t rel = negative_leg_ ? -amplitude : amplitude;
  target_steps_ = origin_steps_ + cdeg_to_steps(rel, p_.steps_per_deg_x1000);
  return true;
}

HomingCommand Homing::leg_command() const {
  HomingCommand c;
  c.move = true;
  c.target_steps = target_steps_;
  c.speed_steps_s = static_cast<float>(labs(cdeg_to_steps(p_.speed_cdeg_s, p_.steps_per_deg_x1000)));
  return c;
}

HomingCommand Homing::update(uint32_t now_ms, bool sensor_active, int32_t current_steps, bool at_target) {
  HomingCommand none;
  if (state_ != kSearching && state_ != kCentering) return none;
  if (now_ms - started_ms_ > p_.timeout_ms) {
    state_ = kFailed;
    none.stop = true;
    return none;
  }
  if (state_ == kSearching) {
    const bool rising = sensor_active && !prev_sensor_;
    prev_sensor_ = sensor_active;
    if (rising && negative_leg_) {
      // Reference found: this position is offset_cdeg; then drive to straight ahead (0).
      HomingCommand c;
      c.stop = true;
      c.set_position = true;
      c.position_steps = cdeg_to_steps(p_.offset_cdeg, p_.steps_per_deg_x1000);
      (void)current_steps;
      state_ = kCentering;
      target_steps_ = 0;
      return c;
    }
    if (at_target && !next_leg()) {
      state_ = kFailed;
      none.stop = true;
      return none;
    }
    return leg_command();
  }
  // Centering
  if (at_target && current_steps == 0) {
    state_ = kDone;
    return none;
  }
  return leg_command();
}

}  // namespace fcs
