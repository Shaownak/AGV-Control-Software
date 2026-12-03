// Native unit tests: config store, steering maths + homing (simulated axis), sonar scheduler, debounce,
// lights, sensor conversions.
#include <math.h>
#include <stdlib.h>
#include <unity.h>

#include "fcs_config.h"
#include "fcs_drive.h"
#include "fcs_io.h"
#include "fcs_safety.h"
#include "fcs_sonar.h"
#include "fcs_steering.h"

using namespace fcs;

void setUp() {}
void tearDown() {}

// ------------------------------------------------------------------ config

static void send_required(ConfigStore& c) {
  for (size_t k = 0; k < 64; ++k) {
    const ConfigEntry* e = ConfigStore::entry(static_cast<uint8_t>(k));
    if (e != nullptr && e->required) TEST_ASSERT_EQUAL(0, c.set(e->key, e->def, false));
  }
}

static void test_config_ranges_and_locks() {
  ConfigStore c;
  TEST_ASSERT_EQUAL(1, c.set(99, 0, false));                       // unknown key
  TEST_ASSERT_EQUAL(2, c.set(kCfgSonarStopMm, 10, false));         // below min 50
  TEST_ASSERT_EQUAL(2, c.set(kCfgSonarStopMm, 3000, false));       // above max 2000
  TEST_ASSERT_EQUAL(0, c.set(kCfgSonarStopMm, 300, true));         // not locked
  TEST_ASSERT_EQUAL(3, c.set(kCfgStepsPerDegX1000, 20000, true));  // locked while contactor closed
  TEST_ASSERT_EQUAL(300, c.value(kCfgSonarStopMm));
}

static void test_config_valid_needs_required_keys() {
  ConfigStore c;
  TEST_ASSERT_FALSE(c.valid());  // nothing received since boot
  send_required(c);
  TEST_ASSERT_TRUE(c.valid());
  // Cross-key rules.
  TEST_ASSERT_EQUAL(0, c.set(kCfgSteerMinCdeg, 0, false));
  TEST_ASSERT_EQUAL(0, c.set(kCfgSteerMaxCdeg, 0, false));
  TEST_ASSERT_FALSE(c.valid());
  TEST_ASSERT_EQUAL(0, c.set(kCfgSteerMaxCdeg, 9000, false));
  TEST_ASSERT_TRUE(c.valid());
  TEST_ASSERT_EQUAL(0, c.set(kCfgBatteryCriticalMv, 14500, false));  // above low threshold
  TEST_ASSERT_FALSE(c.valid());
}

static void test_config_crc_tracks_values() {
  ConfigStore a, b;
  TEST_ASSERT_EQUAL_HEX16(a.crc(), b.crc());
  b.set(kCfgSonarStopMm, 260, false);
  TEST_ASSERT_NOT_EQUAL(a.crc(), b.crc());
  a.set(kCfgSonarStopMm, 260, false);
  TEST_ASSERT_EQUAL_HEX16(a.crc(), b.crc());
}

// ------------------------------------------------------------------ steering maths

static void test_steps_conversion() {
  const int32_t spd = 17778;                          // 17.778 steps/deg
  TEST_ASSERT_EQUAL(1600, cdeg_to_steps(9000, spd));  // 90 deg
  TEST_ASSERT_EQUAL(-1600, cdeg_to_steps(-9000, spd));
  TEST_ASSERT_EQUAL(0, cdeg_to_steps(0, spd));
  TEST_ASSERT_INT_WITHIN(1, 9000, steps_to_cdeg(1600, spd));
  for (int32_t a = -18000; a <= 18000; a += 777) {
    TEST_ASSERT_INT_WITHIN(6, a, steps_to_cdeg(cdeg_to_steps(a, spd), spd));  // within one step
  }
}

static void test_clamp_steer() {
  bool limited = false;
  TEST_ASSERT_EQUAL(4500, clamp_steer(4500, -9000, 9000, limited));
  TEST_ASSERT_FALSE(limited);
  TEST_ASSERT_EQUAL(9000, clamp_steer(12000, -9000, 9000, limited));
  TEST_ASSERT_TRUE(limited);
  TEST_ASSERT_EQUAL(-9000, clamp_steer(-30000, -9000, 9000, limited));
  TEST_ASSERT_TRUE(limited);
}

// ------------------------------------------------------------------ homing on a simulated axis

namespace {
struct Axis {
  // Physical angle (cdeg) is what the sensor sees; the stepper only knows its step counter.
  float phys_cdeg;
  int32_t steps = 0;
  int32_t target = 0;
  float speed = 0;  // steps/s
  float frac = 0;
  int32_t spd1000;
  int32_t edge_hi;  // sensor active for phys in [edge_hi - width, edge_hi]
  int32_t width;

