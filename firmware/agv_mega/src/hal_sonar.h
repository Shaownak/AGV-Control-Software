// HC-SR04 echo timing with the port-K pin-change interrupt (echo pins A8..A15).
#pragma once

#include <stdint.h>

namespace hal {

void sonar_begin();
// Fire the trigger of sensor `index` (10 us pulse) and arm echo capture for it.
void sonar_trigger(uint8_t index);
// True once per measured echo: index and pulse width in microseconds.
bool sonar_take_echo(uint8_t& index, uint32_t& width_us);

}  // namespace hal
