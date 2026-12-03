// Native unit tests of the contactor / fault logic (CLAUDE.md safety rules 1-2, serial_protocol.md s. 4).
#include <unity.h>

#include "fcs_safety.h"

using namespace fcs;

namespace {

uint16_t g_sonar[kSafetySonars];

struct Rig {
  SafetyMonitor m;
  SafetyInputs in;
  uint32_t t = 1000;

  Rig() {
    for (uint16_t& r : g_sonar) r = 0xFFFF;
    in.sonar_mm = g_sonar;
    in.sonar_fresh = true;
    in.both_homed = true;
    in.config_valid = true;
    in.battery_valid = true;
    in.battery_mv = 15500;
  }
  // Heartbeat with velocity, then one update.
  void beat(int16_t vx = 0, int16_t vy = 0, int16_t wz = 0) {
    m.on_heartbeat(t, vx, vy, wz);
    step(0);
  }
  void step(uint32_t dt_ms) {
    t += dt_ms;
    in.now_ms = t;
    m.update(in);
  }
  // Normal start: heartbeat, enable -> closed.
  void arm() {
    beat();
    m.request_enable(true);
    step(0);
    TEST_ASSERT_TRUE(m.contactor_closed());
  }
};

}  // namespace

void setUp() {}
void tearDown() {}

static void test_open_at_boot_without_heartbeat() {
  Rig r;
  r.step(0);
  r.m.request_enable(true);
  r.step(10);
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  // No heartbeat ever seen: not a latched HEARTBEAT_LOST (avoids a fault on every boot).
  TEST_ASSERT_EQUAL_HEX32(0, r.m.fault_bits() & kFaultHeartbeatLost);
}

static void test_happy_path_closes_after_enable() {
  Rig r;
  r.beat();
  TEST_ASSERT_FALSE(r.m.contactor_closed());  // enable not yet requested
  r.m.request_enable(true);
  r.step(10);
  TEST_ASSERT_TRUE(r.m.contactor_closed());
  r.m.request_enable(false);
  TEST_ASSERT_FALSE(r.m.contactor_closed());
}

static void test_heartbeat_timeout_200ms() {
  Rig r;
  r.arm();
  r.step(200);  // exactly 200 ms: still ok
  TEST_ASSERT_TRUE(r.m.contactor_closed());
  r.step(1);  // 201 ms: trip
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultHeartbeatLost);
  // Heartbeats return: still open (latched) until FAULT_CLEAR and a new enable.
  r.beat();
  r.m.request_enable(true);
  r.step(0);
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  r.m.clear_faults(kFaultHeartbeatLost);
  r.step(0);
  TEST_ASSERT_FALSE(r.m.contactor_closed());  // the enable before the clear does not count
  r.m.request_enable(true);
  r.step(0);
  TEST_ASSERT_TRUE(r.m.contactor_closed());
}

static void test_estop_latches_until_released_and_cleared() {
  Rig r;
  r.arm();
  r.in.estop_bits = 0x02;
  r.step(5);
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultEstopB);
  r.beat();
  r.m.clear_faults(kFaultEstopB);  // still pressed: not cleared
  r.step(0);
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultEstopB);
  r.in.estop_bits = 0;
  r.beat();
  r.m.request_enable(true);  // still latched: ignored
  r.step(0);
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  r.m.clear_faults(kFaultEstopB);
  r.step(0);
  TEST_ASSERT_EQUAL_HEX32(0, r.m.fault_bits() & kFaultEstopB);
  TEST_ASSERT_FALSE(r.m.contactor_closed());  // never re-closes by itself
  r.m.request_enable(true);
  r.step(0);
  TEST_ASSERT_TRUE(r.m.contactor_closed());
}

static void test_bumper_opens_contactor() {
  Rig r;
  r.arm();
  r.in.bumper_bits = 0x04;
  r.beat();
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultBumper);
}

static void test_sonar_stop_only_in_direction_of_travel() {
  Rig r;
  r.arm();
  g_sonar[4] = 100;   // obstacle behind (180 deg)
  r.beat(300, 0, 0);  // driving forward
  TEST_ASSERT_TRUE(r.m.contactor_closed());
  g_sonar[4] = 0xFFFF;
  g_sonar[1] = 100;  // 45 deg, inside the 60 deg cone around forward
  r.beat(300, 0, 0);
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultSonarStop);
}

static void test_sonar_crab_and_spin() {
  Rig r;
  r.arm();
  g_sonar[2] = 200;   // 90 deg = left side
  r.beat(300, 0, 0);  // forward: left sonar does not matter
  TEST_ASSERT_TRUE(r.m.contactor_closed());
  r.beat(0, 300, 0);  // crab left: it does
  TEST_ASSERT_FALSE(r.m.contactor_closed());

  Rig s;
  s.arm();
  g_sonar[6] = 200;   // right side
  s.beat(0, 0, 500);  // spin in place: 0.5 rad/s x 375 mm = 187 mm/s > threshold -> all sonars count
  TEST_ASSERT_FALSE(s.m.contactor_closed());
}

static void test_sonar_ignored_when_standing_still() {
  Rig r;
  r.arm();
  g_sonar[0] = 50;
  r.beat(10, 0, 0);  // below moving threshold (20 mm/s)
  TEST_ASSERT_TRUE(r.m.contactor_closed());
}

