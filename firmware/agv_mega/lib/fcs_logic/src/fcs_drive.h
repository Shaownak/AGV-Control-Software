// Test bot drive gate (env:testbot, docs/testbot.md): WHEEL_DUTY commands -> PWM duty for the two IBT-2
// (BTS7960) H-bridges. Pure logic, unit-tested natively; src/testbot/main.cpp writes the result to the pins.
//
// The output is zero unless the safety monitor allows motion (the "contactor" of the test bot is the IBT-2
// enable pins), and it falls to zero when no WHEEL_DUTY arrived for `cmd_timeout_ms` (independent of the
// Pi heartbeat watchdog). Duty is clamped to +-max_duty_permille and slew-limited so a step command never
// slams the gearbox (the Pi ramps too; this is the backstop).
#pragma once

#include <stdint.h>

namespace fcs {

struct DriveParams {
  uint16_t cmd_timeout_ms = 200;        // no WHEEL_DUTY this long -> zero duty
  int16_t max_duty_permille = 1000;     // hard cap of |duty|
  uint16_t slew_permille_per_s = 2000;  // max duty change rate (0 -> full in 0.5 s)
};

class DriveGate {
 public:
  explicit DriveGate(const DriveParams& p = DriveParams()) : p_(p) {}
  void set_params(const DriveParams& p) { p_ = p; }
  const DriveParams& params() const { return p_; }

  // A decoded WHEEL_DUTY (values already range-checked by the decoder).
  void on_command(uint32_t now_ms, int16_t left_permille, int16_t right_permille);
  // Advances the slew limiter; `enabled` = motion allowed by the safety monitor right now. When not enabled
  // the output is zero immediately (no slew) and the last command is dropped, so motion resumes only after
  // a new command arrives.
  void update(uint32_t now_ms, bool enabled);

  int16_t duty(uint8_t side) const { return out_[side]; }
  bool command_fresh(uint32_t now_ms) const;

 private:
  DriveParams p_;
  bool have_cmd_ = false;
  uint32_t cmd_ms_ = 0;
  int16_t target_[2] = {0, 0};
  int16_t out_[2] = {0, 0};
  bool have_update_ = false;
  uint32_t last_update_ms_ = 0;
  uint32_t slew_carry_ = 0;  // permille*ms not yet applied (keeps slow loops exact)
};

// Duty (permille, signed) -> the two IBT-2 PWM pins (0..255): forward drives RPWM, reverse LPWM, the other 0.
struct BridgePwm {
  uint8_t rpwm;
  uint8_t lpwm;
};
BridgePwm bridge_pwm(int16_t duty_permille, bool invert);

}  // namespace fcs
