#include "fcs_drive.h"

namespace fcs {

namespace {
constexpr int32_t kPwmMax = 255;
constexpr int32_t kPermille = 1000;
constexpr uint32_t kMsPerS = 1000;

int16_t clamp16(int32_t v, int32_t lim) {
  if (v > lim) return static_cast<int16_t>(lim);
  if (v < -lim) return static_cast<int16_t>(-lim);
  return static_cast<int16_t>(v);
}
}  // namespace

void DriveGate::on_command(uint32_t now_ms, int16_t left_permille, int16_t right_permille) {
  have_cmd_ = true;
  cmd_ms_ = now_ms;
  target_[0] = clamp16(left_permille, p_.max_duty_permille);
  target_[1] = clamp16(right_permille, p_.max_duty_permille);
}

bool DriveGate::command_fresh(uint32_t now_ms) const {
  return have_cmd_ && (now_ms - cmd_ms_) <= p_.cmd_timeout_ms;
}

void DriveGate::update(uint32_t now_ms, bool enabled) {
  const uint32_t dt = have_update_ ? now_ms - last_update_ms_ : 0;
  have_update_ = true;
  last_update_ms_ = now_ms;
  if (!enabled) {
    out_[0] = out_[1] = 0;
    have_cmd_ = false;
    target_[0] = target_[1] = 0;
    slew_carry_ = 0;
    return;
  }
  if (!command_fresh(now_ms)) {
    // Stale command: stop now (no slew toward zero; stopping is never rate limited).
    out_[0] = out_[1] = 0;
    target_[0] = target_[1] = 0;
    slew_carry_ = 0;
    return;
  }
  slew_carry_ += dt * p_.slew_permille_per_s;
  const int32_t step = static_cast<int32_t>(slew_carry_ / kMsPerS);
  slew_carry_ -= static_cast<uint32_t>(step) * kMsPerS;
  for (uint8_t i = 0; i < 2; ++i) {
    const int32_t cur = out_[i];
    const int32_t tgt = target_[i];
    // Moving toward zero (braking) is immediate; only growing |duty| or reversing through zero is slewed.
    if ((tgt >= 0 && cur >= 0 && tgt <= cur) || (tgt <= 0 && cur <= 0 && tgt >= cur)) {
      out_[i] = static_cast<int16_t>(tgt);
      continue;
    }
    int32_t next = cur;
    if (tgt > cur) next = (tgt - cur > step) ? cur + step : tgt;
    if (tgt < cur) next = (cur - tgt > step) ? cur - step : tgt;
    // Reversing: first drop to zero at once, then build up again.
    if ((cur > 0 && next < cur && tgt < 0) || (cur < 0 && next > cur && tgt > 0)) next = 0;
    out_[i] = clamp16(next, p_.max_duty_permille);
  }
}

BridgePwm bridge_pwm(int16_t duty_permille, bool invert) {
  int32_t d = invert ? -static_cast<int32_t>(duty_permille) : duty_permille;
  if (d > kPermille) d = kPermille;
  if (d < -kPermille) d = -kPermille;
  const uint8_t level = static_cast<uint8_t>(((d < 0 ? -d : d) * kPwmMax + kPermille / 2) / kPermille);
  BridgePwm out{0, 0};
  if (d > 0) out.rpwm = level;
  if (d < 0) out.lpwm = level;
  return out;
}

}  // namespace fcs
