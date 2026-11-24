// COBS (Consistent Overhead Byte Stuffing) and CRC16-CCITT-FALSE.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace fcs {

// Worst-case encoded size of `len` input bytes (without the 0x00 delimiter).
constexpr size_t cobs_max_encoded(size_t len) {
  return len + len / 254 + 1;
}

// Encodes `len` bytes into `out` (no trailing 0x00). Returns encoded length, 0 if `cap` is too small.
size_t cobs_encode(const uint8_t* in, size_t len, uint8_t* out, size_t cap);

// Decodes a COBS block (without the 0x00 delimiter). Returns decoded length, or 0 on malformed input
// or if `cap` is too small. (An empty packet is not valid in this protocol, so 0 always means error.)
size_t cobs_decode(const uint8_t* in, size_t len, uint8_t* out, size_t cap);

// CRC16-CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, xorout 0. crc("123456789") == 0x29B1.
uint16_t crc16_ccitt(const uint8_t* data, size_t len, uint16_t crc = 0xFFFF);

}  // namespace fcs
