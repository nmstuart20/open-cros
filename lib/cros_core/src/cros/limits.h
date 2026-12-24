// Compile-time safety bounds and fixed DSP settings for the Phase 1 route.
//
// No Arduino or Teensy headers. Calibration records and user controls are
// validated against these bounds and can only narrow them, never widen them.
#pragma once

#include <cstddef>

namespace cros {

constexpr float kSampleRateHz = 44100.0f;

// Routing: the front mic (left I2S2 slot) feeds the right headphone channel.
// Channel numbers follow the Teensy Audio library: 0 = left, 1 = right.
constexpr std::size_t kRouteInputChannel = 0;   // AudioInputI2S2 left = front
constexpr std::size_t kRouteOutputChannel = 1;  // AudioOutputI2S right
constexpr std::size_t kSilentOutputChannel = 0;

// SGTL5000 headphone amplifier gain used by the normal target. The register
// moves in 0.5 dB steps from +12 dB down to -51.5 dB. Kept low on purpose;
// a calibration record is only valid for the codec gain it was measured at.
constexpr float kCodecHpGainDb = -6.0f;

// Limiter ceiling in dBFS. A calibration may only choose a value in range.
// The maximum leaves room for inter-sample peaks above the sample peak.
constexpr float kCeilingDbfsMax = -1.0f;
constexpr float kCeilingDbfsMin = -40.0f;

// Slider gain steps. Step 1 is kGainDbMin; each step adds kGainStepDb up to
// the calibration's maximum, which may not exceed kGainDbAbsMax.
constexpr float kGainDbMin = 0.0f;
constexpr float kGainStepDb = 2.0f;
constexpr float kGainDbAbsMax = 40.0f;

// DC blocker. The SPH0645 carries a DC offset near -25 dBFS; remove it
// before any gain so it cannot use up limiter headroom or reach the EarPod.
constexpr float kDcBlockCutoffHz = 20.0f;

// Limiter release (instant attack, zero lookahead).
constexpr float kLimiterReleaseMs = 100.0f;

// Bench preview only. Boost the mic before limiting, then attenuate the
// limited signal with the slider. Unity is still the top slider step.
constexpr float kPreviewMicScale = 2.5118864f;  // +8 dB
constexpr float kPreviewSpanDb = 36.0f;
constexpr float kPreviewRiseDbPerS = 12.0f;

// Normal gain increases start at kGainRampFloorDb after silence.
// Decreases and mute take effect within one block.
constexpr float kGainRiseDbPerS = 40.0f;
constexpr float kGainRampFloorDb = -60.0f;

}  // namespace cros