  bool sensor() const { return phys_cdeg <= edge_hi && phys_cdeg >= edge_hi - width; }

  void apply(const HomingCommand& c) {
    if (c.stop) {
      target = steps;
      frac = 0;
    }
    if (c.set_position) steps = target = c.position_steps;
    if (c.move) {
      target = c.target_steps;
      speed = c.speed_steps_s;
    }
  }

  void advance(float dt_s) {
    if (steps == target) return;
    frac += speed * dt_s;
    while (frac >= 1.0f && steps != target) {
      frac -= 1.0f;
      const int32_t dir = target > steps ? 1 : -1;
      steps += dir;
      phys_cdeg += dir * 100000.0f / static_cast<float>(spd1000);
    }
  }
};

Homing::State run_homing(Axis& ax, const HomingParams& p, uint32_t max_ms) {
  Homing h;
  uint32_t t = 0;
  h.start(p, t, ax.steps, ax.sensor());
  while (t < max_ms) {
    const HomingCommand c = h.update(t, ax.sensor(), ax.steps, ax.steps == ax.target);
    ax.apply(c);
    if (h.state() == Homing::kDone || h.state() == Homing::kFailed) break;
    ax.advance(0.001f);
    ++t;
  }
  return h.state();
}

HomingParams params() {
  HomingParams p;
  p.steps_per_deg_x1000 = 17778;
  p.speed_cdeg_s = 3000;
  p.step_cdeg = 1000;
  p.search_cdeg = 9000;
  p.offset_cdeg = 500;  // sensor edge is 5 deg left of straight ahead
  p.timeout_ms = 60000;
  return p;
}
}  // namespace

static void test_homing_finds_reference_from_various_starts() {
  const float starts[] = {0.0f, 2500.0f, -4000.0f, 7000.0f, -8000.0f, 300.0f /* starts on the sensor */};
  for (float start : starts) {
    Axis ax{start, 0, 0, 0, 0, 17778, 500, 400};
    TEST_ASSERT_EQUAL(Homing::kDone, run_homing(ax, params(), 120000));
    TEST_ASSERT_EQUAL(0, ax.steps);
    // Ends straight ahead within a few steps (1 ms polling at 30 deg/s, 5.6 cdeg per step).
    TEST_ASSERT_FLOAT_WITHIN(15.0f, 0.0f, ax.phys_cdeg);
  }
}

static void test_homing_stays_within_search_span() {
  Axis ax{0.0f, 0, 0, 0, 0, 17778, 20000, 100};  // sensor out of reach
  float max_dev = 0;
  Homing h;
  uint32_t t = 0;
  HomingParams p = params();
  h.start(p, t, ax.steps, ax.sensor());
  while (t < 200000 && h.state() == Homing::kSearching) {
    ax.apply(h.update(t, ax.sensor(), ax.steps, ax.steps == ax.target));
    ax.advance(0.001f);
    max_dev = fmaxf(max_dev, fabsf(ax.phys_cdeg));
    ++t;
  }
  TEST_ASSERT_EQUAL(Homing::kFailed, h.state());
  TEST_ASSERT_TRUE(max_dev <= p.search_cdeg + 10);  // never beyond the configured search span
}

static void test_homing_timeout() {
  Axis ax{0.0f, 0, 0, 0, 0, 17778, 20000, 100};
  HomingParams p = params();
  p.timeout_ms = 2000;
  TEST_ASSERT_EQUAL(Homing::kFailed, run_homing(ax, p, 10000));
}

// ------------------------------------------------------------------ sonar scheduler

static void test_echo_conversion() {
  TEST_ASSERT_EQUAL(1715, echo_us_to_mm(10000, 4000));  // 10 ms -> 1.715 m
  TEST_ASSERT_EQUAL(0, echo_us_to_mm(0, 4000));
  TEST_ASSERT_EQUAL_HEX16(kSonarNoEchoMm, echo_us_to_mm(24000, 4000));  // 4.1 m > max range
  TEST_ASSERT_EQUAL_HEX16(kSonarNoEchoMm, echo_us_to_mm(4000000000UL, 4000));
}

