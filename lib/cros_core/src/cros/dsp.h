// Hardware-independent DSP for the Phase 1 route:
//   front mic -> DC blocker -> ramped gain -> peak limiter -> hard clip.
//
// No Arduino or Teensy headers. Compiled by both the Teensy targets and the
// native host tests. Not thread-safe: the firmware calls process() from the
// audio interrupt and changes parameters with that interrupt masked.
#pragma once

#include <cstddef>
#include <cstdint>

namespace cros {

float dbToLinear(float db);
// Returns a very large negative value for 0.
float linearToDb(float linear);

// Largest 16-bit magnitude allowed at a ceiling in dBFS (full scale = 32767).
int32_t ceilingLsb(float ceiling_dbfs);

// First-order DC blocker: y[n] = x[n] - x[n-1] + r * y[n-1].
// The first sample primes the state so a constant offset produces no step.
class DcBlocker {
 public:
  DcBlocker(float cutoff_hz, float sample_rate_hz);
  float process(float x);
  void reset();

 private:
  float r_;
  float x1_ = 0.0f;
  float y1_ = 0.0f;
  bool primed_ = false;
};

// Zero-lookahead sample-peak limiter with instant attack. The envelope
// tracks |x| upward immediately and decays with the release time, so
// |output| <= ceiling for every sample (up to float rounding; the hard clip
// that follows makes it exact).
class PeakLimiter {
 public:
  PeakLimiter(float ceiling_linear, float release_ms, float sample_rate_hz);
  void setCeiling(float ceiling_linear) { ceiling_ = ceiling_linear; }
  float ceiling() const { return ceiling_; }
  float process(float x);
  // Gain applied to the most recent sample, 0 < g <= 1.
  float lastGain() const { return last_gain_; }

 private:
  float ceiling_;
  float release_coef_;
  float env_ = 0.0f;
  float last_gain_ = 1.0f;
};

// Output gain with a bounded rise rate. Gain moves linearly in amplitude
// across each block between block-end values, so there are no steps
// inside a block.
class GainRamp {
 public:
  GainRamp(float rise_db_per_s, float floor_db, float sample_rate_hz);
  // muted forces the gain to zero by the end of the next block.
  void setTarget(float target_db, bool muted);
  // Plans the next n samples: sample i gets start + i * step.
  void beginBlock(std::size_t n, float* start, float* step);
  bool silent() const { return current_linear_ == 0.0f; }
  float currentLinear() const { return current_linear_; }
  // Current gain in dB; meaningless while silent().
  float currentDb() const { return current_db_; }

 private:
  float rise_db_per_s_;
  float floor_db_;
  float sample_rate_hz_;
  float target_db_ = 0.0f;
  bool muted_ = true;
  float current_linear_ = 0.0f;
  float current_db_ = 0.0f;
};

struct RouteStats {
  int32_t peak_out_lsb = 0;        // largest |output sample|
  float min_limiter_gain = 1.0f;   // deepest limiter gain reduction
  uint32_t clipped_samples = 0;    // samples the hard clip had to change
  uint32_t samples = 0;
};

// The complete route for one channel of 16-bit samples.
enum class GainStage { kInput, kPreviewOutput };

class RouteProcessor {
 public:
  explicit RouteProcessor(float sample_rate_hz,
                          GainStage stage = GainStage::kInput);

  // Clamped to [kCeilingDbfsMin, kCeilingDbfsMax].
  void setCeilingDbfs(float ceiling_dbfs);
  float ceilingDbfs() const { return ceiling_dbfs_; }
  // Normal input gain is bounded by the calibration limits. Preview
  // attenuates after limiting. Mute reaches silence within one block.
  void setGain(float target_db, bool muted);

  void process(const int16_t* in, int16_t* out, std::size_t n);

  const GainRamp& ramp() const { return ramp_; }
  // Returns statistics since the last call and starts a new window.
  RouteStats takeStats();

 private:
  const GainStage stage_;
  DcBlocker dc_;
  GainRamp ramp_;
  PeakLimiter limiter_;
  float ceiling_dbfs_;
  int32_t ceiling_lsb_;
  RouteStats stats_;
};

}  // namespace cros
