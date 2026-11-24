// Compile-time firmware constants. Runtime-tunable values come from the Pi (fcs_config.h).
#pragma once

#include <stdint.h>

#ifndef FCS_SERIAL_BAUD
#define FCS_SERIAL_BAUD 1000000UL
#endif

namespace fw {

constexpr uint8_t kVersionMajor = 0;
constexpr uint8_t kVersionMinor = 1;
constexpr uint8_t kVersionPatch = 0;

// Telemetry periods (docs/serial_protocol.md section 3).
constexpr uint32_t kStatusPeriodMs = 20;    // STATUS + IMU at 50 Hz
constexpr uint32_t kBatteryPeriodMs = 100;  // BATTERY at 10 Hz

// Inputs.
constexpr uint16_t kSafetyReleaseMs = 50;  // E-stop / bumper "released" debounce (press acts immediately)

// Link health: more than this many bad frames per second sets LINK_ERRORS.
constexpr uint16_t kLinkErrorsPerSecond = 10;

// LED strip. TODO(hardware): real LED count. FastLED disables interrupts while it writes the strip
// (~30 us per LED), which can drop serial bytes at 1 Mbaud; the frame is only rewritten when it changed,
// at most at kLedRefreshMs, and only while no sonar echo is being timed. Dropped bytes are caught by CRC
// and the 200 ms watchdog tolerates a lost heartbeat.
constexpr uint16_t kLedCount = 30;
constexpr uint8_t kLedBrightness = 128;
constexpr uint32_t kLedRefreshMs = 50;

// INA226 battery monitor. TODO(hardware): shunt value and expected max current of the actual module.
constexpr uint8_t kInaAddress = 0x40;        // A0 = A1 = GND
constexpr uint32_t kInaShuntMohm = 2;        // TODO(hardware)
constexpr uint32_t kInaCurrentLsbUa = 1000;  // 1 mA/bit -> +-32 A range
constexpr uint16_t kInaConfig = 0x4527;      // avg 16, 1.1 ms bus + shunt, continuous

// MPU9250 IMU (gyro + accel only; magnetometer stays off).
constexpr uint8_t kMpuAddress = 0x68;  // AD0 = GND
constexpr uint32_t kI2cClockHz = 400000;
constexpr uint32_t kI2cTimeoutUs = 3000;

// Sonar timing.
constexpr uint32_t kSonarEchoTimeoutUs = 25000;
constexpr uint32_t kSonarGapUs = 5000;
constexpr uint32_t kSonarStaleUs = 1000000;
constexpr uint8_t kSonarTriggerPulseUs = 10;  // HC-SR04 needs a 10 us trigger pulse

}  // namespace fw
