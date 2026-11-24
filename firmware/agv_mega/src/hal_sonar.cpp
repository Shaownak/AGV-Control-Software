#include "hal_sonar.h"

#include <Arduino.h>
#include <avr/interrupt.h>

#include "fw_config.h"
#include "pins.h"

namespace hal {

namespace {
volatile uint8_t g_active = 0xFF;  // sensor being timed, 0xFF = none
volatile uint32_t g_rise_us = 0;
volatile uint32_t g_width_us = 0;
volatile bool g_have_rise = false;
volatile bool g_done = false;
volatile uint8_t g_done_index = 0;
}  // namespace

void sonar_begin() {
  for (uint8_t pin : pins::kSonarTrig) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, LOW);
  }
  DDRK = 0x00;   // A8..A15 inputs
  PORTK = 0x00;  // no pull-ups (HC-SR04 drives the echo line)
  PCMSK2 = 0x00;
  PCICR |= _BV(PCIE2);
}

void sonar_trigger(uint8_t index) {
  if (index >= 8) return;
  noInterrupts();
  g_active = index;
  g_have_rise = false;
  g_done = false;
  PCMSK2 = static_cast<uint8_t>(1u << index);
  interrupts();
  // The HC-SR04 needs a 10 us trigger pulse; this is the only busy-wait in the firmware.
  digitalWrite(pins::kSonarTrig[index], HIGH);
  delayMicroseconds(fw::kSonarTriggerPulseUs);
  digitalWrite(pins::kSonarTrig[index], LOW);
}

bool sonar_take_echo(uint8_t& index, uint32_t& width_us) {
  bool done;
  noInterrupts();
  done = g_done;
  if (done) {
    index = g_done_index;
    width_us = g_width_us;
    g_done = false;
  }
  interrupts();
  return done;
}

}  // namespace hal

ISR(PCINT2_vect) {
  using namespace hal;
  const uint8_t idx = g_active;
  if (idx >= 8) return;
  const bool high = (PINK >> idx) & 0x01;
  const uint32_t now = micros();
  if (high) {
    g_rise_us = now;
    g_have_rise = true;
  } else if (g_have_rise) {
    g_width_us = now - g_rise_us;
    g_done_index = idx;
    g_done = true;
    g_have_rise = false;
    g_active = 0xFF;
    PCMSK2 = 0x00;
  }
}
