// Watchdog feed decisions and audio-stall detection.
//
// No Arduino or Teensy headers. The firmware owns the watchdog registers;
// this decides when feeding is allowed.
#pragma once

#include <cstdint>

namespace cros {

// Allows a watchdog feed only when both the main loop and the audio update
// have made progress since the last allowed feed. If either stops, feeding
// stops and the watchdog resets the board. That ends the buzz the output
// DMA makes by replaying its last buffer after an audio stall.
class ProgressGate {
 public:
  // Counters are free-running and may wrap.
  bool shouldFeed(uint32_t loop_count, uint32_t audio_count);

 private:
  bool have_last_ = false;
  uint32_t last_loop_ = 0;
  uint32_t last_audio_ = 0;
};

// Declares the audio stalled when its update counter has not changed for
// longer than timeout_ms. One audio block is 2.9 ms at 128 samples.
class StallDetector {
 public:
  explicit StallDetector(uint32_t timeout_ms) : timeout_ms_(timeout_ms) {}
  // Returns true while stalled.
  bool update(uint32_t now_ms, uint32_t audio_count);
  bool stalled() const { return stalled_; }

 private:
  uint32_t timeout_ms_;
  bool have_last_ = false;
  uint32_t last_count_ = 0;
  uint32_t last_change_ms_ = 0;
  bool stalled_ = false;
};

}  // namespace cros
