// Native unit tests: COBS, CRC16, frames and every message of docs/serial_protocol.md.
#include <stdio.h>
#include <string.h>
#include <unity.h>

#include "fcs_protocol.h"

using namespace fcs;

void setUp() {}
void tearDown() {}

static void test_crc_check_value() {
  const char* s = "123456789";
  TEST_ASSERT_EQUAL_HEX16(0x29B1, crc16_ccitt(reinterpret_cast<const uint8_t*>(s), 9));
  TEST_ASSERT_EQUAL_HEX16(0xFFFF, crc16_ccitt(nullptr, 0));
}

static void check_cobs(const uint8_t* in, size_t n, const uint8_t* expected, size_t m) {
  uint8_t enc[300];
  uint8_t dec[300];
  TEST_ASSERT_EQUAL(m, cobs_encode(in, n, enc, sizeof(enc)));
  TEST_ASSERT_EQUAL_HEX8_ARRAY(expected, enc, m);
  TEST_ASSERT_EQUAL(n, cobs_decode(enc, m, dec, sizeof(dec)));
  TEST_ASSERT_EQUAL_HEX8_ARRAY(in, dec, n);
}

static void test_cobs_vectors() {
  // Standard vectors (without the trailing delimiter).
  const uint8_t a[] = {0x00};
  const uint8_t ae[] = {0x01, 0x01};
  check_cobs(a, 1, ae, 2);
  const uint8_t b[] = {0x00, 0x00};
  const uint8_t be[] = {0x01, 0x01, 0x01};
  check_cobs(b, 2, be, 3);
  const uint8_t c[] = {0x11, 0x22, 0x00, 0x33};
  const uint8_t ce[] = {0x03, 0x11, 0x22, 0x02, 0x33};
  check_cobs(c, 4, ce, 5);
  const uint8_t d[] = {0x11, 0x22, 0x33, 0x44};
  const uint8_t de[] = {0x05, 0x11, 0x22, 0x33, 0x44};
  check_cobs(d, 4, de, 5);
}

static void test_cobs_long_runs() {
  uint8_t in[300];
  uint8_t enc[310];
  uint8_t dec[300];
  const size_t sizes[] = {253u, 254u, 255u, 300u};
  for (size_t n : sizes) {
    for (size_t i = 0; i < n; ++i) in[i] = static_cast<uint8_t>(1 + i % 255);
    const size_t m = cobs_encode(in, n, enc, sizeof(enc));
    TEST_ASSERT_TRUE(m > 0 && m <= cobs_max_encoded(n));
    for (size_t i = 0; i < m; ++i) TEST_ASSERT_NOT_EQUAL(0, enc[i]);
    TEST_ASSERT_EQUAL(n, cobs_decode(enc, m, dec, sizeof(dec)));
    TEST_ASSERT_EQUAL_HEX8_ARRAY(in, dec, n);
  }
}

static void test_cobs_rejects_bad_input() {
  uint8_t out[16];
  const uint8_t truncated[] = {0x05, 0x11, 0x22};
  TEST_ASSERT_EQUAL(0, cobs_decode(truncated, 3, out, sizeof(out)));
  const uint8_t zero[] = {0x02, 0x00};
  TEST_ASSERT_EQUAL(0, cobs_decode(zero, 2, out, sizeof(out)));
  uint8_t small[2];
  const uint8_t ok[] = {0x05, 0x11, 0x22, 0x33, 0x44};
  TEST_ASSERT_EQUAL(0, cobs_decode(ok, 5, small, sizeof(small)));
  TEST_ASSERT_EQUAL(0, cobs_encode(ok, 5, small, sizeof(small)));
}

template <typename Msg>
static Msg roundtrip(const Msg& m) {
  uint8_t frame[kMaxFrame];
  const size_t n = encode_message(m, 7, frame, sizeof(frame));
  TEST_ASSERT_TRUE(n > 0);
  TEST_ASSERT_TRUE(n <= kMaxFrame);
  TEST_ASSERT_EQUAL_HEX8(0x00, frame[n - 1]);
  FrameDecoder dec;
  bool got = false;
  for (size_t i = 0; i < n; ++i) got = dec.feed(frame[i]);
  TEST_ASSERT_TRUE(got);
  TEST_ASSERT_EQUAL_HEX8(Msg::kId, dec.packet().id);
  TEST_ASSERT_EQUAL(7, dec.packet().seq);
  Msg out;
  TEST_ASSERT_TRUE(decode_message(dec.packet(), out));
  return out;
}