static void test_sonar_round_robin_and_timeout() {
  SonarScheduler s;
  SonarParams p;
  s.set_params(p);
  uint32_t t = 0;
  uint16_t sweep[kSonarCount];
  int triggered[kSonarCount] = {};
  int order[kSonarCount];
  int n = 0;
  while (!s.take_sweep(sweep) && t < 2000000) {
    const int8_t idx = s.poll(t);
    if (idx >= 0) {
      ++triggered[idx];
      order[n++] = idx;
      TEST_ASSERT_FALSE(s.idle());
      if (idx != 5) s.on_echo(static_cast<uint8_t>(idx), static_cast<uint32_t>(1000 * (idx + 1)));  // 5: no echo
    }
    t += 100;
  }
  TEST_ASSERT_EQUAL(kSonarCount, n);
  for (int i = 0; i < kSonarCount; ++i) {
    TEST_ASSERT_EQUAL(i, order[i]);
    TEST_ASSERT_EQUAL(1, triggered[i]);
  }
  TEST_ASSERT_EQUAL(172, sweep[0]);  // 1000 us
  TEST_ASSERT_EQUAL_HEX16(kSonarNoEchoMm, sweep[5]);
  TEST_ASSERT_TRUE(s.fresh(t));
  // Full sweep at roughly 4 Hz or faster.
  TEST_ASSERT_TRUE(t < 300000);
  TEST_ASSERT_FALSE(s.fresh(t + p.stale_us + 1));
}

static void test_sonar_ignores_late_echo() {
  SonarScheduler s;
  uint32_t t = 0;
  int8_t idx = -1;
  while (idx < 0) idx = s.poll(t += 100);
  s.on_echo(static_cast<uint8_t>(idx + 1), 500);  // echo from the wrong sensor
  t += 100;
  s.poll(t);
  TEST_ASSERT_FALSE(s.idle());  // still waiting for the right one
}

// ------------------------------------------------------------------ debounce, lights, conversions

static void test_safety_debounce() {
  SafetyDebounce d(50);
  TEST_ASSERT_TRUE(d.update(true, 0));  // immediate on press
  TEST_ASSERT_TRUE(d.update(false, 10));
  TEST_ASSERT_TRUE(d.update(false, 59));
  TEST_ASSERT_TRUE(d.update(true, 60));  // bounce restarts the release timer
  TEST_ASSERT_TRUE(d.update(false, 70));
  TEST_ASSERT_TRUE(d.update(false, 119));
  TEST_ASSERT_FALSE(d.update(false, 120));
}

static void test_light_overrides() {
  TEST_ASSERT_EQUAL(kLightEstop, effective_pattern(kLightRunning, kFaultEstopA, true, false));
  TEST_ASSERT_EQUAL(kLightFault, effective_pattern(kLightRunning, kFaultHeartbeatLost, true, false));
  TEST_ASSERT_EQUAL(kLightBooting, effective_pattern(kLightRunning, 0, false, false));
  TEST_ASSERT_EQUAL(kLightHoming, effective_pattern(kLightIdle, 0, true, true));
  TEST_ASSERT_EQUAL(kLightRunning, effective_pattern(kLightRunning, kFaultBatteryLow, true, false));
  TEST_ASSERT_EQUAL(kLightWarning, effective_pattern(200, 0, true, false));
  TEST_ASSERT_EQUAL(kTowerRed, effective_tower(kLightFault, kTowerGreen));
  TEST_ASSERT_EQUAL(kTowerGreen, effective_tower(kLightRunning, kTowerGreen));
  const Rgb red = pattern_color(kLightEstop, 123, 0, 10);
  TEST_ASSERT_TRUE(red.r > 0 && red.g == 0 && red.b == 0);
  const Rgb off = pattern_color(kLightOff, 0, 0, 10);
  TEST_ASSERT_TRUE(off.r == 0 && off.g == 0 && off.b == 0);
}

static void test_sensor_conversions() {
  TEST_ASSERT_EQUAL(1000, mpu_accel_mg(8192));
  TEST_ASSERT_EQUAL(-500, mpu_accel_mg(-4096));
  TEST_ASSERT_INT_WITHIN(1, 10000, mpu_gyro_cdeg_s(6550));  // 100 deg/s
  TEST_ASSERT_EQUAL(2100, mpu_temp_cdeg_c(0));
  TEST_ASSERT_EQUAL(16000, ina_bus_mv(12800));
  TEST_ASSERT_EQUAL(2560, ina_calibration(1000, 2));  // 1 mA LSB, 2 mOhm
  TEST_ASSERT_EQUAL(0, ina_calibration(0, 2));
  TEST_ASSERT_EQUAL(-8000, ina_current_ma(-8000, 1000));
  TEST_ASSERT_EQUAL(25000, ina_power_mw(1000, 1000));
}

// ------------------------------------------------------------------ test bot drive gate

