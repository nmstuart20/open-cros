// Teensy Audio library adapter: a 2-input AudioStream sink that feeds each
// channel into a hardware-independent cros::PeakAccumulator.
#pragma once

#include <Arduino.h>
#include <AudioStream.h>

#include "cros/input_meter.h"

class InputMeterTap : public AudioStream {
 public:
  InputMeterTap() : AudioStream(cros::kMicSlotCount, input_queue_) {}

  // Runs in the audio software interrupt.
  void update() override;

  // Called from loop(): copies the current window and starts a new one.
  // Masks the audio interrupt only for the copy.
  void takeWindow(cros::PeakAccumulator out[cros::kMicSlotCount],
                  uint32_t* updates);

 private:
  audio_block_t* input_queue_[cros::kMicSlotCount];
  cros::PeakAccumulator window_[cros::kMicSlotCount];
  uint32_t updates_ = 0;
};
