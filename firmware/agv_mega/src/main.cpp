// FCS Arduino Mega 2560 firmware: real-time I/O and the safety backstop of the AGV.
// Non-blocking main loop (no delay()); all decisions live in lib/ (unit-tested natively), this file only
// wires them to the hardware. Spec: docs/serial_protocol.md.
#include <AccelStepper.h>
#include <Arduino.h>
#include <FastLED.h>
#include <Wire.h>
#include <avr/wdt.h>

#include "fcs_config.h"
#include "fcs_io.h"
#include "fcs_protocol.h"
#include "fcs_safety.h"
#include "fcs_sonar.h"
#include "fcs_steering.h"
#include "fw_config.h"
#include "hal_sensors.h"
#include "hal_sonar.h"
#include "pins.h"

using namespace fcs;

namespace {

constexpr uint8_t kModules = 2;
constexpr uint32_t kLinkWindowMs = 1000;

AccelStepper g_stepper[kModules] = {AccelStepper(AccelStepper::DRIVER, pins::kStep[0], pins::kDir[0]),
                                    AccelStepper(AccelStepper::DRIVER, pins::kStep[1], pins::kDir[1])};
Homing g_homing[kModules];
uint8_t g_homing_state[kModules] = {kUnhomed, kUnhomed};
int16_t g_steer_target[kModules] = {0, 0};

ConfigStore g_config;
SafetyMonitor g_safety;
SonarScheduler g_sonar;
hal::Mpu9250 g_mpu;
hal::Ina226 g_ina;
SafetyDebounce g_estop_db[2] = {SafetyDebounce(fw::kSafetyReleaseMs), SafetyDebounce(fw::kSafetyReleaseMs)};
SafetyDebounce g_bumper_db[4] = {SafetyDebounce(fw::kSafetyReleaseMs), SafetyDebounce(fw::kSafetyReleaseMs),
                                 SafetyDebounce(fw::kSafetyReleaseMs), SafetyDebounce(fw::kSafetyReleaseMs)};

FrameDecoder g_decoder;
uint8_t g_tx_seq = 0;
uint16_t g_link_errors_window = 0;
uint32_t g_link_window_start = 0;
uint32_t g_last_errors = 0;
bool g_link_errors = false;

Imu g_imu;
Battery g_battery;
bool g_steer_limited = false;
uint8_t g_light_pattern = kLightBooting;
uint8_t g_tower_bits = 0;

CRGB g_leds[fw::kLedCount];
uint8_t g_last_led_pattern = 0xFF;
uint32_t g_last_led_ms = 0;
bool g_led_dynamic = true;

uint32_t g_next_status_ms = 0;
uint32_t g_next_battery_ms = 0;

// ------------------------------------------------------------------ helpers

bool read_active(uint8_t pin, bool active_low) {
  return (digitalRead(pin) == LOW) == active_low;
}

template <typename Msg>
void send(const Msg& msg) {
  uint8_t frame[kMaxFrame];
  const size_t n = encode_message(msg, g_tx_seq++, frame, sizeof(frame));
  if (n > 0 && static_cast<size_t>(Serial.availableForWrite()) >= n) Serial.write(frame, n);
  // If the TX buffer is full the frame is dropped rather than blocking the loop; the Pi sees the seq gap.
}

void log_msg(uint8_t level, const char* text) {
  Log l;
  l.level = level;
  strncpy(l.text, text, kMaxLogText);
  l.text[kMaxLogText] = '\0';
  send(l);
}

void set_drivers_enabled(bool enabled) {
  for (uint8_t m = 0; m < kModules; ++m) {
    const bool level = pins::kEnableActiveLow ? !enabled : enabled;
    digitalWrite(pins::kEnable[m], level ? HIGH : LOW);
  }
}

float cdeg_s_to_steps_s(int32_t cdeg_s) {
  return static_cast<float>(labs(cdeg_to_steps(cdeg_s, g_config.value(kCfgStepsPerDegX1000))));
}

// Push the current configuration into the logic objects and the stepper drivers.
void apply_config() {
  SafetyParams sp;
  sp.sonar_stop_mm = static_cast<uint16_t>(g_config.value(kCfgSonarStopMm));
  sp.moving_threshold_mm_s = static_cast<uint16_t>(g_config.value(kCfgMovingThresholdMmS));
  sp.battery_low_mv = static_cast<uint16_t>(g_config.value(kCfgBatteryLowMv));
  sp.battery_critical_mv = static_cast<uint16_t>(g_config.value(kCfgBatteryCriticalMv));
  sp.battery_hysteresis_mv = static_cast<uint16_t>(g_config.value(kCfgBatteryHysteresisMv));
  sp.spin_radius_mm = static_cast<uint16_t>(g_config.value(kCfgSpinRadiusMm));
  sp.sonar_cone_cdeg = static_cast<uint16_t>(g_config.value(kCfgSonarConeCdeg));
  for (uint8_t i = 0; i < kSafetySonars; ++i) {
    sp.sonar_angle_cdeg[i] = static_cast<uint16_t>(g_config.value(kCfgSonarAngleCdeg0 + i));
  }
  g_safety.set_params(sp);

  SonarParams so;
  so.echo_timeout_us = fw::kSonarEchoTimeoutUs;
  so.gap_us = fw::kSonarGapUs;
  so.stale_us = fw::kSonarStaleUs;
  so.max_range_mm = static_cast<uint16_t>(g_config.value(kCfgSonarMaxRangeMm));
  g_sonar.set_params(so);

  for (uint8_t m = 0; m < kModules; ++m) {
    if (g_homing_state[m] == kHoming) continue;  // homing sets its own speed
    g_stepper[m].setMaxSpeed(cdeg_s_to_steps_s(g_config.value(kCfgSteerMaxRateCdegS)));
    g_stepper[m].setAcceleration(cdeg_s_to_steps_s(g_config.value(kCfgSteerMaxAccelCdegS2)));
  }
}

HomingParams homing_params(uint8_t module) {
  HomingParams p;
  p.steps_per_deg_x1000 = g_config.value(kCfgStepsPerDegX1000);
  p.speed_cdeg_s = g_config.value(kCfgHomeSpeedCdegS);
  p.step_cdeg = g_config.value(kCfgHomeStepCdeg);
  p.search_cdeg = g_config.value(kCfgHomeSearchCdeg);
  p.offset_cdeg = g_config.value(module == 0 ? kCfgHomeOffsetCdeg0 : kCfgHomeOffsetCdeg1);
  p.timeout_ms = static_cast<uint32_t>(g_config.value(kCfgHomeTimeoutMs));
  return p;
}

bool estop_active() {
  return g_estop_db[0].active() || g_estop_db[1].active();
}

void start_homing(uint8_t mask, uint32_t now) {
  if (!g_config.valid()) {
    log_msg(kLogError, "homing refused: configuration incomplete");
    return;
  }
  if (estop_active()) {
    log_msg(kLogWarning, "homing refused: E-stop active");
    return;
  }
  for (uint8_t m = 0; m < kModules; ++m) {
    if (!(mask & (1u << m))) continue;
    g_homing[m].start(homing_params(m), now, g_stepper[m].currentPosition(),
                      read_active(pins::kHome[m], pins::kHomeActiveLow));
    g_homing_state[m] = kHoming;
  }
}

// ------------------------------------------------------------------ inbound packets

void handle_packet(const Packet& p, uint32_t now) {
  switch (p.id) {
    case kHeartbeat: {
      Heartbeat hb;
      if (decode_message(p, hb)) g_safety.on_heartbeat(now, hb.vx_mm_s, hb.vy_mm_s, hb.wz_mrad_s);
      break;
    }
    case kSteerTarget: {
      SteerTarget st;
      if (!decode_message(p, st)) break;
      bool any_limited = false;
      for (uint8_t m = 0; m < kModules; ++m) {
        bool limited = false;
        g_steer_target[m] =
            clamp_steer(st.angle_cdeg[m], g_config.value(kCfgSteerMinCdeg), g_config.value(kCfgSteerMaxCdeg), limited);
        any_limited = any_limited || limited;
      }
      g_steer_limited = any_limited;
      break;
    }
    case kMotionEnable: {
      MotionEnable me;
      if (decode_message(p, me)) g_safety.request_enable(me.enable == 1);
      break;
    }
    case kLightState: {
      LightState ls;
      if (decode_message(p, ls)) {
        g_light_pattern = ls.pattern;
        g_tower_bits = ls.tower_bits;
      }
      break;
    }
    case kConfigSet: {
      ConfigSet cs;
      if (!decode_message(p, cs)) break;
      ConfigValue cv;
      cv.key = cs.key;
      cv.status = g_config.set(cs.key, cs.value, g_safety.contactor_closed());
      g_config.get(cs.key, cv.value);
      if (cv.status == kCfgOk) apply_config();
      send(cv);
      break;
    }
    case kConfigGet: {
      ConfigGet cg;
      if (!decode_message(p, cg)) break;
      ConfigValue cv;
      cv.key = cg.key;
      cv.status = g_config.get(cg.key, cv.value) ? kCfgOk : kCfgUnknownKey;
      send(cv);
      break;
    }
    case kHomeRequest: {
      HomeRequest hr;
      if (decode_message(p, hr)) start_homing(hr.module_mask, now);
      break;
    }
    case kFaultClear: {
      FaultClear fc;
      if (decode_message(p, fc)) g_safety.clear_faults(fc.fault_mask);
      break;
    }
    case kHello: {
      Hello h;
      if (!decode_message(p, h)) break;
      HelloAck ack;
      ack.fw_major = fw::kVersionMajor;
      ack.fw_minor = fw::kVersionMinor;
      ack.fw_patch = fw::kVersionPatch;
      ack.config_crc = g_config.crc();
      send(ack);
      break;
    }
    default:
      break;  // unknown id: ignored (counted by the Pi through missing replies)
  }
}

void poll_serial(uint32_t now) {
  while (Serial.available() > 0) {
    if (g_decoder.feed(static_cast<uint8_t>(Serial.read()))) handle_packet(g_decoder.packet(), now);
  }
  if (now - g_link_window_start >= kLinkWindowMs) {
    const uint32_t errors = static_cast<uint32_t>(g_decoder.stats().crc_errors) + g_decoder.stats().format_errors;
    g_link_errors_window = static_cast<uint16_t>(errors - g_last_errors);
    g_link_errors = g_link_errors_window > fw::kLinkErrorsPerSecond;
    g_last_errors = errors;
    g_link_window_start = now;
  }
}

// ------------------------------------------------------------------ steering

void update_steering(uint32_t now) {
  const bool hold = estop_active() || !g_safety.heartbeat_ok();
  set_drivers_enabled(!estop_active());
  for (uint8_t m = 0; m < kModules; ++m) {
    AccelStepper& s = g_stepper[m];
    if (g_homing_state[m] == kHoming) {
      if (estop_active()) {
        g_homing[m].reset();
        g_homing_state[m] = kUnhomed;
        s.stop();
        continue;
      }
      const HomingCommand c = g_homing[m].update(now, read_active(pins::kHome[m], pins::kHomeActiveLow),
                                                 s.currentPosition(), s.distanceToGo() == 0);
      if (c.stop) {
        s.setCurrentPosition(s.currentPosition());  // stop dead (homing speed is low)
      }
      if (c.set_position) s.setCurrentPosition(c.position_steps);
      if (c.move) {
        s.setMaxSpeed(c.speed_steps_s);
        s.setAcceleration(c.speed_steps_s * 4.0f);
        s.moveTo(c.target_steps);
      }
      if (g_homing[m].state() == Homing::kDone) {
        g_homing_state[m] = kHomed;
        apply_config();  // restore normal speed/acceleration
      } else if (g_homing[m].state() == Homing::kFailed) {
        g_homing_state[m] = kHomingFailed;
        log_msg(kLogError, m == 0 ? "homing failed: left module" : "homing failed: right module");
      }
    } else if (g_homing_state[m] == kHomed && !hold) {
      s.moveTo(cdeg_to_steps(g_steer_target[m], g_config.value(kCfgStepsPerDegX1000)));
    } else if (hold) {
      s.stop();  // decelerate and hold position
    }
    s.run();
  }
}

// ------------------------------------------------------------------ lights

void update_lights(uint32_t now) {
  const bool homing = g_homing_state[0] == kHoming || g_homing_state[1] == kHoming;
  const uint8_t pattern = effective_pattern(g_light_pattern, g_safety.fault_bits(), g_safety.ever_heartbeat(), homing);
  const uint8_t tower = effective_tower(pattern, g_tower_bits);
  for (uint8_t i = 0; i < 4; ++i) digitalWrite(pins::kTower[i], (tower >> i) & 0x01 ? HIGH : LOW);

  // Static patterns are written once; animated ones at most every kLedRefreshMs, never while a sonar echo
  // is being timed (FastLED disables interrupts).
  g_led_dynamic = pattern != kLightIdle && pattern != kLightRunning && pattern != kLightManual &&
                  pattern != kLightEstop && pattern != kLightOff;
  const bool changed = pattern != g_last_led_pattern;
  if (!changed && (!g_led_dynamic || now - g_last_led_ms < fw::kLedRefreshMs)) return;
  if (!g_sonar.idle()) return;
  for (uint16_t i = 0; i < fw::kLedCount; ++i) {
    const Rgb c = pattern_color(pattern, now, i, fw::kLedCount);
    g_leds[i] = CRGB(c.r, c.g, c.b);
  }
  FastLED.show();
  g_last_led_pattern = pattern;
  g_last_led_ms = now;
}

// ------------------------------------------------------------------ telemetry

void send_status(uint32_t now) {
  Status s;
  s.mega_time_ms = now;
  for (uint8_t m = 0; m < kModules; ++m) {
    s.steer_angle_cdeg[m] =
        static_cast<int16_t>(steps_to_cdeg(g_stepper[m].currentPosition(), g_config.value(kCfgStepsPerDegX1000)));
    s.homing_state[m] = g_homing_state[m];
  }
  for (uint8_t i = 0; i < 4; ++i) s.bumpers |= static_cast<uint8_t>(g_bumper_db[i].active() << i);
  for (uint8_t i = 0; i < 2; ++i) s.estop_inputs |= static_cast<uint8_t>(g_estop_db[i].active() << i);
  s.contactor_closed = g_safety.contactor_closed() ? 1 : 0;
  s.fault_bits = g_safety.fault_bits();
  s.crc_errors = g_decoder.stats().crc_errors;
  send(s);
  send(g_imu);
}

}  // namespace

