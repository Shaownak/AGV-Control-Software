// I2C sensors: MPU9250 (gyro + accel, magnetometer off) and INA226 battery monitor.
#pragma once

#include <stdint.h>

#include "fcs_protocol.h"

namespace hal {

class Mpu9250 {
 public:
  bool begin();              // false if the chip does not answer / wrong WHO_AM_I
  bool read(fcs::Imu& out);  // false on I2C error
  bool ok() const { return ok_; }

 private:
  bool ok_ = false;
};

class Ina226 {
 public:
  bool begin();
  bool read(fcs::Battery& out);
  bool ok() const { return ok_; }

 private:
  bool ok_ = false;
};

}  // namespace hal
