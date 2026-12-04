#include "input_meter_tap.h"

#include <Audio.h>  // AudioNoInterrupts / AudioInterrupts

void InputMeterTap::update() {
  for (unsigned ch = 0; ch < cros::kMicSlotCount; ++ch) {
    audio_block_t* block = receiveReadOnly(ch);
    if (block == nullptr) {
      window_[ch].addMissingBlock();
      continue;
    }
    window_[ch].add(block->data, AUDIO_BLOCK_SAMPLES);
    release(block);
  }
  ++updates_;
}

void InputMeterTap::takeWindow(cros::PeakAccumulator out[cros::kMicSlotCount],
                               uint32_t* updates) {
  AudioNoInterrupts();
  for (unsigned ch = 0; ch < cros::kMicSlotCount; ++ch) {
    out[ch] = window_[ch];
    window_[ch].reset();
  }
  if (updates != nullptr) *updates = updates_;
  AudioInterrupts();
}
