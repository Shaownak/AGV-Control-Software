#include "fcs_cobs.h"

namespace fcs {

size_t cobs_encode(const uint8_t* in, size_t len, uint8_t* out, size_t cap) {
  if (cap < cobs_max_encoded(len)) return 0;
  size_t code_pos = 0;
  size_t out_pos = 1;
  uint8_t code = 1;
  for (size_t i = 0; i < len; ++i) {
    if (in[i] == 0) {
      out[code_pos] = code;
      code_pos = out_pos++;
      code = 1;
    } else {
      out[out_pos++] = in[i];
      ++code;
      if (code == 0xFF) {
        out[code_pos] = code;
        code_pos = out_pos++;
        code = 1;
      }
    }
  }
  out[code_pos] = code;
  return out_pos;
}

size_t cobs_decode(const uint8_t* in, size_t len, uint8_t* out, size_t cap) {
  size_t in_pos = 0;
  size_t out_pos = 0;
  while (in_pos < len) {
    const uint8_t code = in[in_pos++];
    if (code == 0) return 0;  // delimiter inside a block
    for (uint8_t i = 1; i < code; ++i) {
      if (in_pos >= len || in[in_pos] == 0 || out_pos >= cap) return 0;
      out[out_pos++] = in[in_pos++];
    }
    if (code != 0xFF && in_pos < len) {
      if (out_pos >= cap) return 0;
      out[out_pos++] = 0;
    }
  }
  return out_pos;
}

uint16_t crc16_ccitt(const uint8_t* data, size_t len, uint16_t crc) {
  for (size_t i = 0; i < len; ++i) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (uint8_t b = 0; b < 8; ++b) {
      crc = (crc & 0x8000) ? static_cast<uint16_t>((crc << 1) ^ 0x1021) : static_cast<uint16_t>(crc << 1);
    }
  }
  return crc;
}

}  // namespace fcs
