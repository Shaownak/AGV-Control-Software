// Steering axis maths and the homing state machine (pure logic, driven by the main loop).
//
// Homing: the inductive sensor marks a known angle near straight ahead (`offset_cdeg`). Starting from an
// unknown angle, the axis sweeps an expanding zig-zag around its start position (+a, -a, +2a, -2a, ... up to
// `search_cdeg`) so it travels as little as possible, because the steering range is limited by the hub
// motor cable. The reference is taken on the sensor's inactive->active edge while moving in the negative
// direction only, so the reference point is repeatable. Then the axis moves to 0 (straight ahead).
#pragma once

#include <stdint.h>

namespace fcs {

int32_t cdeg_to_steps(int32_t cdeg, int32_t steps_per_deg_x1000);
int32_t steps_to_cdeg(int32_t steps, int32_t steps_per_deg_x1000);
// Clamp a target angle to [min, max]; sets `limited` when clamping happened.
int16_t clamp_steer(int32_t target_cdeg, int32_t min_cdeg, int32_t max_cdeg, bool& limited);

struct HomingParams {
  int32_t steps_per_deg_x1000 = 17778;
  int32_t speed_cdeg_s = 3000;
  int32_t step_cdeg = 1000;
  int32_t search_cdeg = 9000;
  int32_t offset_cdeg = 0;
  uint32_t timeout_ms = 15000;
};

struct HomingCommand {
  bool move = false;  // drive toward target_steps at speed_steps_s
  int32_t target_steps = 0;
  float speed_steps_s = 0.0f;
  bool stop = false;          // stop immediately (edge found / failed)
  bool set_position = false;  // redefine the current position as position_steps
  int32_t position_steps = 0;
};

class Homing {
 public:
  enum State : uint8_t { kIdle = 0, kSearching, kCentering, kDone, kFailed };

  void start(const HomingParams& p, uint32_t now_ms, int32_t current_steps, bool sensor_active);
  HomingCommand update(uint32_t now_ms, bool sensor_active, int32_t current_steps, bool at_target);
  State state() const { return state_; }
  void reset() { state_ = kIdle; }

 private:
  HomingCommand leg_command() const;
  bool next_leg();

  HomingParams p_;
  State state_ = kIdle;
  uint32_t started_ms_ = 0;
  int32_t origin_steps_ = 0;
  int32_t leg_ = 0;  // 0: +a, 1: -a, 2: +2a, 3: -2a, ...
  int32_t target_steps_ = 0;
  bool negative_leg_ = false;
  bool prev_sensor_ = false;
};

}  // namespace fcs
