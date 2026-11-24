#include "fcs_io.h"

#include "fcs_safety.h"

namespace fcs {

bool SafetyDebounce::update(bool raw_active, uint32_t now_ms) {
  if (raw_active) {
    active_ = true;
    releasing_ = false;
  } else if (active_) {
    if (!releasing_) {
      releasing_ = true;
      release_start_ms_ = now_ms;
    } else if (now_ms - release_start_ms_ >= release_ms_) {
      active_ = false;
      releasing_ = false;
    }
  }
  return active_;
}

// ------------------------------------------------------------------ lights

uint8_t effective_pattern(uint8_t requested, uint32_t fault_bits, bool ever_heartbeat, bool homing) {
  if (fault_bits & (kFaultEstopA | kFaultEstopB)) return kLightEstop;
  if (fault_bits & (kLatchingFaults & ~kFaultHomingFailed)) return kLightFault;  // incl. watchdog trip
  if (fault_bits & kFaultHomingFailed) return kLightFault;
  if (!ever_heartbeat) return kLightBooting;
  if (homing) return kLightHoming;
  return requested < kLightPatternCount ? requested : static_cast<uint8_t>(kLightWarning);
}

uint8_t effective_tower(uint8_t pattern, uint8_t requested_bits) {
  if (pattern == kLightEstop || pattern == kLightFault) return kTowerRed;
  return requested_bits & (kTowerRed | kTowerAmber | kTowerGreen | kTowerBuzzer);
}

namespace {
constexpr Rgb kOff{0, 0, 0};
constexpr Rgb kWhite{80, 80, 80};
constexpr Rgb kBlue{0, 0, 160};
constexpr Rgb kGreen{0, 160, 0};
constexpr Rgb kCyan{0, 120, 120};
constexpr Rgb kAmber{180, 90, 0};
constexpr Rgb kRed{200, 0, 0};

Rgb scale(Rgb c, uint8_t level) {
  return Rgb{static_cast<uint8_t>(c.r * level / 255), static_cast<uint8_t>(c.g * level / 255),
             static_cast<uint8_t>(c.b * level / 255)};
}

// Triangle wave 0..255 with the given period.
uint8_t triangle(uint32_t now_ms, uint32_t period_ms) {
  const uint32_t phase = now_ms % period_ms;
  const uint32_t half = period_ms / 2;
  const uint32_t v = phase < half ? phase * 255 / half : (period_ms - phase) * 255 / half;
  return static_cast<uint8_t>(v);
}

bool blink(uint32_t now_ms, uint32_t period_ms) {
  return (now_ms % period_ms) < period_ms / 2;
}
}  // namespace

Rgb pattern_color(uint8_t pattern, uint32_t now_ms, uint16_t i, uint16_t n) {
  switch (pattern) {
    case kLightBooting:
      return scale(kWhite, triangle(now_ms, 2000));
    case kLightIdle:
      return kBlue;
    case kLightRunning:
      return kGreen;
    case kLightManual:
      return kCyan;
    case kLightPaused:
      return blink(now_ms, 1600) ? kAmber : kOff;
    case kLightCharging:
      return scale(kAmber, triangle(now_ms, 3000));
    case kLightWarning:
      return blink(now_ms, 400) ? kAmber : kOff;
    case kLightFault:
      return blink(now_ms, 500) ? kRed : kOff;
    case kLightEstop:
      return kRed;
    case kLightHoming: {
      if (n == 0) return kOff;
      const uint16_t head = static_cast<uint16_t>((now_ms / 60) % n);
      return i == head ? kWhite : kOff;
    }
    default:
      return kOff;
  }
}

// ------------------------------------------------------------------ sensor conversions

int16_t mpu_accel_mg(int16_t raw) {
  return static_cast<int16_t>(static_cast<int32_t>(raw) * 1000 / 8192);
}

int16_t mpu_gyro_cdeg_s(int16_t raw) {
  return static_cast<int16_t>(static_cast<int32_t>(raw) * 1000 / 655);  // raw / 65.5 * 100
}

int16_t mpu_temp_cdeg_c(int16_t raw) {
  return static_cast<int16_t>(static_cast<int32_t>(raw) * 10000 / 33387 + 2100);
}

uint16_t ina_bus_mv(uint16_t raw) {
  return static_cast<uint16_t>(static_cast<uint32_t>(raw) * 5 / 4);
}

uint16_t ina_calibration(uint32_t current_lsb_ua, uint32_t shunt_mohm) {
  if (current_lsb_ua == 0 || shunt_mohm == 0) return 0;
  // CAL = 0.00512 / (current_lsb[A] * R_shunt[ohm]) = 5,120,000 / (lsb[uA] * R[mohm])
  const uint32_t cal = 5120000UL / (current_lsb_ua * shunt_mohm);
  return cal > 0x7FFF ? 0 : static_cast<uint16_t>(cal);
}

int32_t ina_current_ma(int16_t raw, uint32_t current_lsb_ua) {
  return static_cast<int32_t>(static_cast<int64_t>(raw) * static_cast<int64_t>(current_lsb_ua) / 1000);
}

uint32_t ina_power_mw(uint16_t raw, uint32_t current_lsb_ua) {
  return static_cast<uint32_t>(static_cast<uint64_t>(raw) * 25ULL * current_lsb_ua / 1000ULL);
}

}  // namespace fcs
