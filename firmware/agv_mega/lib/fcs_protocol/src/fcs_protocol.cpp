#include "fcs_protocol.h"

#include <string.h>

namespace fcs {

// ------------------------------------------------------------------ Pi -> Mega

void Heartbeat::encode(ByteWriter& w) const {
  w.u32(pi_time_ms);
  w.u8(agv_state);
  w.i16(vx_mm_s);
  w.i16(vy_mm_s);
  w.i16(wz_mrad_s);
}
bool Heartbeat::decode(ByteReader& r) {
  pi_time_ms = r.u32();
  agv_state = r.u8();
  vx_mm_s = r.i16();
  vy_mm_s = r.i16();
  wz_mrad_s = r.i16();
  return r.done();
}

void SteerTarget::encode(ByteWriter& w) const {
  for (int16_t a : angle_cdeg) w.i16(a);
}
bool SteerTarget::decode(ByteReader& r) {
  for (int16_t& a : angle_cdeg) a = r.i16();
  return r.done();
}

void WheelDuty::encode(ByteWriter& w) const {
  for (int16_t d : duty_permille) w.i16(d);
}
bool WheelDuty::decode(ByteReader& r) {
  for (int16_t& d : duty_permille) d = r.i16();
  if (!r.done()) return false;
  for (int16_t d : duty_permille) {
    if (d > kMaxDutyPermille || d < -kMaxDutyPermille) return false;
  }
  return true;
}

void MotionEnable::encode(ByteWriter& w) const {
  w.u8(enable);
}
bool MotionEnable::decode(ByteReader& r) {
  enable = r.u8();
  return r.done() && enable <= 1;
}

void LightState::encode(ByteWriter& w) const {
  w.u8(pattern);
  w.u8(tower_bits);
}
bool LightState::decode(ByteReader& r) {
  pattern = r.u8();
  tower_bits = r.u8();
  return r.done();
}

void ConfigSet::encode(ByteWriter& w) const {
  w.u8(key);
  w.i32(value);
}
bool ConfigSet::decode(ByteReader& r) {
  key = r.u8();
  value = r.i32();
  return r.done();
}

void HomeRequest::encode(ByteWriter& w) const {
  w.u8(module_mask);
}
bool HomeRequest::decode(ByteReader& r) {
  module_mask = r.u8();
  return r.done();
}

void FaultClear::encode(ByteWriter& w) const {
  w.u32(fault_mask);
}
bool FaultClear::decode(ByteReader& r) {
  fault_mask = r.u32();
  return r.done();
}

void Hello::encode(ByteWriter& w) const {
  w.u8(protocol_version);
}
bool Hello::decode(ByteReader& r) {
  protocol_version = r.u8();
  return r.done();
}

void ConfigGet::encode(ByteWriter& w) const {
  w.u8(key);
}
bool ConfigGet::decode(ByteReader& r) {
  key = r.u8();
  return r.done();
}

// ------------------------------------------------------------------ Mega -> Pi

void Status::encode(ByteWriter& w) const {
  w.u32(mega_time_ms);
  for (int16_t a : steer_angle_cdeg) w.i16(a);
  for (uint8_t h : homing_state) w.u8(h);
  w.u8(bumpers);
  w.u8(estop_inputs);
  w.u8(contactor_closed);
  w.u32(fault_bits);
  w.u16(crc_errors);
}
bool Status::decode(ByteReader& r) {
  mega_time_ms = r.u32();
  for (int16_t& a : steer_angle_cdeg) a = r.i16();
  for (uint8_t& h : homing_state) h = r.u8();
  bumpers = r.u8();
  estop_inputs = r.u8();
  contactor_closed = r.u8();
  fault_bits = r.u32();
  crc_errors = r.u16();
  return r.done();
}

void Imu::encode(ByteWriter& w) const {
  for (int16_t v : accel_mg) w.i16(v);
  for (int16_t v : gyro_cdeg_s) w.i16(v);
  w.i16(temp_cdeg_c);
}
bool Imu::decode(ByteReader& r) {
  for (int16_t& v : accel_mg) v = r.i16();
  for (int16_t& v : gyro_cdeg_s) v = r.i16();
  temp_cdeg_c = r.i16();
  return r.done();
}

void Battery::encode(ByteWriter& w) const {
  w.u16(voltage_mv);
  w.i32(current_ma);
  w.u32(power_mw);
}
bool Battery::decode(ByteReader& r) {
  voltage_mv = r.u16();
  current_ma = r.i32();
  power_mw = r.u32();
  return r.done();
}

void Sonar::encode(ByteWriter& w) const {
  for (uint16_t v : range_mm) w.u16(v);
}
bool Sonar::decode(ByteReader& r) {
  for (uint16_t& v : range_mm) v = r.u16();
  return r.done();
}

void HelloAck::encode(ByteWriter& w) const {
  w.u8(protocol_version);
  w.u8(fw_major);
  w.u8(fw_minor);
  w.u8(fw_patch);
  w.u16(config_crc);
}
bool HelloAck::decode(ByteReader& r) {
  protocol_version = r.u8();
  fw_major = r.u8();
  fw_minor = r.u8();
  fw_patch = r.u8();
  config_crc = r.u16();
  return r.done();
}

void ConfigValue::encode(ByteWriter& w) const {
  w.u8(key);
  w.i32(value);
  w.u8(status);
}
bool ConfigValue::decode(ByteReader& r) {
  key = r.u8();
  value = r.i32();
  status = r.u8();
  return r.done();
}

void Log::encode(ByteWriter& w) const {
  w.u8(level);
  const size_t n = strnlen(text, kMaxLogText);
  w.bytes(reinterpret_cast<const uint8_t*>(text), n);
}
bool Log::decode(ByteReader& r) {
  level = r.u8();
  size_t n = 0;
  while (r.remaining() > 0 && n < kMaxLogText) text[n++] = static_cast<char>(r.u8());
  text[n] = '\0';
  return r.done();
}

// ------------------------------------------------------------------ framing

size_t encode_frame(uint8_t id, uint8_t seq, const uint8_t* payload, size_t len, uint8_t* out, size_t cap) {
  if (len > kMaxPayload) return 0;
  uint8_t raw[kMaxPacket];
  raw[0] = id;
  raw[1] = seq;
  raw[2] = static_cast<uint8_t>(len);
  if (len > 0) memcpy(raw + kHeaderSize, payload, len);
  const size_t body = kHeaderSize + len;
  const uint16_t crc = crc16_ccitt(raw, body);
  raw[body] = static_cast<uint8_t>(crc & 0xFF);
  raw[body + 1] = static_cast<uint8_t>(crc >> 8);
  if (cap < 1) return 0;
  const size_t n = cobs_encode(raw, body + kCrcSize, out, cap - 1);
  if (n == 0) return 0;
  out[n] = 0x00;
  return n + 1;
}

bool FrameDecoder::feed(uint8_t byte) {
  if (byte != 0x00) {
    if (pos_ < sizeof(buf_)) {
      buf_[pos_++] = byte;
    } else {
      overflow_ = true;  // keep discarding until the next delimiter
    }
    return false;
  }
  // Delimiter: try to decode what we collected.
  const size_t n = pos_;
  const bool overflow = overflow_;
  pos_ = 0;
  overflow_ = false;
  if (n == 0) return false;  // back-to-back delimiters are harmless
  if (overflow) {
    ++stats_.format_errors;
    return false;
  }
  uint8_t raw[kMaxPacket];
  const size_t m = cobs_decode(buf_, n, raw, sizeof(raw));
  if (m < kHeaderSize + kCrcSize || raw[2] != m - kHeaderSize - kCrcSize) {
    ++stats_.format_errors;
    return false;
  }
  const uint16_t got = static_cast<uint16_t>(raw[m - 2] | (raw[m - 1] << 8));
  if (crc16_ccitt(raw, m - kCrcSize) != got) {
    ++stats_.crc_errors;
    return false;
  }
  packet_.id = raw[0];
  packet_.seq = raw[1];
  packet_.len = raw[2];
  memcpy(packet_.payload, raw + kHeaderSize, packet_.len);
  ++stats_.frames_ok;
  return true;
}

uint8_t SeqTracker::observe(uint8_t seq) {
  uint8_t gap = 0;
  if (have_) {
    gap = static_cast<uint8_t>(seq - last_ - 1);
    lost_ += gap;
  }
  have_ = true;
  last_ = seq;
  return gap;
}

}  // namespace fcs