static void test_down_messages() {
  Heartbeat hb;
  hb.pi_time_ms = 0xDEADBEEF;
  hb.agv_state = 3;
  hb.vx_mm_s = -500;
  hb.vy_mm_s = 250;
  hb.wz_mrad_s = -1000;
  const Heartbeat hb2 = roundtrip(hb);
  TEST_ASSERT_EQUAL_HEX32(0xDEADBEEF, hb2.pi_time_ms);
  TEST_ASSERT_EQUAL(3, hb2.agv_state);
  TEST_ASSERT_EQUAL(-500, hb2.vx_mm_s);
  TEST_ASSERT_EQUAL(250, hb2.vy_mm_s);
  TEST_ASSERT_EQUAL(-1000, hb2.wz_mrad_s);

  SteerTarget st;
  st.angle_cdeg[0] = -9000;
  st.angle_cdeg[1] = 4500;
  const SteerTarget st2 = roundtrip(st);
  TEST_ASSERT_EQUAL(-9000, st2.angle_cdeg[0]);
  TEST_ASSERT_EQUAL(4500, st2.angle_cdeg[1]);

  ConfigSet cs;
  cs.key = 1;
  cs.value = -123456;
  TEST_ASSERT_EQUAL(-123456, roundtrip(cs).value);

  FaultClear fc;
  fc.fault_mask = 0x80000001UL;
  TEST_ASSERT_EQUAL_HEX32(0x80000001UL, roundtrip(fc).fault_mask);

  MotionEnable me;
  me.enable = 1;
  TEST_ASSERT_EQUAL(1, roundtrip(me).enable);
  LightState ls;
  ls.pattern = 9;
  ls.tower_bits = 5;
  TEST_ASSERT_EQUAL(5, roundtrip(ls).tower_bits);
  HomeRequest hr;
  hr.module_mask = 3;
  TEST_ASSERT_EQUAL(3, roundtrip(hr).module_mask);
  Hello h;
  TEST_ASSERT_EQUAL(kProtocolVersion, roundtrip(h).protocol_version);
  ConfigGet cg;
  cg.key = 13;
  TEST_ASSERT_EQUAL(13, roundtrip(cg).key);
}

static void test_up_messages() {
  Status s;
  s.mega_time_ms = 123456;
  s.steer_angle_cdeg[0] = 1234;
  s.steer_angle_cdeg[1] = -4321;
  s.homing_state[0] = kHomed;
  s.homing_state[1] = kHomingFailed;
  s.bumpers = 0x0A;
  s.estop_inputs = 0x01;
  s.contactor_closed = 1;
  s.fault_bits = 0x00001234;
  s.crc_errors = 65000;
  const Status s2 = roundtrip(s);
  TEST_ASSERT_EQUAL(123456, s2.mega_time_ms);
  TEST_ASSERT_EQUAL(-4321, s2.steer_angle_cdeg[1]);
  TEST_ASSERT_EQUAL(kHomingFailed, s2.homing_state[1]);
  TEST_ASSERT_EQUAL_HEX8(0x0A, s2.bumpers);
  TEST_ASSERT_EQUAL_HEX32(0x1234, s2.fault_bits);
  TEST_ASSERT_EQUAL(65000, s2.crc_errors);

  Imu imu;
  imu.accel_mg[2] = 1000;
  imu.gyro_cdeg_s[0] = -32000;
  imu.temp_cdeg_c = 3550;
  const Imu imu2 = roundtrip(imu);
  TEST_ASSERT_EQUAL(1000, imu2.accel_mg[2]);
  TEST_ASSERT_EQUAL(-32000, imu2.gyro_cdeg_s[0]);

  Battery b;
  b.voltage_mv = 15800;
  b.current_ma = -8000;
  b.power_mw = 126400;
  const Battery b2 = roundtrip(b);
  TEST_ASSERT_EQUAL(15800, b2.voltage_mv);
  TEST_ASSERT_EQUAL(-8000, b2.current_ma);
  TEST_ASSERT_EQUAL(126400, b2.power_mw);

  Sonar so;
  for (uint8_t i = 0; i < kNumSonars; ++i) so.range_mm[i] = static_cast<uint16_t>(i * 500);
  so.range_mm[7] = kSonarNoEcho;
  const Sonar so2 = roundtrip(so);
  TEST_ASSERT_EQUAL(1500, so2.range_mm[3]);
  TEST_ASSERT_EQUAL_HEX16(kSonarNoEcho, so2.range_mm[7]);

  HelloAck ha;
  ha.fw_major = 1;
  ha.config_crc = 0xBEEF;
  TEST_ASSERT_EQUAL_HEX16(0xBEEF, roundtrip(ha).config_crc);

  ConfigValue cv;
  cv.key = 2;
  cv.value = -9000;
  cv.status = kCfgLocked;
  const ConfigValue cv2 = roundtrip(cv);
  TEST_ASSERT_EQUAL(-9000, cv2.value);
  TEST_ASSERT_EQUAL(kCfgLocked, cv2.status);

  Log lg;
  lg.level = kLogError;
  strcpy(lg.text, "homing failed: module 1");
  const Log lg2 = roundtrip(lg);
  TEST_ASSERT_EQUAL_STRING("homing failed: module 1", lg2.text);
}

