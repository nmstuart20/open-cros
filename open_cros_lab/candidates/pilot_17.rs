// EVOLVE-BLOCK-START
// Band-wise CROS with a scene check: each band plays the deaf side while it hears the
// talker better, and the whole output is turned down unless the talker is on the deaf
// side or the good ear is the noisier one.
use cros_abi::{BLOCK, Block, Out};
use cros_dsp::{Biquad, Smoother};

const BANDS: usize = 5;

/// Deaf-side advantage at which a band starts to open, and the width of the ramp.
const ADVANTAGE_START_DB: f32 = 1.0;
const ADVANTAGE_RANGE_DB: f32 = 5.0;
/// Weight of the raw level difference next to the difference in level above the floor.
const LEVEL_WEIGHT: f32 = 0.5;
/// Extra deaf-side noise floor at which the veto starts, and the width of the ramp.
const VETO_START_DB: f32 = 0.0;
const VETO_RANGE_DB: f32 = 5.0;
/// Deaf-side level above its floor at which a band counts as active.
const PRESENCE_START_DB: f32 = 2.0;
const PRESENCE_RANGE_DB: f32 = 6.0;
/// Extra good-side noise floor at which the boost starts, and the width of the ramp.
const BOOST_START_DB: f32 = 1.0;
const BOOST_RANGE_DB: f32 = 5.0;
/// Most gain added on top of the natural level (1.0 is +6 dB in total).
const BOOST: f32 = 1.0;

/// Level above the floor at which a block counts as a speech peak.
const PEAK_DB: f32 = 4.0;
/// Share of speech-peak energy kept from one block to the next (about 1 s).
const EVIDENCE_KEEP: f32 = 0.999;
/// Deaf-over-good speech-peak energy at which the talker counts as on the deaf side.
const SIDE_START_DB: f32 = -0.5;
const SIDE_RANGE_DB: f32 = 2.5;
/// Extra good-side noise floor, averaged over the upper bands, that also opens the output.
const NOISIER_START_DB: f32 = 1.0;
const NOISIER_RANGE_DB: f32 = 3.0;
/// Gain left when neither cue favours the deaf side.
const MIN_TRUST: f32 = 0.2;

const FLOOR_RISE_DB_PER_BLOCK: f32 = 0.005;
const WARMUP_BLOCKS: u32 = 30;
const FLOOR_AVERAGE_BLOCKS: u32 = 20;
/// Per-sample shares: about 2 ms to open and 20 ms to close.
const ATTACK: f32 = 1.0 / 32.0;
const RELEASE: f32 = 1.0 / 320.0;

struct Level {
    fast: Smoother,
    slow: f32,
    floor_db: f32,
}

impl Level {
    const fn new() -> Self {
        Self {
            fast: Smoother::new(4.0, 0.0),
            slow: 0.0,
            floor_db: 0.0,
        }
    }

    /// Returns the present level and the noise floor, both in dB.
    fn process(&mut self, power: f32, count: u32) -> (f32, f32) {
        self.slow += (power - self.slow) / count.min(FLOOR_AVERAGE_BLOCKS) as f32;
        let slow_db = 10.0 * libm::log10f(self.slow + 1e-14);
        self.floor_db = if count <= WARMUP_BLOCKS {
            slow_db
        } else {
            slow_db.min(self.floor_db + FLOOR_RISE_DB_PER_BLOCK)
        };
        let level_db = 10.0 * libm::log10f(self.fast.process(power) + 1e-14);
        (level_db, self.floor_db)
    }

    /// The present power if it stands out from the floor, else nothing.
    fn peak(&self, level_db: f32) -> f32 {
        if level_db - self.floor_db > PEAK_DB {
            self.fast.value
        } else {
            0.0
        }
    }
}

/// Position of `x` on a ramp from 0 at `start` to 1 at `start + range`.
fn ramp(x: f32, start: f32, range: f32) -> f32 {
    ((x - start) / range).clamp(0.0, 1.0)
}

/// What one band tells the scene check.
struct Cues {
    good_peak: f32,
    deaf_peak: f32,
    good_noisier_db: f32,
}

struct Band {
    good_high: Biquad,
    good_low: Biquad,
    deaf_high: Biquad,
    deaf_low: Biquad,
    good: Level,
    deaf: Level,
    gain: f32,
    sign: f32,
}

