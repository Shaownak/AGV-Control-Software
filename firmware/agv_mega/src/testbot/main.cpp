// FCS test bot firmware (env:testbot, docs/testbot.md): Arduino Mega 2560 driving two IBT-2 (BTS7960)
// H-bridges of a 4-wheel skid-steer bot. Same serial protocol, safety monitor and config store as the AGV
// firmware; the steering, sonars, bumpers, IMU, battery monitor and lights of the AGV are not fitted.
//
// Safety (CLAUDE.md rules 1-3): the bridges are enabled only while the safety monitor would close the AGV's
// contactor (MOTION_ENABLE after the last fault, Pi heartbeat within 200 ms, config valid, E-stop not
// pressed), and the PWM falls to zero when no WHEEL_DUTY arrived for 200 ms. A stop always latches until
// FAULT_CLEAR + MOTION_ENABLE from the Pi. The hardware watchdog resets the MCU (EN pins float -> pull-downs
// switch the bridges off) if this loop ever hangs. Non-blocking loop, no delay().
#include <Arduino.h>
#include <avr/wdt.h>

#include "fcs_config.h"
#include "fcs_drive.h"
#include "fcs_io.h"
#include "fcs_protocol.h"
#include "fcs_safety.h"
#include "fw_config.h"
#include "pins_testbot.h"

using namespace fcs;

namespace {

constexpr uint32_t kLinkWindowMs = 1000;
constexpr uint32_t kLedSlowMs = 500;
constexpr uint32_t kLedFastMs = 100;
constexpr bool kInvert[2] = {false, false};  // direction is set on the Pi (motor_invert); keep false here

ConfigStore g_config;
SafetyMonitor g_safety;
DriveGate g_drive;
SafetyDebounce g_estop_db(fw::kSafetyReleaseMs);
uint16_t g_no_sonar[kSafetySonars];

FrameDecoder g_decoder;
uint8_t g_tx_seq = 0;
uint32_t g_link_window_start = 0;
uint32_t g_last_errors = 0;
bool g_link_errors = false;

uint32_t g_next_status_ms = 0;
BridgePwm g_written[2] = {{0, 0}, {0, 0}};
bool g_enable_written = false;

template <typename Msg>
void send(const Msg& msg) {
  uint8_t frame[kMaxFrame];
  const size_t n = encode_message(msg, g_tx_seq++, frame, sizeof(frame));
  if (n > 0 && static_cast<size_t>(Serial.availableForWrite()) >= n) Serial.write(frame, n);
}

void log_msg(uint8_t level, const char* text) {
  Log l;
  l.level = level;
  strncpy(l.text, text, kMaxLogText);
  l.text[kMaxLogText] = '\0';
  send(l);
}

void apply_config() {
  SafetyParams sp;
  sp.moving_threshold_mm_s = static_cast<uint16_t>(g_config.value(kCfgMovingThresholdMmS));
  sp.spin_radius_mm = static_cast<uint16_t>(g_config.value(kCfgSpinRadiusMm));
  g_safety.set_params(sp);
}

void write_outputs(bool enabled) {
  if (enabled != g_enable_written || !enabled) {
    // Disable first, so the bridges are off before any PWM change when stopping.
    for (uint8_t s = 0; s < 2; ++s) digitalWrite(tb_pins::kEnable[s], enabled ? HIGH : LOW);
    g_enable_written = enabled;
  }
  for (uint8_t s = 0; s < 2; ++s) {
    const BridgePwm pwm = enabled ? bridge_pwm(g_drive.duty(s), kInvert[s]) : BridgePwm{0, 0};
    if (pwm.rpwm != g_written[s].rpwm || pwm.lpwm != g_written[s].lpwm) {
      // Never drive both inputs at once: lower the one that turns off first.
      if (pwm.rpwm == 0) analogWrite(tb_pins::kRpwm[s], 0);
      if (pwm.lpwm == 0) analogWrite(tb_pins::kLpwm[s], 0);
      if (pwm.rpwm != 0) analogWrite(tb_pins::kRpwm[s], pwm.rpwm);
      if (pwm.lpwm != 0) analogWrite(tb_pins::kLpwm[s], pwm.lpwm);
      g_written[s] = pwm;
    }
  }
}

void handle_packet(const Packet& p, uint32_t now) {
  switch (p.id) {
    case kHeartbeat: {
      Heartbeat hb;
      if (decode_message(p, hb)) g_safety.on_heartbeat(now, hb.vx_mm_s, hb.vy_mm_s, hb.wz_mrad_s);
      break;
    }
    case kWheelDuty: {
      WheelDuty wd;
      if (decode_message(p, wd)) g_drive.on_command(now, wd.duty_permille[0], wd.duty_permille[1]);
      break;
    }
    case kMotionEnable: {
      MotionEnable me;
      if (decode_message(p, me)) g_safety.request_enable(me.enable == 1);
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
      log_msg(kLogInfo, "testbot firmware: skid drive on 2 x IBT-2, no steering");
      break;
    }
    default:
      break;  // STEER_TARGET, HOME_REQUEST, LIGHT_STATE: nothing fitted on the test bot
  }
}

void poll_serial(uint32_t now) {
  while (Serial.available() > 0) {
    if (g_decoder.feed(static_cast<uint8_t>(Serial.read()))) handle_packet(g_decoder.packet(), now);
  }
  if (now - g_link_window_start >= kLinkWindowMs) {
    const uint32_t errors = static_cast<uint32_t>(g_decoder.stats().crc_errors) + g_decoder.stats().format_errors;
    g_link_errors = (errors - g_last_errors) > fw::kLinkErrorsPerSecond;
    g_last_errors = errors;
    g_link_window_start = now;
  }
}

void update_led(uint32_t now) {
  bool on = true;
  if (!g_safety.contactor_closed()) {
    const bool fault = (g_safety.fault_bits() & kStoppingFaults) != 0 || !g_safety.heartbeat_ok();
    on = ((now / (fault ? kLedFastMs : kLedSlowMs)) & 1u) != 0;
  }
  digitalWrite(tb_pins::kStatusLed, on ? HIGH : LOW);
}

void send_status(uint32_t now) {
  Status s;
  s.mega_time_ms = now;
  s.homing_state[0] = s.homing_state[1] = kHomed;  // no steering: always "homed", angle 0
  s.estop_inputs = g_estop_db.active() ? 0x01 : 0x00;
  s.contactor_closed = g_safety.contactor_closed() ? 1 : 0;
  s.fault_bits = g_safety.fault_bits();
  s.crc_errors = g_decoder.stats().crc_errors;
  send(s);
}

}  // namespace

