#include "route_stream.h"

#include <Audio.h>  // AudioNoInterrupts / AudioInterrupts

#include "cros/limits.h"

namespace {
#ifdef CROS_PREVIEW_BUILD
constexpr auto kStage = cros::GainStage::kPreviewOutput;
#else
constexpr auto kStage = cros::GainStage::kInput;
#endif
}  // namespace

RouteStream::RouteStream()
    : AudioStream(1, input_queue_), processor_(AUDIO_SAMPLE_RATE_EXACT, kStage) {}

void RouteStream::update() {
  ++updates_;
  audio_block_t* in = receiveReadOnly(0);
  // No input block: send nothing. AudioOutputI2S plays silence for a
  // missing block, and the DSP state is left untouched.
  if (in == nullptr) return;
  audio_block_t* out = allocate();
  if (out == nullptr) {
    release(in);
    return;
  }
  processor_.process(in->data, out->data, AUDIO_BLOCK_SAMPLES);
  transmit(out, 0);
  release(out);
  release(in);
}

void RouteStream::setGain(float target_db, bool muted) {
  AudioNoInterrupts();
  processor_.setGain(target_db, muted);
  AudioInterrupts();
}

void RouteStream::setCeilingDbfs(float ceiling_dbfs) {
  AudioNoInterrupts();
  processor_.setCeilingDbfs(ceiling_dbfs);
  AudioInterrupts();
}

cros::RouteStats RouteStream::takeStats() {
  AudioNoInterrupts();
  cros::RouteStats s = processor_.takeStats();
  AudioInterrupts();
  return s;
}

bool RouteStream::gainSilent() {
  AudioNoInterrupts();
  const bool s = processor_.ramp().silent();
  AudioInterrupts();
  return s;
}

float RouteStream::gainNowDb() {
  AudioNoInterrupts();
  const float db = processor_.ramp().currentDb();
  AudioInterrupts();
  return db;
}

uint32_t RouteStream::updates() { return updates_; }
