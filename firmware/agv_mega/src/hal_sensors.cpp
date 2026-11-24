#include "hal_sensors.h"

#include <Arduino.h>
#include <Wire.h>

#include "fcs_io.h"
#include "fw_config.h"

namespace hal {

namespace {

// MPU9250 registers (datasheet / register map rev 1.6).
constexpr uint8_t kMpuConfig = 0x1A;
constexpr uint8_t kMpuGyroConfig = 0x1B;
constexpr uint8_t kMpuAccelConfig = 0x1C;
constexpr uint8_t kMpuAccelXoutH = 0x3B;
constexpr uint8_t kMpuPwrMgmt1 = 0x6B;
constexpr uint8_t kMpuWhoAmI = 0x75;
constexpr uint8_t kMpuGyro500Dps = 0x08;
constexpr uint8_t kMpuAccel4G = 0x08;
constexpr uint8_t kMpuDlpf41Hz = 0x03;
constexpr uint8_t kMpuClockPll = 0x01;
constexpr uint8_t kMpuIdMpu9250 = 0x71;
constexpr uint8_t kMpuIdMpu9255 = 0x73;
constexpr uint8_t kMpuBlockLen = 14;

// INA226 registers.
constexpr uint8_t kInaConfigReg = 0x00;
constexpr uint8_t kInaBusVoltage = 0x02;
constexpr uint8_t kInaPower = 0x03;
constexpr uint8_t kInaCurrent = 0x04;
constexpr uint8_t kInaCalibration = 0x05;
constexpr uint8_t kInaManufacturerId = 0xFE;
constexpr uint16_t kInaTiId = 0x5449;

bool write8(uint8_t addr, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool write16(uint8_t addr, uint8_t reg, uint16_t value) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(static_cast<uint8_t>(value >> 8));
  Wire.write(static_cast<uint8_t>(value & 0xFF));
  return Wire.endTransmission() == 0;
}

bool read_block(uint8_t addr, uint8_t reg, uint8_t* out, uint8_t n) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(addr, n) != n) return false;
  for (uint8_t i = 0; i < n; ++i) out[i] = static_cast<uint8_t>(Wire.read());
  return true;
}

bool read16(uint8_t addr, uint8_t reg, uint16_t& value) {
  uint8_t b[2];
  if (!read_block(addr, reg, b, 2)) return false;
  value = static_cast<uint16_t>((b[0] << 8) | b[1]);
  return true;
}

int16_t be16(const uint8_t* p) {
  return static_cast<int16_t>((p[0] << 8) | p[1]);
}

}  // namespace

bool Mpu9250::begin() {
  uint8_t id = 0;
  ok_ = read_block(fw::kMpuAddress, kMpuWhoAmI, &id, 1) && (id == kMpuIdMpu9250 || id == kMpuIdMpu9255) &&
        write8(fw::kMpuAddress, kMpuPwrMgmt1, kMpuClockPll) && write8(fw::kMpuAddress, kMpuConfig, kMpuDlpf41Hz) &&
        write8(fw::kMpuAddress, kMpuGyroConfig, kMpuGyro500Dps) &&
        write8(fw::kMpuAddress, kMpuAccelConfig, kMpuAccel4G);
  return ok_;
}

bool Mpu9250::read(fcs::Imu& out) {
  uint8_t b[kMpuBlockLen];
  if (!read_block(fw::kMpuAddress, kMpuAccelXoutH, b, kMpuBlockLen)) {
    ok_ = false;
    return false;
  }
  for (uint8_t i = 0; i < 3; ++i) out.accel_mg[i] = fcs::mpu_accel_mg(be16(b + 2 * i));
  out.temp_cdeg_c = fcs::mpu_temp_cdeg_c(be16(b + 6));
  for (uint8_t i = 0; i < 3; ++i) out.gyro_cdeg_s[i] = fcs::mpu_gyro_cdeg_s(be16(b + 8 + 2 * i));
  ok_ = true;
  return true;
}

bool Ina226::begin() {
  uint16_t id = 0;
  const uint16_t cal = fcs::ina_calibration(fw::kInaCurrentLsbUa, fw::kInaShuntMohm);
  ok_ = cal != 0 && read16(fw::kInaAddress, kInaManufacturerId, id) && id == kInaTiId &&
        write16(fw::kInaAddress, kInaConfigReg, fw::kInaConfig) && write16(fw::kInaAddress, kInaCalibration, cal);
  return ok_;
}

bool Ina226::read(fcs::Battery& out) {
  uint16_t bus = 0, current = 0, power = 0;
  if (!read16(fw::kInaAddress, kInaBusVoltage, bus) || !read16(fw::kInaAddress, kInaCurrent, current) ||
      !read16(fw::kInaAddress, kInaPower, power)) {
    ok_ = false;
    return false;
  }
  out.voltage_mv = fcs::ina_bus_mv(bus);
  out.current_ma = fcs::ina_current_ma(static_cast<int16_t>(current), fw::kInaCurrentLsbUa);
  out.power_mw = fcs::ina_power_mw(power, fw::kInaCurrentLsbUa);
  ok_ = true;
  return true;
}

}  // namespace hal