void setup() {
  // Bridges off first (the EN pull-downs hold them off during reset).
  for (uint8_t s = 0; s < 2; ++s) {
    pinMode(tb_pins::kEnable[s], OUTPUT);
    digitalWrite(tb_pins::kEnable[s], LOW);
    pinMode(tb_pins::kRpwm[s], OUTPUT);
    pinMode(tb_pins::kLpwm[s], OUTPUT);
    analogWrite(tb_pins::kRpwm[s], 0);
    analogWrite(tb_pins::kLpwm[s], 0);
  }
  wdt_disable();
  if (tb_pins::kEstopFitted) pinMode(tb_pins::kEstop, INPUT_PULLUP);
  pinMode(tb_pins::kStatusLed, OUTPUT);
  for (uint16_t& r : g_no_sonar) r = kSonarNoEcho;

  Serial.begin(FCS_SERIAL_BAUD);
  apply_config();
  wdt_enable(WDTO_120MS);
}

void loop() {
  wdt_reset();
  const uint32_t now = millis();
  poll_serial(now);

  const bool estop_raw = tb_pins::kEstopFitted && digitalRead(tb_pins::kEstop) == HIGH;
  const bool estop = g_estop_db.update(estop_raw, now);

  SafetyInputs in;
  in.now_ms = now;
  in.estop_bits = estop ? 0x01 : 0x00;
  in.sonar_mm = g_no_sonar;  // no sonars fitted: never a sonar stop
  in.sonar_fresh = true;
  in.both_homed = true;  // no steering
  in.config_valid = g_config.valid();
  in.battery_fitted = false;
  in.imu_ok = true;  // no IMU fitted
  in.link_errors = g_link_errors;
  g_safety.update(in);

  const bool enabled = g_safety.contactor_closed();
  g_drive.update(now, enabled);
  write_outputs(enabled);

  if (static_cast<int32_t>(now - g_next_status_ms) >= 0) {
    g_next_status_ms = now + fw::kStatusPeriodMs;
    send_status(now);
  }
  update_led(now);
}
