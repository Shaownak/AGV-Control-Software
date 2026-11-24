#include "fcs_sonar.h"

#include <string.h>

namespace fcs {

uint16_t echo_us_to_mm(uint32_t width_us, uint16_t max_range_mm) {
  constexpr uint32_t kMaxPlausibleUs = 100000;  // also keeps the multiplication below in range
  if (width_us > kMaxPlausibleUs) return kSonarNoEchoMm;
  const uint32_t mm = (width_us * 1715UL + 5000UL) / 10000UL;
  return mm > max_range_mm ? kSonarNoEchoMm : static_cast<uint16_t>(mm);
}

int8_t SonarScheduler::poll(uint32_t now_us) {
  if (!started_) {
    started_ = true;
    since_us_ = now_us;
    state_ = kGap;
  }
  if (state_ == kGap) {
    if (now_us - since_us_ < p_.gap_us) return -1;
    state_ = kWaiting;
    since_us_ = now_us;
    echo_done_ = false;
    return static_cast<int8_t>(index_);
  }
  // Waiting for the echo of index_.
  if (echo_done_) {
    finish(echo_mm_, now_us);
  } else if (now_us - since_us_ > p_.echo_timeout_us) {
    finish(kSonarNoEchoMm, now_us);
  }
  return -1;
}

void SonarScheduler::on_echo(uint8_t index, uint32_t width_us) {
  if (state_ != kWaiting || index != index_) return;  // late echo from a previous sensor: ignore
  echo_mm_ = echo_us_to_mm(width_us, p_.max_range_mm);
  echo_done_ = true;
}

void SonarScheduler::finish(uint16_t mm, uint32_t now_us) {
  ranges_[index_] = mm;
  ++index_;
  if (index_ >= kSonarCount) {
    index_ = 0;
    memcpy(sweep_, ranges_, sizeof(sweep_));
    sweep_ready_ = true;
    have_sweep_ = true;
    last_sweep_us_ = now_us;
  }
  state_ = kGap;
  since_us_ = now_us;
}

bool SonarScheduler::take_sweep(uint16_t out[kSonarCount]) {
  if (!sweep_ready_) return false;
  memcpy(out, sweep_, sizeof(sweep_));
  sweep_ready_ = false;
  return true;
}

}  // namespace fcs
