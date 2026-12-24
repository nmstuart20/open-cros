#include "cros/dsp.h"

#include <cmath>

#include "cros/limits.h"

namespace cros {

namespace {
constexpr float kTwoPi = 6.283185307f;
constexpr float kFullScale = 32767.0f;

float clampf(float v, float lo, float hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}
}  // namespace

float dbToLinear(float db) { return std::pow(10.0f, db / 20.0f); }

float linearToDb(float linear) {
  if (linear <= 0.0f) return -1.0e9f;
  return 20.0f * std::log10(linear);
}

int32_t ceilingLsb(float ceiling_dbfs) {
  // Floor, so the integer ceiling never rounds above the dBFS ceiling.
  return static_cast<int32_t>(std::floor(dbToLinear(ceiling_dbfs) * kFullScale));
}

// ---------------------------------------------------------------------------

DcBlocker::DcBlocker(float cutoff_hz, float sample_rate_hz)
    : r_(std::exp(-kTwoPi * cutoff_hz / sample_rate_hz)) {}

float DcBlocker::process(float x) {
  if (!primed_) {
    x1_ = x;
    y1_ = 0.0f;
    primed_ = true;
  }
  const float y = x - x1_ + r_ * y1_;
  x1_ = x;
  y1_ = y;
  return y;
}

void DcBlocker::reset() {
  x1_ = 0.0f;
  y1_ = 0.0f;
  primed_ = false;
}

// ---------------------------------------------------------------------------

PeakLimiter::PeakLimiter(float ceiling_linear, float release_ms,
                         float sample_rate_hz)
    : ceiling_(ceiling_linear),
      release_coef_(std::exp(-1.0f / (release_ms * 0.001f * sample_rate_hz))) {}

float PeakLimiter::process(float x) {
  const float a = std::fabs(x);
  env_ = a > env_ ? a : env_ * release_coef_;
  last_gain_ = env_ > ceiling_ ? ceiling_ / env_ : 1.0f;
  return x * last_gain_;
}

// ---------------------------------------------------------------------------

GainRamp::GainRamp(float rise_db_per_s, float floor_db, float sample_rate_hz)
    : rise_db_per_s_(rise_db_per_s),
      floor_db_(floor_db),
      sample_rate_hz_(sample_rate_hz) {}

void GainRamp::setTarget(float target_db, bool muted) {
  target_db_ = target_db;
  muted_ = muted;
}

void GainRamp::beginBlock(std::size_t n, float* start, float* step) {
  float end_linear = 0.0f;
  if (!muted_) {
    const float start_db = silent() ? floor_db_ : current_db_;
    float end_db = target_db_;
    if (target_db_ > start_db) {
      const float rise =
          rise_db_per_s_ * static_cast<float>(n) / sample_rate_hz_;
      if (start_db + rise < target_db_) end_db = start_db + rise;
    }
    current_db_ = end_db;
    end_linear = dbToLinear(end_db);
  }
  *start = current_linear_;
  *step = n > 0 ? (end_linear - current_linear_) / static_cast<float>(n) : 0.0f;
  current_linear_ = end_linear;
}

// ---------------------------------------------------------------------------

RouteProcessor::RouteProcessor(float sample_rate_hz, GainStage stage)
    : stage_(stage),
      dc_(kDcBlockCutoffHz, sample_rate_hz),
      ramp_(stage == GainStage::kPreviewOutput ? kPreviewRiseDbPerS
                                              : kGainRiseDbPerS,
            kGainRampFloorDb, sample_rate_hz),
      limiter_(dbToLinear(kCeilingDbfsMin), kLimiterReleaseMs, sample_rate_hz),
      ceiling_dbfs_(kCeilingDbfsMin),
      ceiling_lsb_(ceilingLsb(kCeilingDbfsMin)) {}

void RouteProcessor::setCeilingDbfs(float ceiling_dbfs) {
  ceiling_dbfs_ = clampf(ceiling_dbfs, kCeilingDbfsMin, kCeilingDbfsMax);
  ceiling_lsb_ = ceilingLsb(ceiling_dbfs_);
  limiter_.setCeiling(dbToLinear(ceiling_dbfs_));
}

void RouteProcessor::setGain(float target_db, bool muted) {
  const float gain = stage_ == GainStage::kPreviewOutput
                         ? clampf(target_db, -kPreviewSpanDb, 0.0f)
                         : clampf(target_db, kGainDbMin, kGainDbAbsMax);
  ramp_.setTarget(gain, muted);
}

void RouteProcessor::process(const int16_t* in, int16_t* out, std::size_t n) {
  float g = 0.0f;
  float dg = 0.0f;
  ramp_.beginBlock(n, &g, &dg);
  const int32_t lim = ceiling_lsb_;
  for (std::size_t i = 0; i < n; ++i) {
    // The DC blocker always runs so its state stays settled while muted.
    const float x = static_cast<float>(in[i]) * (1.0f / 32768.0f);
    const float d = dc_.process(x);
    const float gain = g + dg * static_cast<float>(i);
    // Keep slider reductions effective even when speech hits the limiter.
    const float y = stage_ == GainStage::kPreviewOutput
                        ? limiter_.process(d * kPreviewMicScale) * gain
                        : limiter_.process(d * gain);
    if (limiter_.lastGain() < stats_.min_limiter_gain) {
      stats_.min_limiter_gain = limiter_.lastGain();
    }
    // Hard clip in the integer domain: no output sample can exceed the
    // ceiling, even if the limiter misses one.
    int32_t s = static_cast<int32_t>(std::lrint(y * kFullScale));
    if (s > lim) {
      s = lim;
      ++stats_.clipped_samples;
    } else if (s < -lim) {
      s = -lim;
      ++stats_.clipped_samples;
    }
    const int32_t mag = s < 0 ? -s : s;
    if (mag > stats_.peak_out_lsb) stats_.peak_out_lsb = mag;
    out[i] = static_cast<int16_t>(s);
  }
  stats_.samples += static_cast<uint32_t>(n);
}

RouteStats RouteProcessor::takeStats() {
  RouteStats s = stats_;
  stats_ = RouteStats();
  return s;
}

}  // namespace cros