static void test_payload_sizes_match_spec() {
  uint8_t buf[kMaxPayload];
  auto size_of = [&](auto msg) {
    ByteWriter w(buf, sizeof(buf));
    msg.encode(w);
    return w.size();
  };
  TEST_ASSERT_EQUAL(11, size_of(Heartbeat{}));
  TEST_ASSERT_EQUAL(4, size_of(SteerTarget{}));
  TEST_ASSERT_EQUAL(5, size_of(ConfigSet{}));
  TEST_ASSERT_EQUAL(19, size_of(Status{}));
  TEST_ASSERT_EQUAL(14, size_of(Imu{}));
  TEST_ASSERT_EQUAL(10, size_of(Battery{}));
  TEST_ASSERT_EQUAL(16, size_of(Sonar{}));
  TEST_ASSERT_EQUAL(6, size_of(HelloAck{}));
  TEST_ASSERT_EQUAL(6, size_of(ConfigValue{}));
  TEST_ASSERT_TRUE(kMaxFrame <= 104);
}

static void test_little_endian_wire_format() {
  Heartbeat hb;
  hb.pi_time_ms = 0x04030201;
  uint8_t payload[kMaxPayload];
  ByteWriter w(payload, sizeof(payload));
  hb.encode(w);
  TEST_ASSERT_EQUAL_HEX8(0x01, payload[0]);
  TEST_ASSERT_EQUAL_HEX8(0x04, payload[3]);
}

static void test_wrong_length_rejected() {
  Packet p;
  p.id = kHeartbeat;
  p.len = 10;  // one byte short
  Heartbeat hb;
  TEST_ASSERT_FALSE(decode_message(p, hb));
  p.len = 12;  // one byte too many
  TEST_ASSERT_FALSE(decode_message(p, hb));
  p.id = kStatus;
  p.len = 11;
  TEST_ASSERT_FALSE(decode_message(p, hb));  // wrong id
  MotionEnable me;
  p.id = kMotionEnable;
  p.len = 1;
  p.payload[0] = 2;  // only 0/1 allowed
  TEST_ASSERT_FALSE(decode_message(p, me));
}

static void test_wheel_duty() {
  WheelDuty wd;
  wd.duty_permille[0] = -1000;
  wd.duty_permille[1] = 537;
  const WheelDuty back = roundtrip(wd);
  TEST_ASSERT_EQUAL_INT16(-1000, back.duty_permille[0]);
  TEST_ASSERT_EQUAL_INT16(537, back.duty_permille[1]);
  Packet p;
  p.id = kWheelDuty;
  p.len = 4;
  p.payload[0] = 0xE9;  // 1001 little endian: out of range
  p.payload[1] = 0x03;
  p.payload[2] = 0;
  p.payload[3] = 0;
  WheelDuty bad;
  TEST_ASSERT_FALSE(decode_message(p, bad));
  p.payload[0] = 0xE8;  // 1000: allowed
  TEST_ASSERT_TRUE(decode_message(p, bad));
  p.len = 3;
  TEST_ASSERT_FALSE(decode_message(p, bad));
}

static void test_decoder_crc_error_and_resync() {
  uint8_t frame[kMaxFrame];
  Hello h;
  const size_t n = encode_message(h, 1, frame, sizeof(frame));
  FrameDecoder dec;
  // Garbage + delimiter first: counted, then a good frame decodes.
  const uint8_t junk[] = {0x13, 0x37, 0x42, 0x00};
  for (uint8_t b : junk) TEST_ASSERT_FALSE(dec.feed(b));
  TEST_ASSERT_EQUAL(1, dec.stats().format_errors + dec.stats().crc_errors);
  bool got = false;
  for (size_t i = 0; i < n; ++i) got = dec.feed(frame[i]);
  TEST_ASSERT_TRUE(got);
  // Corrupt one payload byte -> CRC error.
  uint8_t bad[kMaxFrame];
  memcpy(bad, frame, n);
  bad[2] ^= 0x10;
  got = false;
  for (size_t i = 0; i < n; ++i) got = dec.feed(bad[i]);
  TEST_ASSERT_FALSE(got);
  TEST_ASSERT_EQUAL(1, dec.stats().crc_errors);
  TEST_ASSERT_EQUAL(1, dec.stats().frames_ok);
}