// ------------------------------------------------------------------ Arduino entry points

void setup() {
  // Contactor open first: the gate pull-down keeps it open during reset (TODO(hardware) in pins.h).
  pinMode(pins::kContactor, OUTPUT);
  digitalWrite(pins::kContactor, LOW);
  wdt_disable();

  for (uint8_t m = 0; m < kModules; ++m) {
    pinMode(pins::kEnable[m], OUTPUT);
    pinMode(pins::kHome[m], INPUT_PULLUP);
  }
  set_drivers_enabled(false);
  for (uint8_t pin : pins::kBumper) pinMode(pin, INPUT_PULLUP);
  for (uint8_t pin : pins::kEstop) pinMode(pin, pins::kEstopActiveLow ? INPUT_PULLUP : INPUT);
  for (uint8_t pin : pins::kTower) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, LOW);
  }

  Serial.begin(FCS_SERIAL_BAUD);
  Wire.begin();
  Wire.setClock(fw::kI2cClockHz);
  Wire.setWireTimeout(fw::kI2cTimeoutUs, true);
  g_mpu.begin();
  g_ina.begin();
  hal::sonar_begin();

  FastLED.addLeds<WS2812B, pins::kLedData, GRB>(g_leds, fw::kLedCount);
  FastLED.setBrightness(fw::kLedBrightness);

  apply_config();
  // Hardware watchdog: if this loop ever hangs, the MCU resets and the contactor pin floats low (open).
  wdt_enable(WDTO_120MS);
}

