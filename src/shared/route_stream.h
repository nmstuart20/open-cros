// Teensy Audio library adapter for cros::RouteProcessor: one input (front
// mic), one output (to the codec's right channel).
#pragma once

#include <Arduino.h>
#include <AudioStream.h>

#include "cros/dsp.h"

class RouteStream : public AudioStream {
 public:
  RouteStream();

  // Runs in the audio software interrupt.
  void update() override;

  // Called from loop(). Each masks the audio interrupt only for the copy.
  void setGain(float target_db, bool muted);
  void setCeilingDbfs(float ceiling_dbfs);
  cros::RouteStats takeStats();
  bool gainSilent();
  float gainNowDb();
  uint32_t updates();

 private:
  audio_block_t* input_queue_[1];
  cros::RouteProcessor processor_;
  volatile uint32_t updates_ = 0;
};