static void test_drive_zero_unless_enabled_and_fresh() {
  DriveGate g;
  g.update(0, true);
  TEST_ASSERT_EQUAL_INT16(0, g.duty(0));  // no command yet
  g.on_command(0, 400, -400);
  g.update(0, false);
  TEST_ASSERT_EQUAL_INT16(0, g.duty(0));  // not enabled
  g.update(100, true);
  TEST_ASSERT_EQUAL_INT16(0, g.duty(0));  // command dropped while disabled: a new one is needed
  for (uint32_t t = 100; t <= 400; t += 10) {
    g.on_command(t, 400, -400);
    g.update(t, true);
  }
  TEST_ASSERT_EQUAL_INT16(400, g.duty(0));
  TEST_ASSERT_EQUAL_INT16(-400, g.duty(1));
  g.update(601, true);  // 201 ms after the last command: stale -> zero at once
  TEST_ASSERT_EQUAL_INT16(0, g.duty(0));
  TEST_ASSERT_EQUAL_INT16(0, g.duty(1));
}

static void test_drive_timeout_boundary() {
  DriveGate g;
  g.on_command(1000, 100, 100);
  for (uint32_t t = 1000; t <= 1200; t += 10) g.update(t, true);
  TEST_ASSERT_EQUAL_INT16(100, g.duty(0));  // exactly 200 ms: still fresh
  g.update(1201, true);
  TEST_ASSERT_EQUAL_INT16(0, g.duty(0));
}

static void test_drive_slew_and_clamp() {
  DriveParams p;
  p.max_duty_permille = 600;
  p.slew_permille_per_s = 1000;  // 1 permille per ms
  DriveGate g(p);
  g.update(0, true);
  g.on_command(0, 1000, -1000);
  g.update(100, true);
  TEST_ASSERT_EQUAL_INT16(100, g.duty(0));
  TEST_ASSERT_EQUAL_INT16(-100, g.duty(1));
  for (uint32_t t = 110; t <= 190; t += 10) {
    g.on_command(t, 1000, -1000);
    g.update(t, true);
  }
  TEST_ASSERT_EQUAL_INT16(190, g.duty(0));
  for (uint32_t t = 200; t <= 1000; t += 10) {
    g.on_command(t, 1000, -1000);
    g.update(t, true);
  }
  TEST_ASSERT_EQUAL_INT16(600, g.duty(0));  // clamped
  TEST_ASSERT_EQUAL_INT16(-600, g.duty(1));
  g.on_command(1000, 100, -100);  // slowing down is immediate
  g.update(1010, true);
  TEST_ASSERT_EQUAL_INT16(100, g.duty(0));
  TEST_ASSERT_EQUAL_INT16(-100, g.duty(1));
  g.on_command(1010, -300, 300);  // reversing: through zero first
  g.update(1020, true);
  TEST_ASSERT_EQUAL_INT16(0, g.duty(0));
  TEST_ASSERT_EQUAL_INT16(0, g.duty(1));
  g.update(1030, true);
  TEST_ASSERT_EQUAL_INT16(-10, g.duty(0));
  TEST_ASSERT_EQUAL_INT16(10, g.duty(1));
}

static void test_bridge_pwm() {
  BridgePwm b = bridge_pwm(1000, false);
  TEST_ASSERT_EQUAL_UINT8(255, b.rpwm);
  TEST_ASSERT_EQUAL_UINT8(0, b.lpwm);
  b = bridge_pwm(-500, false);
  TEST_ASSERT_EQUAL_UINT8(0, b.rpwm);
  TEST_ASSERT_EQUAL_UINT8(128, b.lpwm);
  b = bridge_pwm(500, true);
  TEST_ASSERT_EQUAL_UINT8(0, b.rpwm);
  TEST_ASSERT_EQUAL_UINT8(128, b.lpwm);
  b = bridge_pwm(0, false);
  TEST_ASSERT_EQUAL_UINT8(0, b.rpwm);
  TEST_ASSERT_EQUAL_UINT8(0, b.lpwm);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_config_ranges_and_locks);
  RUN_TEST(test_config_valid_needs_required_keys);
  RUN_TEST(test_config_crc_tracks_values);
  RUN_TEST(test_steps_conversion);
  RUN_TEST(test_clamp_steer);
  RUN_TEST(test_homing_finds_reference_from_various_starts);
  RUN_TEST(test_homing_stays_within_search_span);
  RUN_TEST(test_homing_timeout);
  RUN_TEST(test_echo_conversion);
  RUN_TEST(test_sonar_round_robin_and_timeout);
  RUN_TEST(test_sonar_ignores_late_echo);
  RUN_TEST(test_safety_debounce);
  RUN_TEST(test_light_overrides);
  RUN_TEST(test_sensor_conversions);
  RUN_TEST(test_drive_zero_unless_enabled_and_fresh);
  RUN_TEST(test_drive_timeout_boundary);
  RUN_TEST(test_drive_slew_and_clamp);
  RUN_TEST(test_bridge_pwm);
  return UNITY_END();
}
