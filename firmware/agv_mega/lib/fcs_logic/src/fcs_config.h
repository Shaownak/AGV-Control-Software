// Runtime configuration set by the Pi over CONFIG_SET (docs/serial_protocol.md section 5).
// Hardware-dependent keys are `required`: until the Pi has sent every one of them since boot, the
// configuration is invalid (CONFIG_INVALID) and the contactor stays open. Defaults for those keys are
// placeholders only.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace fcs {

enum ConfigKey : uint8_t {
  kCfgStepsPerDegX1000 = 1,
  kCfgSteerMinCdeg = 2,
  kCfgSteerMaxCdeg = 3,
  kCfgSteerMaxRateCdegS = 4,
  kCfgSteerMaxAccelCdegS2 = 5,
  kCfgHomeOffsetCdeg0 = 6,
  kCfgHomeOffsetCdeg1 = 7,
  kCfgSonarStopMm = 8,
  kCfgMovingThresholdMmS = 9,
  kCfgBatteryLowMv = 10,
  kCfgBatteryCriticalMv = 11,
  kCfgHomeTimeoutMs = 12,
  kCfgSonarMaxRangeMm = 13,
  kCfgSonarConeCdeg = 14,
  kCfgBatteryHysteresisMv = 15,
  kCfgSpinRadiusMm = 16,
  kCfgHomeSpeedCdegS = 17,
  kCfgHomeStepCdeg = 18,
  kCfgHomeSearchCdeg = 19,
  kCfgSonarAngleCdeg0 = 20,  // .. 27, one per sonar
};

constexpr uint8_t kCfgSonarAngleLast = kCfgSonarAngleCdeg0 + 7;

struct ConfigEntry {
  uint8_t key;
  int32_t min;
  int32_t max;
  int32_t def;
  bool required;             // must be sent by the Pi before motion is allowed
  bool locked_when_enabled;  // rejected while the contactor is closed
};

class ConfigStore {
 public:
  ConfigStore();

  // Returns a ConfigStatus (0 ok, 1 unknown key, 2 out of range, 3 locked while enabled).
  uint8_t set(uint8_t key, int32_t value, bool contactor_closed);
  bool get(uint8_t key, int32_t& value) const;
  int32_t value(uint8_t key) const;  // default if unknown

  // All required keys received since boot and cross-key rules hold.
  bool valid() const;
  // CRC16 over (key u8, value i32 LE) of every entry in table order; lets the Pi detect stale config.
  uint16_t crc() const;

  static const ConfigEntry* entry(uint8_t key);
  static size_t size();

 private:
  static int index_of(uint8_t key);
  int32_t values_[32];
  bool received_[32];
};

}  // namespace fcs
