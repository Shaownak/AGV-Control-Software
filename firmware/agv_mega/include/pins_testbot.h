// Pin map of the test bot (env:testbot, docs/testbot.md): 4-wheel skid-steer bot, the two left motors in
// parallel on IBT-2 #1, the two right motors on IBT-2 #2. Chosen by us (no fixed harness): wire it like this.
#pragma once

#include <stdint.h>

namespace tb_pins {

// IBT-2 (BTS7960) inputs. RPWM = forward, LPWM = reverse (swap the motor wires or set motor_invert on the Pi
// if a side runs backwards). PWM pins on timers 3/4 (pins 5/6) and 2 (pins 9/10); timer 0 (millis) untouched.
constexpr uint8_t kRpwm[2] = {5, 9};   // left, right
constexpr uint8_t kLpwm[2] = {6, 10};  // left, right
// R_EN and L_EN of one IBT-2 tied together to one pin. HIGH = bridge enabled. Fit a 10 kOhm pull-down from
// each EN pin to GND so both bridges stay off while the Mega resets or is unplugged.
constexpr uint8_t kEnable[2] = {22, 23};  // left, right

// Optional E-stop button sense: a normally-closed button between this pin and GND (internal pull-up).
// Pressed or a broken wire reads HIGH = stop. The button itself should also cut the motor battery.
constexpr bool kEstopFitted = false;  // set true once the button is wired
constexpr uint8_t kEstop = 2;

// On-board LED: on = motion enabled, slow blink = ready (heartbeat, not enabled), fast blink = fault/no Pi.
constexpr uint8_t kStatusLed = 13;

}  // namespace tb_pins
