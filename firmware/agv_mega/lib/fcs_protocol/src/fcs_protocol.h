// Pi <-> Arduino Mega serial protocol v1 (docs/serial_protocol.md): framing and message payloads.
// Wire: COBS(msg_id | seq | len | payload | crc16_le) 0x00
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "fcs_bytes.h"
#include "fcs_cobs.h"

namespace fcs {

constexpr uint8_t kProtocolVersion = 1;
constexpr size_t kMaxPayload = 96;
constexpr size_t kHeaderSize = 3;  // msg_id, seq, len
constexpr size_t kCrcSize = 2;
constexpr size_t kMaxPacket = kHeaderSize + kMaxPayload + kCrcSize;
constexpr size_t kMaxFrame = cobs_max_encoded(kMaxPacket) + 1;  // + 0x00 delimiter
constexpr uint8_t kNumModules = 2;
constexpr uint8_t kNumSonars = 8;
constexpr uint16_t kSonarNoEcho = 0xFFFF;
constexpr size_t kMaxLogText = kMaxPayload - 1;

enum MsgId : uint8_t {
  // Pi -> Mega
  kHeartbeat = 0x01,
  kSteerTarget = 0x02,
  kMotionEnable = 0x03,
  kLightState = 0x04,
  kConfigSet = 0x05,
  kHomeRequest = 0x06,
  kFaultClear = 0x07,
  kHello = 0x08,
  kConfigGet = 0x09,
  kWheelDuty = 0x0A,  // test bot (testbot firmware) only
  // Mega -> Pi
  kStatus = 0x81,
  kImu = 0x82,
  kBattery = 0x83,
  kSonar = 0x84,
  kHelloAck = 0x85,
  kConfigValue = 0x86,
  kLog = 0x87,
};

enum HomingState : uint8_t { kUnhomed = 0, kHoming = 1, kHomed = 2, kHomingFailed = 3 };

enum ConfigStatus : uint8_t { kCfgOk = 0, kCfgUnknownKey = 1, kCfgOutOfRange = 2, kCfgLocked = 3 };

enum LogLevel : uint8_t { kLogDebug = 0, kLogInfo = 1, kLogWarning = 2, kLogError = 3 };

// ------------------------------------------------------------------ payloads (Pi -> Mega)

struct Heartbeat {
  static constexpr uint8_t kId = kHeartbeat;
  uint32_t pi_time_ms = 0;
  uint8_t agv_state = 0;
  int16_t vx_mm_s = 0;
  int16_t vy_mm_s = 0;
  int16_t wz_mrad_s = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct SteerTarget {
  static constexpr uint8_t kId = kSteerTarget;
  int16_t angle_cdeg[kNumModules] = {0, 0};
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct MotionEnable {
  static constexpr uint8_t kId = kMotionEnable;
  uint8_t enable = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct LightState {
  static constexpr uint8_t kId = kLightState;
  uint8_t pattern = 0;
  uint8_t tower_bits = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct ConfigSet {
  static constexpr uint8_t kId = kConfigSet;
  uint8_t key = 0;
  int32_t value = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct HomeRequest {
  static constexpr uint8_t kId = kHomeRequest;
  uint8_t module_mask = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct FaultClear {
  static constexpr uint8_t kId = kFaultClear;
  uint32_t fault_mask = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct Hello {
  static constexpr uint8_t kId = kHello;
  uint8_t protocol_version = kProtocolVersion;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct ConfigGet {
  static constexpr uint8_t kId = kConfigGet;
  uint8_t key = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

// Test bot only (env:testbot, docs/testbot.md): signed PWM duty per drive side, permille (-1000..1000),
// 0 = left, 1 = right. Ignored by the AGV firmware (unknown id).
constexpr int16_t kMaxDutyPermille = 1000;
struct WheelDuty {
  static constexpr uint8_t kId = kWheelDuty;
  int16_t duty_permille[kNumModules] = {0, 0};
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

// ------------------------------------------------------------------ payloads (Mega -> Pi)

struct Status {
  static constexpr uint8_t kId = kStatus;
  uint32_t mega_time_ms = 0;
  int16_t steer_angle_cdeg[kNumModules] = {0, 0};
  uint8_t homing_state[kNumModules] = {kUnhomed, kUnhomed};
  uint8_t bumpers = 0;
  uint8_t estop_inputs = 0;
  uint8_t contactor_closed = 0;
  uint32_t fault_bits = 0;
  uint16_t crc_errors = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct Imu {
  static constexpr uint8_t kId = kImu;
  int16_t accel_mg[3] = {0, 0, 0};
  int16_t gyro_cdeg_s[3] = {0, 0, 0};
  int16_t temp_cdeg_c = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct Battery {
  static constexpr uint8_t kId = kBattery;
  uint16_t voltage_mv = 0;
  int32_t current_ma = 0;
  uint32_t power_mw = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct Sonar {
  static constexpr uint8_t kId = kSonar;
  uint16_t range_mm[kNumSonars] = {};
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct HelloAck {
  static constexpr uint8_t kId = kHelloAck;
  uint8_t protocol_version = kProtocolVersion;
  uint8_t fw_major = 0;
  uint8_t fw_minor = 0;
  uint8_t fw_patch = 0;
  uint16_t config_crc = 0;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct ConfigValue {
  static constexpr uint8_t kId = kConfigValue;
  uint8_t key = 0;
  int32_t value = 0;
  uint8_t status = kCfgOk;
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

struct Log {
  static constexpr uint8_t kId = kLog;
  uint8_t level = kLogInfo;
  char text[kMaxLogText + 1] = {};  // NUL-terminated locally; sent without the terminator
  void encode(ByteWriter& w) const;
  bool decode(ByteReader& r);
};

// ------------------------------------------------------------------ framing

struct Packet {
  uint8_t id = 0;
  uint8_t seq = 0;
  uint8_t len = 0;
  uint8_t payload[kMaxPayload] = {};
};

// Builds one wire frame (COBS + trailing 0x00). Returns its length, 0 on error.
size_t encode_frame(uint8_t id, uint8_t seq, const uint8_t* payload, size_t len, uint8_t* out, size_t cap);

template <typename Msg>
size_t encode_message(const Msg& msg, uint8_t seq, uint8_t* out, size_t cap) {
  uint8_t payload[kMaxPayload];
  ByteWriter w(payload, sizeof(payload));
  msg.encode(w);
  if (!w.ok()) return 0;
  return encode_frame(Msg::kId, seq, payload, w.size(), out, cap);
}

// Decodes a packet's payload into `msg`; false if the id or length does not match.
template <typename Msg>
bool decode_message(const Packet& p, Msg& msg) {
  if (p.id != Msg::kId) return false;
  ByteReader r(p.payload, p.len);
  return msg.decode(r);
}

struct DecoderStats {
  uint16_t frames_ok = 0;
  uint16_t crc_errors = 0;     // bad CRC
  uint16_t format_errors = 0;  // COBS/length errors and buffer overflows
};

// Streaming frame decoder: feed bytes one at a time; returns true when `packet()` holds a new packet.
class FrameDecoder {
 public:
  bool feed(uint8_t byte);
  const Packet& packet() const { return packet_; }
  const DecoderStats& stats() const { return stats_; }

 private:
  uint8_t buf_[kMaxFrame] = {};
  size_t pos_ = 0;
  bool overflow_ = false;
  Packet packet_;
  DecoderStats stats_;
};

// Sequence-gap counter for one direction (seq wraps at 255).
class SeqTracker {
 public:
  // Returns the number of packets missing before this one (0 when in order or first packet).
  uint8_t observe(uint8_t seq);
  uint32_t lost() const { return lost_; }

 private:
  bool have_ = false;
  uint8_t last_ = 0;
  uint32_t lost_ = 0;
};

}  // namespace fcs