void loop() {
  wdt_reset();
  const uint32_t now = millis();
  const uint32_t now_us = micros();

  poll_serial(now);

  // Sonars.
  const int8_t trig = g_sonar.poll(now_us);
  if (trig >= 0) hal::sonar_trigger(static_cast<uint8_t>(trig));
  uint8_t echo_idx = 0;
  uint32_t echo_us = 0;
  if (hal::sonar_take_echo(echo_idx, echo_us)) g_sonar.on_echo(echo_idx, echo_us);
  uint16_t sweep[kSonarCount];
  if (g_sonar.take_sweep(sweep)) {
    Sonar msg;
    memcpy(msg.range_mm, sweep, sizeof(msg.range_mm));
    send(msg);
  }

  // Safety inputs (press acts immediately, release is debounced).
  uint8_t estop_bits = 0;
  for (uint8_t i = 0; i < 2; ++i) {
    if (g_estop_db[i].update(read_active(pins::kEstop[i], pins::kEstopActiveLow), now)) estop_bits |= 1u << i;
  }
  uint8_t bumper_bits = 0;
  for (uint8_t i = 0; i < 4; ++i) {
    if (g_bumper_db[i].update(read_active(pins::kBumper[i], pins::kBumperActiveLow), now)) bumper_bits |= 1u << i;
  }

  SafetyInputs in;
  in.now_ms = now;
  in.estop_bits = estop_bits;
  in.bumper_bits = bumper_bits;
  in.sonar_mm = g_sonar.ranges();
  in.sonar_fresh = g_sonar.fresh(now_us);
  in.both_homed = g_homing_state[0] == kHomed && g_homing_state[1] == kHomed;
  in.homing_failed = g_homing_state[0] == kHomingFailed || g_homing_state[1] == kHomingFailed;
  in.config_valid = g_config.valid();
  in.battery_valid = g_ina.ok();
  in.battery_mv = g_battery.voltage_mv;
  in.imu_ok = g_mpu.ok();
  in.steer_limited = g_steer_limited;
  in.link_errors = g_link_errors;
  g_safety.update(in);
  digitalWrite(pins::kContactor, g_safety.contactor_closed() ? HIGH : LOW);

  update_steering(now);

  if (static_cast<int32_t>(now - g_next_status_ms) >= 0) {
    g_next_status_ms = now + fw::kStatusPeriodMs;
    if (!g_mpu.read(g_imu)) g_mpu.begin();  // retry the IMU after an I2C error
    send_status(now);
  }
  if (static_cast<int32_t>(now - g_next_battery_ms) >= 0) {
    g_next_battery_ms = now + fw::kBatteryPeriodMs;
    if (g_ina.read(g_battery) || g_ina.begin()) send(g_battery);
  }

  update_lights(now);
}
