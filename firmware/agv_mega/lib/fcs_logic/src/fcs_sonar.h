// Non-blocking round-robin scheduler for the 8 HC-SR04 sonars: trigger one at a time, wait for its echo
// (measured by the pin-change interrupt in the hardware layer) or a timeout, leave a gap against
// cross-talk, move to the next. ~30 ms per sensor => ~4 Hz full sweep.
#pragma once

#include <stdint.h>

namespace fcs {

constexpr uint8_t kSonarCount = 8;
constexpr uint16_t kSonarNoEchoMm = 0xFFFF;

struct SonarParams {
  uint32_t echo_timeout_us = 25000;  // ~4.3 m round trip
  uint32_t gap_us = 5000;            // quiet time between sensors
  uint16_t max_range_mm = 4000;
  uint32_t stale_us = 1000000;  // no completed sweep for this long = stale (safety fail-safe)
};

// Echo pulse width to distance (speed of sound 343 m/s, round trip): mm = us * 0.1715.
uint16_t echo_us_to_mm(uint32_t width_us, uint16_t max_range_mm);

class SonarScheduler {
 public:
  void set_params(const SonarParams& p) { p_ = p; }
  // Call every loop. Returns the sensor index to trigger now, or -1.
  int8_t poll(uint32_t now_us);
  // Echo measured for the active sensor.
  void on_echo(uint8_t index, uint32_t width_us);
  // True while no echo measurement is in progress (safe to disable interrupts, e.g. LED refresh).
  bool idle() const { return state_ != kWaiting; }
  // True once per completed sweep; copies the ranges.
  bool take_sweep(uint16_t out[kSonarCount]);
  const uint16_t* ranges() const { return ranges_; }
  bool fresh(uint32_t now_us) const { return have_sweep_ && (now_us - last_sweep_us_) <= p_.stale_us; }
  int8_t active() const { return state_ == kWaiting ? static_cast<int8_t>(index_) : -1; }

 private:
  enum State : uint8_t { kGap, kWaiting };
  void finish(uint16_t mm, uint32_t now_us);

  SonarParams p_;
  State state_ = kGap;
  uint8_t index_ = 0;
  uint32_t since_us_ = 0;
  bool started_ = false;
  bool echo_done_ = false;
  uint16_t echo_mm_ = kSonarNoEchoMm;
  uint16_t ranges_[kSonarCount] = {kSonarNoEchoMm, kSonarNoEchoMm, kSonarNoEchoMm, kSonarNoEchoMm,
                                   kSonarNoEchoMm, kSonarNoEchoMm, kSonarNoEchoMm, kSonarNoEchoMm};
  uint16_t sweep_[kSonarCount] = {};
  bool sweep_ready_ = false;
  bool have_sweep_ = false;
  uint32_t last_sweep_us_ = 0;
};

}  // namespace fcs
