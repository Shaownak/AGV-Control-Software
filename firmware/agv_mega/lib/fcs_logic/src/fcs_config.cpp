#include "fcs_config.h"

#include "fcs_cobs.h"

namespace fcs {

namespace {

// TODO(hardware): the defaults of `required` keys are placeholders; the Pi must send measured values.
//   steps/deg = 200 steps/rev x microstepping (TB6600 DIP, unknown) x 4 (belt) / 360 -> 17.778 at 8x.
//   steering limits depend on the hub-motor cable; home offsets and sonar mounting angles are measured.
const ConfigEntry kTable[] = {
    // key                     min      max      default required locked
    {kCfgStepsPerDegX1000, 1000, 1000000, 17778, true, true},
    {kCfgSteerMinCdeg, -18000, 0, -9000, true, true},
    {kCfgSteerMaxCdeg, 0, 18000, 9000, true, true},
    {kCfgSteerMaxRateCdegS, 100, 72000, 18000, false, false},
    {kCfgSteerMaxAccelCdegS2, 100, 360000, 36000, false, false},
    {kCfgHomeOffsetCdeg0, -18000, 18000, 0, true, true},
    {kCfgHomeOffsetCdeg1, -18000, 18000, 0, true, true},
    {kCfgSonarStopMm, 50, 2000, 250, false, false},
    {kCfgMovingThresholdMmS, 1, 200, 20, false, false},
    {kCfgBatteryLowMv, 10000, 17000, 14000, false, false},
    {kCfgBatteryCriticalMv, 10000, 17000, 13200, false, false},
    {kCfgHomeTimeoutMs, 1000, 60000, 15000, false, false},
    {kCfgSonarMaxRangeMm, 500, 4000, 4000, false, false},
    {kCfgSonarConeCdeg, 1000, 18000, 6000, false, false},
    {kCfgBatteryHysteresisMv, 0, 2000, 200, false, false},
    {kCfgSpinRadiusMm, 50, 1000, 375, false, false},  // half diagonal of the 600 x 450 mm chassis
    {kCfgHomeSpeedCdegS, 100, 18000, 3000, false, true},
    {kCfgHomeStepCdeg, 100, 9000, 1000, false, true},
    {kCfgHomeSearchCdeg, 500, 18000, 9000, false, true},
    {kCfgSonarAngleCdeg0 + 0, 0, 35999, 0, true, false},
    {kCfgSonarAngleCdeg0 + 1, 0, 35999, 4500, true, false},
    {kCfgSonarAngleCdeg0 + 2, 0, 35999, 9000, true, false},
    {kCfgSonarAngleCdeg0 + 3, 0, 35999, 13500, true, false},
    {kCfgSonarAngleCdeg0 + 4, 0, 35999, 18000, true, false},
    {kCfgSonarAngleCdeg0 + 5, 0, 35999, 22500, true, false},
    {kCfgSonarAngleCdeg0 + 6, 0, 35999, 27000, true, false},
    {kCfgSonarAngleCdeg0 + 7, 0, 35999, 31500, true, false},
};
constexpr size_t kCount = sizeof(kTable) / sizeof(kTable[0]);
static_assert(kCount <= 32, "ConfigStore arrays are sized for 32 entries");

}  // namespace

ConfigStore::ConfigStore() {
  for (size_t i = 0; i < kCount; ++i) {
    values_[i] = kTable[i].def;
    received_[i] = false;
  }
}

int ConfigStore::index_of(uint8_t key) {
  for (size_t i = 0; i < kCount; ++i) {
    if (kTable[i].key == key) return static_cast<int>(i);
  }
  return -1;
}

const ConfigEntry* ConfigStore::entry(uint8_t key) {
  const int i = index_of(key);
  return i < 0 ? nullptr : &kTable[i];
}

size_t ConfigStore::size() {
  return kCount;
}

uint8_t ConfigStore::set(uint8_t key, int32_t value, bool contactor_closed) {
  const int i = index_of(key);
  if (i < 0) return 1;
  const ConfigEntry& e = kTable[i];
  if (value < e.min || value > e.max) return 2;
  if (e.locked_when_enabled && contactor_closed) return 3;
  values_[i] = value;
  received_[i] = true;
  return 0;
}

bool ConfigStore::get(uint8_t key, int32_t& value) const {
  const int i = index_of(key);
  if (i < 0) return false;
  value = values_[i];
  return true;
}

int32_t ConfigStore::value(uint8_t key) const {
  const int i = index_of(key);
  return i < 0 ? 0 : values_[i];
}

bool ConfigStore::valid() const {
  for (size_t i = 0; i < kCount; ++i) {
    if (kTable[i].required && !received_[i]) return false;
  }
  if (value(kCfgSteerMinCdeg) >= value(kCfgSteerMaxCdeg)) return false;
  if (value(kCfgBatteryCriticalMv) >= value(kCfgBatteryLowMv)) return false;
  return true;
}

uint16_t ConfigStore::crc() const {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < kCount; ++i) {
    const uint32_t v = static_cast<uint32_t>(values_[i]);
    const uint8_t rec[5] = {kTable[i].key, static_cast<uint8_t>(v), static_cast<uint8_t>(v >> 8),
                            static_cast<uint8_t>(v >> 16), static_cast<uint8_t>(v >> 24)};
    crc = crc16_ccitt(rec, sizeof(rec), crc);
  }
  return crc;
}

}  // namespace fcs
