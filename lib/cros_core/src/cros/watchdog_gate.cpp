#include "cros/watchdog_gate.h"

namespace cros {

bool ProgressGate::shouldFeed(uint32_t loop_count, uint32_t audio_count) {
  if (!have_last_) {
    // First call: record a baseline; both must advance before a feed.
    have_last_ = true;
    last_loop_ = loop_count;
    last_audio_ = audio_count;
    return false;
  }
  if (loop_count == last_loop_ || audio_count == last_audio_) return false;
  last_loop_ = loop_count;
  last_audio_ = audio_count;
  return true;
}

bool StallDetector::update(uint32_t now_ms, uint32_t audio_count) {
  if (!have_last_ || audio_count != last_count_) {
    have_last_ = true;
    last_count_ = audio_count;
    last_change_ms_ = now_ms;
    stalled_ = false;
    return false;
  }
  if (static_cast<uint32_t>(now_ms - last_change_ms_) > timeout_ms_) {
    stalled_ = true;
  }
  return stalled_;
}

}  // namespace cros
