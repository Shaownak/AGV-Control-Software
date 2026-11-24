// Arduino Mega 2560 pin map.
//
// TODO(hardware): NO WIRING DIAGRAM YET. These are *proposed* assignments chosen to fit the Mega's
// peripherals (the 8 sonar echoes share port K so one pin-change interrupt serves all of them; I2C is
// fixed on 20/21). Confirm every pin against the real harness before powering the robot, and see the
// electrical notes below. Logged in progress.md under "Blockers / needs human".
#pragma once

#include <stdint.h>

namespace pins {

// Steering steppers (TB6600: STEP/DIR/ENA). Module 0 = left, 1 = right.
constexpr uint8_t kStep[2] = {22, 25};
constexpr uint8_t kDir[2] = {23, 26};
constexpr uint8_t kEnable[2] = {24, 27};
constexpr bool kEnableActiveLow = true;  // TODO(hardware): TB6600 ENA wiring (ENA- to pin, ENA+ to 5 V?)

// Inductive homing sensors LJ12A3-4-Z/BX (NPN, NO): output pulls low when metal is present.
// TODO(hardware): these sensors run on 6-36 V; the output must reach the Mega through a level interface
// (optocoupler or divider/clamp). Never connect a pull-up to the sensor supply directly to a Mega pin.
constexpr uint8_t kHome[2] = {28, 29};
constexpr bool kHomeActiveLow = true;

// Bumper limit switches, one per corner: FL, FR, RL, RR. Switch to GND, internal pull-up.
constexpr uint8_t kBumper[4] = {30, 31, 32, 33};
constexpr bool kBumperActiveLow = true;  // TODO(hardware): NO or NC switches?

// E-stop state inputs (the E-stop buttons themselves are in series with the contactor coil).
constexpr uint8_t kEstop[2] = {34, 35};
constexpr bool kEstopActiveLow = false;  // TODO(hardware): how the E-stop state is sensed (aux contact / opto)

// HC-SR04 sonars: triggers on 36..43, echoes on A8..A15 (= port K, PCINT16..23).
constexpr uint8_t kSonarTrig[8] = {36, 37, 38, 39, 40, 41, 42, 43};
// Echo pins are A8..A15; bit i of PINK is sonar i.

// Motor contactor coil MOSFET. HIGH = contactor closed.
// TODO(hardware): the MOSFET gate MUST have a pull-down resistor so the contactor opens while the Mega
// resets (pins are inputs during reset / watchdog reset / bootloader).
constexpr uint8_t kContactor = 44;

// Signal tower (via MOSFET/relay): red, amber, green, buzzer.
constexpr uint8_t kTower[4] = {45, 46, 47, 48};

// WS2812B LED strip data.
constexpr uint8_t kLedData = 6;

}  // namespace pins
