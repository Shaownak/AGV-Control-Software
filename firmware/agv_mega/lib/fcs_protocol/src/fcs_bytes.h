// Little-endian byte writer/reader used by the serial protocol (docs/serial_protocol.md).
// Portable C++ (no Arduino headers) so it is unit-tested natively.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace fcs {

class ByteWriter {
 public:
  ByteWriter(uint8_t* buf, size_t cap) : buf_(buf), cap_(cap) {}

  void u8(uint8_t v) {
    if (pos_ + 1 > cap_) {
      ok_ = false;
      return;
    }
    buf_[pos_++] = v;
  }
  void u16(uint16_t v) {
    u8(static_cast<uint8_t>(v & 0xFF));
    u8(static_cast<uint8_t>(v >> 8));
  }
  void i16(int16_t v) { u16(static_cast<uint16_t>(v)); }
  void u32(uint32_t v) {
    u16(static_cast<uint16_t>(v & 0xFFFF));
    u16(static_cast<uint16_t>(v >> 16));
  }
  void i32(int32_t v) { u32(static_cast<uint32_t>(v)); }
  void bytes(const uint8_t* src, size_t n) {
    for (size_t i = 0; i < n; ++i) u8(src[i]);
  }

  size_t size() const { return pos_; }
  bool ok() const { return ok_; }

 private:
  uint8_t* buf_;
  size_t cap_;
  size_t pos_ = 0;
  bool ok_ = true;
};

class ByteReader {
 public:
  ByteReader(const uint8_t* buf, size_t len) : buf_(buf), len_(len) {}

  uint8_t u8() {
    if (pos_ + 1 > len_) {
      ok_ = false;
      return 0;
    }
    return buf_[pos_++];
  }
  uint16_t u16() {
    const uint16_t lo = u8();
    const uint16_t hi = u8();
    return static_cast<uint16_t>(lo | (hi << 8));
  }
  int16_t i16() { return static_cast<int16_t>(u16()); }
  uint32_t u32() {
    const uint32_t lo = u16();
    const uint32_t hi = u16();
    return lo | (hi << 16);
  }
  int32_t i32() { return static_cast<int32_t>(u32()); }

  size_t remaining() const { return pos_ <= len_ ? len_ - pos_ : 0; }
  // True if every read stayed in bounds and the whole buffer was consumed.
  bool done() const { return ok_ && pos_ == len_; }
  bool ok() const { return ok_; }

 private:
  const uint8_t* buf_;
  size_t len_;
  size_t pos_ = 0;
  bool ok_ = true;
};

}  // namespace fcs