static void test_stale_sonar_while_moving_stops() {
  Rig r;
  r.arm();
  r.in.sonar_fresh = false;
  r.beat(0, 0, 0);
  TEST_ASSERT_TRUE(r.m.contactor_closed());  // standing still: fine
  r.beat(200, 0, 0);
  TEST_ASSERT_FALSE(r.m.contactor_closed());  // moving blind: fail safe
}

static void test_requires_homing_and_valid_config() {
  Rig r;
  r.in.both_homed = false;
  r.beat();
  r.m.request_enable(true);
  r.step(0);
  TEST_ASSERT_FALSE(r.m.contactor_closed());

  Rig c;
  c.in.config_valid = false;
  c.beat();
  c.m.request_enable(true);
  c.step(0);
  TEST_ASSERT_FALSE(c.m.contactor_closed());
  TEST_ASSERT_TRUE(c.m.fault_bits() & kFaultConfigInvalid);
  c.in.config_valid = true;
  c.step(0);
  TEST_ASSERT_EQUAL_HEX32(0, c.m.fault_bits() & kFaultConfigInvalid);  // not latching
  TEST_ASSERT_FALSE(c.m.contactor_closed());                           // but enable must be sent again
}

static void test_homing_failed_cleared_by_rehome_only() {
  Rig r;
  r.in.both_homed = false;
  r.in.homing_failed = true;
  r.beat();
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultHomingFailed);
  r.in.homing_failed = false;
  r.m.clear_faults(kFaultHomingFailed);
  r.step(0);
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultHomingFailed);
  r.in.both_homed = true;
  r.step(0);
  TEST_ASSERT_EQUAL_HEX32(0, r.m.fault_bits() & kFaultHomingFailed);
}

static void test_battery_low_hysteresis_and_critical_latch() {
  Rig r;
  r.arm();
  r.in.battery_mv = 13900;  // below low (14000)
  r.beat();
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultBatteryLow);
  TEST_ASSERT_TRUE(r.m.contactor_closed());  // low is a warning only
  r.in.battery_mv = 14100;                   // above low but inside hysteresis (200)
  r.beat();
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultBatteryLow);
  r.in.battery_mv = 14200;
  r.beat();
  TEST_ASSERT_EQUAL_HEX32(0, r.m.fault_bits() & kFaultBatteryLow);

  r.in.battery_mv = 13100;  // critical
  r.beat();
  TEST_ASSERT_FALSE(r.m.contactor_closed());
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultBatteryCritical);
  r.in.battery_mv = 13500;  // above critical but below low: cannot be cleared yet
  r.beat();
  r.m.clear_faults(kFaultBatteryCritical);
  r.step(0);
  TEST_ASSERT_TRUE(r.m.fault_bits() & kFaultBatteryCritical);
  r.in.battery_mv = 15000;
  r.beat();
  r.m.clear_faults(kFaultBatteryCritical);
  r.step(0);
  TEST_ASSERT_EQUAL_HEX32(0, r.m.fault_bits() & kFaultBatteryCritical);
}

static void test_non_stopping_faults_keep_contactor() {
  Rig r;
  r.arm();
  r.in.imu_ok = false;
  r.in.steer_limited = true;
  r.in.link_errors = true;
  r.in.battery_valid = false;
  r.beat();
  TEST_ASSERT_TRUE(r.m.contactor_closed());
  const uint32_t f = r.m.fault_bits();
  TEST_ASSERT_TRUE(f & kFaultImu);
  TEST_ASSERT_TRUE(f & kFaultSteerLimit);
  TEST_ASSERT_TRUE(f & kFaultLinkErrors);
  TEST_ASSERT_TRUE(f & kFaultBatteryMon);
}

static void test_battery_not_fitted_is_no_fault() {
  Rig r;
  r.arm();
  r.in.battery_fitted = false;  // test bot: no INA226
  r.in.battery_valid = false;
  r.beat();
  TEST_ASSERT_TRUE(r.m.contactor_closed());
  TEST_ASSERT_EQUAL_HEX32(0, r.m.fault_bits() & kFaultBatteryMon);
}

static void test_heartbeat_loss_forgets_velocity() {
  Rig r;
  r.arm();
  r.beat(300, 0, 0);
  TEST_ASSERT_TRUE(r.m.moving());
  r.step(250);
  TEST_ASSERT_FALSE(r.m.moving());
  TEST_ASSERT_FALSE(r.m.contactor_closed());
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_open_at_boot_without_heartbeat);
  RUN_TEST(test_happy_path_closes_after_enable);
  RUN_TEST(test_heartbeat_timeout_200ms);
  RUN_TEST(test_estop_latches_until_released_and_cleared);
  RUN_TEST(test_bumper_opens_contactor);
  RUN_TEST(test_sonar_stop_only_in_direction_of_travel);
  RUN_TEST(test_sonar_crab_and_spin);
  RUN_TEST(test_sonar_ignored_when_standing_still);
  RUN_TEST(test_stale_sonar_while_moving_stops);
  RUN_TEST(test_requires_homing_and_valid_config);
  RUN_TEST(test_homing_failed_cleared_by_rehome_only);
  RUN_TEST(test_battery_low_hysteresis_and_critical_latch);
  RUN_TEST(test_non_stopping_faults_keep_contactor);
  RUN_TEST(test_battery_not_fitted_is_no_fault);
  RUN_TEST(test_heartbeat_loss_forgets_velocity);
  return UNITY_END();
}