static void test_decoder_overflow() {
  FrameDecoder dec;
  for (int i = 0; i < 300; ++i) TEST_ASSERT_FALSE(dec.feed(0x55));
  TEST_ASSERT_FALSE(dec.feed(0x00));
  TEST_ASSERT_EQUAL(1, dec.stats().format_errors);
  uint8_t frame[kMaxFrame];
  const size_t n = encode_message(Hello{}, 2, frame, sizeof(frame));
  bool got = false;
  for (size_t i = 0; i < n; ++i) got = dec.feed(frame[i]);
  TEST_ASSERT_TRUE(got);
}

static void test_max_payload_frame() {
  uint8_t payload[kMaxPayload];
  memset(payload, 0x00, sizeof(payload));  // worst case for COBS is fine too
  uint8_t frame[kMaxFrame];
  const size_t n = encode_frame(kLog, 0, payload, kMaxPayload, frame, sizeof(frame));
  TEST_ASSERT_TRUE(n > 0 && n <= kMaxFrame);
  TEST_ASSERT_EQUAL(0, encode_frame(kLog, 0, payload, kMaxPayload + 1, frame, sizeof(frame)));
}

static void test_seq_tracker() {
  SeqTracker t;
  TEST_ASSERT_EQUAL(0, t.observe(250));
  TEST_ASSERT_EQUAL(0, t.observe(251));
  TEST_ASSERT_EQUAL(2, t.observe(254));
  TEST_ASSERT_EQUAL(1, t.observe(0));  // 255 lost, wrap
  TEST_ASSERT_EQUAL(3, t.lost());
}

// Golden frames shared with the Pi-side codec (robot/agv_base_driver/test/test_protocol.py).
static void check_golden(const uint8_t* got, size_t n, const char* hex) {
  const size_t len = strlen(hex) / 2;
  TEST_ASSERT_EQUAL(len, n);
  for (size_t i = 0; i < len; ++i) {
    unsigned v = 0;
    sscanf(hex + 2 * i, "%2x", &v);
    TEST_ASSERT_EQUAL_HEX8(static_cast<uint8_t>(v), got[i]);
  }
}

static void test_golden_frames_match_pi_codec() {
  uint8_t frame[kMaxFrame];
  Heartbeat hb;
  hb.pi_time_ms = 0x01020304;
  hb.agv_state = 3;
  hb.vx_mm_s = -500;
  hb.vy_mm_s = 250;
  hb.wz_mrad_s = -1000;
  check_golden(frame, encode_message(hb, 7, frame, sizeof(frame)), "0c01070b04030201030cfefa0518fc381700");
  Status s;
  s.mega_time_ms = 123456;
  s.steer_angle_cdeg[0] = 1234;
  s.steer_angle_cdeg[1] = -4321;
  s.homing_state[0] = 2;
  s.homing_state[1] = 3;
  s.bumpers = 0x0A;
  s.estop_inputs = 1;
  s.contactor_closed = 1;
  s.fault_bits = 0x1234;
  s.crc_errors = 65000;
  check_golden(frame, encode_message(s, 200, frame, sizeof(frame)),
               "0781c81340e2010cd2041fef02030a010134120105e8fdbbc500");
  check_golden(frame, encode_message(Hello{}, 0, frame, sizeof(frame)), "0208050101132200");
  WheelDuty wd;
  wd.duty_permille[0] = -1000;
  wd.duty_permille[1] = 537;
  check_golden(frame, encode_message(wd, 9, frame, sizeof(frame)), "0a0a090418fc19029a5200");
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_crc_check_value);
  RUN_TEST(test_cobs_vectors);
  RUN_TEST(test_cobs_long_runs);
  RUN_TEST(test_cobs_rejects_bad_input);
  RUN_TEST(test_down_messages);
  RUN_TEST(test_up_messages);
  RUN_TEST(test_payload_sizes_match_spec);
  RUN_TEST(test_little_endian_wire_format);
  RUN_TEST(test_wrong_length_rejected);
  RUN_TEST(test_wheel_duty);
  RUN_TEST(test_decoder_crc_error_and_resync);
  RUN_TEST(test_decoder_overflow);
  RUN_TEST(test_max_payload_frame);
  RUN_TEST(test_seq_tracker);
  RUN_TEST(test_golden_frames_match_pi_codec);
  return UNITY_END();
}
