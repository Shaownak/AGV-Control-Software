// Small pure helpers for the hardware layer: input debouncing, status lights, sensor unit conversions.
#pragma once

#include <stdint.h>

namespace fcs {

// Safety debouncer: reports "active" immediately, "inactive" only after `release_ms` of stable release.
// Used for E-stop and bumper inputs so a hit is never delayed.
class SafetyDebounce {
 public:
  explicit SafetyDebounce(uint16_t release_ms = 50) : release_ms_(release_ms) {}
  bool update(bool raw_active, uint32_t now_ms);
  bool active() const { return active_; }

 private:
  uint16_t release_ms_;
  bool active_ = false;
  bool releasing_ = false;
  uint32_t release_start_ms_ = 0;
};

// ------------------------------------------------------------------ lights (docs/serial_protocol.md s. 6)

enum LightPattern : uint8_t {
  kLightOff = 0,
  kLightBooting = 1,
  kLightIdle = 2,
  kLightRunning = 3,
  kLightManual = 4,
  kLightPaused = 5,
  kLightCharging = 6,
  kLightWarning = 7,
  kLightFault = 8,
  kLightEstop = 9,
  kLightHoming = 10,
  kLightPatternCount = 11,
};

enum TowerBit : uint8_t { kTowerRed = 1, kTowerAmber = 2, kTowerGreen = 4, kTowerBuzzer = 8 };

struct Rgb {
  uint8_t r, g, b;
};

// The Mega overrides the Pi's pattern for safety states it knows about first.
uint8_t effective_pattern(uint8_t requested, uint32_t fault_bits, bool ever_heartbeat, bool homing);
uint8_t effective_tower(uint8_t pattern, uint8_t requested_bits);
// Colour of LED `i` of `n` at time `now_ms`.
Rgb pattern_color(uint8_t pattern, uint32_t now_ms, uint16_t i, uint16_t n);

// ------------------------------------------------------------------ sensor conversions (datasheet values)

// MPU9250 configured for +-4 g (8192 LSB/g) and +-500 dps (65.5 LSB/dps); temp 333.87 LSB/degC + 21 degC.
int16_t mpu_accel_mg(int16_t raw);
int16_t mpu_gyro_cdeg_s(int16_t raw);
int16_t mpu_temp_cdeg_c(int16_t raw);

// INA226: bus voltage LSB 1.25 mV; current = raw x current_lsb; power = raw x 25 x current_lsb.
uint16_t ina_bus_mv(uint16_t raw);
uint16_t ina_calibration(uint32_t current_lsb_ua, uint32_t shunt_mohm);  // 0 if out of range
int32_t ina_current_ma(int16_t raw, uint32_t current_lsb_ua);
uint32_t ina_power_mw(uint16_t raw, uint32_t current_lsb_ua);

}  // namespace fcs