impl Band {
    const fn new(from_hz: f32, to_hz: f32, sign: f32) -> Self {
        Self {
            good_high: Biquad::high_pass(from_hz),
            good_low: Biquad::low_pass(to_hz),
            deaf_high: Biquad::high_pass(from_hz),
            deaf_low: Biquad::low_pass(to_hz),
            good: Level::new(),
            deaf: Level::new(),
            gain: 0.0,
            sign,
        }
    }

    fn process(&mut self, x: &Block, count: u32, trust: f32, y: &mut Out) -> Cues {
        let mut deaf = [0.0; BLOCK];
        let mut good_power = 0.0;
        let mut deaf_power = 0.0;
        for n in 0..BLOCK {
            let g = self.good_low.process(self.good_high.process(x.good[n]));
            deaf[n] = self.deaf_low.process(self.deaf_high.process(x.deaf[n]));
            good_power += g * g;
            deaf_power += deaf[n] * deaf[n];
        }
        let (good_db, good_floor) = self.good.process(good_power / BLOCK as f32, count);
        let (deaf_db, deaf_floor) = self.deaf.process(deaf_power / BLOCK as f32, count);

        let deaf_above = deaf_db - deaf_floor;
        let advantage = deaf_above - (good_db - good_floor) + LEVEL_WEIGHT * (deaf_db - good_db);
        let open = ramp(advantage, ADVANTAGE_START_DB, ADVANTAGE_RANGE_DB);
        let veto = ramp(deaf_floor - good_floor, VETO_START_DB, VETO_RANGE_DB);
        let presence = ramp(deaf_above, PRESENCE_START_DB, PRESENCE_RANGE_DB);
        let boost = BOOST * ramp(good_floor - deaf_floor, BOOST_START_DB, BOOST_RANGE_DB);
        let target = trust * open * (1.0 - veto) * presence * (1.0 + boost);

        let share = if target > self.gain { ATTACK } else { RELEASE };
        for n in 0..BLOCK {
            self.gain += share * (target - self.gain);
            y[n] += self.sign * self.gain * deaf[n];
        }

        Cues {
            good_peak: self.good.peak(good_db),
            deaf_peak: self.deaf.peak(deaf_db),
            good_noisier_db: good_floor - deaf_floor,
        }
    }
}

pub struct Algo {
    bands: [Band; BANDS],
    good_evidence: f32,
    deaf_evidence: f32,
    trust: f32,
    count: u32,
}

impl Algo {
    pub const fn new() -> Self {
        Self {
            bands: [
                Band::new(500.0, 1000.0, 1.0),
                Band::new(1000.0, 1700.0, -1.0),
                Band::new(1700.0, 2800.0, 1.0),
                Band::new(2800.0, 4400.0, -1.0),
                Band::new(4400.0, 7000.0, 1.0),
            ],
            good_evidence: 0.0,
            deaf_evidence: 0.0,
            trust: MIN_TRUST,
            count: 0,
        }
    }

    pub fn process(&mut self, x: &Block, y: &mut Out) {
        self.count = self.count.saturating_add(1);
        *y = [0.0; BLOCK];
        self.good_evidence *= EVIDENCE_KEEP;
        self.deaf_evidence *= EVIDENCE_KEEP;
        let mut noisier_db = 0.0;
        for (index, band) in self.bands.iter_mut().enumerate() {
            let cues = band.process(x, self.count, self.trust, y);
            // The head shadows little below 1 kHz, so the lowest band says nothing.
            if index > 0 {
                self.good_evidence += cues.good_peak;
                self.deaf_evidence += cues.deaf_peak;
                noisier_db += cues.good_noisier_db / (BANDS - 1) as f32;
            }
        }
        let side_db =
            10.0 * libm::log10f((self.deaf_evidence + 1e-14) / (self.good_evidence + 1e-14));
        let talker = ramp(side_db, SIDE_START_DB, SIDE_RANGE_DB);
        let noise = ramp(noisier_db, NOISIER_START_DB, NOISIER_RANGE_DB);
        self.trust = MIN_TRUST + (1.0 - MIN_TRUST) * talker.max(noise);

        for sample in y.iter_mut() {
            *sample = sample.clamp(-1.0, 1.0);
        }
    }
}
// EVOLVE-BLOCK-END
