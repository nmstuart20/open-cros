// EVOLVE-BLOCK-START
// B6: a small recurrent network sets the gain of each frequency band for both microphones.
// `python/network.py` has the same in PyTorch, and `python/train.py` learns the weights.
use cros_abi::{BLOCK, Block, Out};
use cros_dsp::{Fft, sin_cos};

use crate::WEIGHTS;

/// Gains are chosen every 4 ms from the last 32 ms, and take effect 8 ms later. The work
/// for each choice is spread over the four blocks in between.
const HOP: usize = 64;
const PHASES: usize = HOP / BLOCK;
const FRAME: usize = 512;
const BINS: usize = FRAME / 2 + 1;
const TAPS: usize = 128;

const BANDS: usize = 48;
/// Centers of the bands, in steps of 31.25 Hz. Each fades into the next.
const CENTERS: [usize; BANDS] = [
    1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 13, 15, 16, 18, 20, 22, 24, 26, 29, 31, 34, 37, 41, 44, 48,
    52, 56, 61, 66, 71, 77, 83, 90, 97, 105, 113, 122, 132, 142, 153, 165, 177, 191, 205, 221, 238,
    256,
];
const LEAST_DB: f32 = -40.0;
const MOST_DB: f32 = 12.0;

const FEATURES: usize = 4 * BANDS;
const HIDDEN: usize = 112;

const FFT: Fft<FRAME> = Fft::new();
const WINDOW: [f32; FRAME] = window();

/// Rises slowly and falls within one hop, so that the newest sound counts.
const fn window() -> [f32; FRAME] {
    let mut window = [0.0; FRAME];
    let mut n = 0;
    while n < FRAME {
        let share = if n < FRAME - HOP {
            (n as f64 + 0.5) / (FRAME - HOP) as f64
        } else {
            1.0 - ((n + HOP - FRAME) as f64 + 0.5) / HOP as f64
        };
        let (sin, _) = sin_cos(core::f64::consts::FRAC_PI_2 * share);
        window[n] = (sin * sin) as f32;
        n += 1;
    }
    window
}

/// Where each layer starts in the weights file.
const MEAN: usize = 0;
const SCALE: usize = MEAN + 4 * FEATURES;
const ENTER: Layer<FEATURES> = Layer::after(SCALE + 4 * FEATURES, HIDDEN);
const FROM_INPUT: Layer<HIDDEN> = Layer::after(ENTER.end, 3 * HIDDEN);
const FROM_MEMORY: Layer<HIDDEN> = Layer::after(FROM_INPUT.end, 3 * HIDDEN);
const LEAVE: Layer<HIDDEN> = Layer::after(FROM_MEMORY.end, 2 * BANDS);
const _: () = assert!(WEIGHTS.len() == LEAVE.end, "wrong weights file");

fn float(at: usize) -> f32 {
    f32::from_le_bytes([
        WEIGHTS[at],
        WEIGHTS[at + 1],
        WEIGHTS[at + 2],
        WEIGHTS[at + 3],
    ])
}

/// A matrix times a vector, plus another vector. Each row of the matrix is a scale and
/// 8-bit steps of it.
struct Layer<const INPUTS: usize> {
    scales: usize,
    steps: usize,
    offsets: usize,
    end: usize,
}

impl<const INPUTS: usize> Layer<INPUTS> {
    const fn after(start: usize, outputs: usize) -> Self {
        let steps = start + 4 * outputs;
        let offsets = steps + outputs * INPUTS;
        Self {
            scales: start,
            steps,
            offsets,
            end: offsets + 4 * outputs,
        }
    }

    fn apply(&self, x: &[f32; INPUTS], y: &mut [f32]) {
        // Whole numbers of 16 bits, because a small processor adds those up faster.
        let largest = x.iter().fold(1e-9f32, |largest, x| largest.max(x.abs()));
        let unit = largest / 32767.0;
        let x = x.map(|x| (x / unit) as i16);
        for (row, y) in y.iter_mut().enumerate() {
            let start = self.steps + row * INPUTS;
            let steps = &WEIGHTS[start..start + INPUTS];
            let sum: i32 = steps
                .iter()
                .zip(&x)
                .map(|(&step, &x)| i32::from(step as i8) * i32::from(x))
                .sum();
            *y = sum as f32 * unit * float(self.scales + 4 * row) + float(self.offsets + 4 * row);
        }
    }
}

fn sigmoid(x: f32) -> f32 {
    1.0 / (1.0 + libm::expf(-x))
}

/// Calls `f` with each bin, the band below it, and how far it lies toward the next one.
fn each_bin(mut f: impl FnMut(usize, usize, f32)) {
    let mut band = 0;
    for bin in 0..BINS {
        while band + 2 < BANDS && bin >= CENTERS[band + 1] {
            band += 1;
        }
        let width = (CENTERS[band + 1] - CENTERS[band]) as f32;
        let share = bin.saturating_sub(CENTERS[band]) as f32 / width;
        f(bin, band, share);
    }
}

#[derive(Clone, Copy)]
struct Taps {
    good: [f32; TAPS],
    deaf: [f32; TAPS],
}

impl Taps {
    const SILENT: Self = Self {
        good: [0.0; TAPS],
        deaf: [0.0; TAPS],
    };
}

/// Newest sample last.
struct History([f32; FRAME + BLOCK]);

impl History {
    fn push(&mut self, x: &[f32; BLOCK]) {
        self.0.copy_within(BLOCK.., 0);
        self.0[FRAME..].copy_from_slice(x);
    }

    /// Sample `n` of the newest block, through a filter.
    fn play(&self, n: usize, taps: &[f32; TAPS]) -> f32 {
        let end = FRAME + n + 1;
        let recent = &self.0[end - TAPS..end];
        let mut sums = [0.0; 4];
        for (x, taps) in recent.rchunks_exact(4).zip(taps.chunks_exact(4)) {
            for i in 0..4 {
                sums[i] += x[3 - i] * taps[i];
            }
        }
        (sums[0] + sums[1]) + (sums[2] + sums[3])
    }
}

pub struct Algo {
    good: History,
    deaf: History,
    phase: usize,
    old: Taps,
    new: Taps,
    next: Taps,
    memory: [f32; HIDDEN],
    /// Between one block and the next.
    entered: [f32; HIDDEN],
    from_input: [f32; 3 * HIDDEN],
    from_memory: [f32; 3 * HIDDEN],
    /// Scratch space, kept here because the stack is small.
    re: [f32; FRAME],
    im: [f32; FRAME],
    features: [f32; FEATURES],
}

impl Algo {
    pub const fn new() -> Self {
        Self {
            good: History([0.0; FRAME + BLOCK]),
            deaf: History([0.0; FRAME + BLOCK]),
            phase: 0,
            old: Taps::SILENT,
            new: Taps::SILENT,
            next: Taps::SILENT,
            memory: [0.0; HIDDEN],
            entered: [0.0; HIDDEN],
            from_input: [0.0; 3 * HIDDEN],
            from_memory: [0.0; 3 * HIDDEN],
            re: [0.0; FRAME],
            im: [0.0; FRAME],
            features: [0.0; FEATURES],
        }
    }

    pub fn process(&mut self, x: &Block, y: &mut Out) {
        // The hop that just ended is still the newest sound in the history.
        if self.phase == 0 {
            self.listen();
            ENTER.apply(&self.features, &mut self.entered);
            for x in &mut self.entered {
                *x = x.max(0.0);
            }
        }
        self.good.push(&x.good);
        self.deaf.push(&x.deaf);
        for n in 0..BLOCK {
            let play = |taps: &Taps| self.good.play(n, &taps.good) + self.deaf.play(n, &taps.deaf);
            let share = (self.phase * BLOCK + n + 1) as f32 / HOP as f32;
            let sound = play(&self.old) * (1.0 - share) + play(&self.new) * share;
            y[n] = sound.clamp(-1.0, 1.0);
        }
        match self.phase {
            1 => FROM_INPUT.apply(&self.entered, &mut self.from_input),
            2 => {
                FROM_MEMORY.apply(&self.memory, &mut self.from_memory);
                self.remember();
            }
            3 => {
                self.choose_filters();
                self.old = self.new;
                self.new = self.next;
            }
            _ => {}
        }
        self.phase = (self.phase + 1) % PHASES;
    }

    /// Each band's level at either side, and how alike the two sides are.
    fn listen(&mut self) {
        let (re, im) = (&mut self.re, &mut self.im);
        for n in 0..FRAME {
            re[n] = self.good.0[BLOCK + n] * WINDOW[n];
            im[n] = self.deaf.0[BLOCK + n] * WINDOW[n];
        }
        FFT.forward(re, im);

        // Power at either side, and the real and imaginary parts of their product.
        let mut sums = [[0.0f32; BANDS]; 4];
        each_bin(|bin, band, share| {
            let mirror = (FRAME - bin) % FRAME;
            let good = [(re[bin] + re[mirror]) / 2.0, (im[bin] - im[mirror]) / 2.0];
            let deaf = [(im[bin] + im[mirror]) / 2.0, (re[mirror] - re[bin]) / 2.0];
            let found = [
                good[0] * good[0] + good[1] * good[1],
                deaf[0] * deaf[0] + deaf[1] * deaf[1],
                good[0] * deaf[0] + good[1] * deaf[1],
                good[1] * deaf[0] - good[0] * deaf[1],
            ];
            for (sums, found) in sums.iter_mut().zip(found) {
                sums[band] += found * (1.0 - share);
                sums[band + 1] += found * share;
            }
        });
        for band in 0..BANDS {
            let [good, deaf, real, imaginary] = sums.map(|sums| sums[band]);
            let scale = 1.0 / libm::sqrtf(good * deaf + 1e-20);
            let found = [
                libm::log10f(good + 1e-10),
                libm::log10f(deaf + 1e-10),
                real * scale,
                imaginary * scale,
            ];
            for (kind, x) in found.into_iter().enumerate() {
                let i = kind * BANDS + band;
                self.features[i] = (x - float(MEAN + 4 * i)) * float(SCALE + 4 * i);
            }
        }
    }

    /// One step of a gated recurrent unit.
    fn remember(&mut self) {
        for i in 0..HIDDEN {
            let at = |gate: usize| gate * HIDDEN + i;
            let sum = |gate: usize| self.from_input[at(gate)] + self.from_memory[at(gate)];
            let (reset, keep) = (sigmoid(sum(0)), sigmoid(sum(1)));
            let new = libm::tanhf(self.from_input[at(2)] + reset * self.from_memory[at(2)]);
            self.memory[i] = (1.0 - keep) * new + keep * self.memory[i];
        }
    }

    /// Turns the gains into minimum-phase filters, both in the same transforms.
    fn choose_filters(&mut self) {
        let mut gains = [0.0; 2 * BANDS];
        LEAVE.apply(&self.memory, &mut gains);
        for gain in &mut gains {
            let db = LEAST_DB + (MOST_DB - LEAST_DB) * sigmoid(*gain);
            *gain = db * (core::f32::consts::LN_10 / 20.0);
        }

        let (re, im) = (&mut self.re, &mut self.im);
        each_bin(|bin, band, share| {
            let gain = |side: usize| {
                let gains = &gains[side * BANDS..];
                gains[band] * (1.0 - share) + gains[band + 1] * share
            };
            let mirror = (FRAME - bin) % FRAME;
            (re[bin], im[bin]) = (gain(0), gain(1));
            (re[mirror], im[mirror]) = (re[bin], im[bin]);
        });
        FFT.inverse(re, im);
        for n in 1..FRAME / 2 {
            re[n] *= 2.0;
            im[n] *= 2.0;
            (re[FRAME - n], im[FRAME - n]) = (0.0, 0.0);
        }
        FFT.forward(re, im);
        for bin in 0..BINS {
            let mirror = (FRAME - bin) % FRAME;
            let good = exp([(re[bin] + re[mirror]) / 2.0, (im[bin] - im[mirror]) / 2.0]);
            let deaf = exp([(im[bin] + im[mirror]) / 2.0, (re[mirror] - re[bin]) / 2.0]);
            (re[bin], im[bin]) = (good[0] - deaf[1], good[1] + deaf[0]);
            (re[mirror], im[mirror]) = (good[0] + deaf[1], deaf[0] - good[1]);
        }
        FFT.inverse(re, im);
        const FADE: usize = TAPS / 2;
        for n in 0..TAPS {
            let share = (n.saturating_sub(FADE) as f32 + 0.5) / FADE as f32;
            let cos = libm::cosf(core::f32::consts::FRAC_PI_2 * share);
            let fade = if n < FADE { 1.0 } else { cos * cos };
            self.next.good[n] = re[n] * fade;
            self.next.deaf[n] = im[n] * fade;
        }
    }
}

/// Of a complex number.
fn exp([re, im]: [f32; 2]) -> [f32; 2] {
    let size = libm::expf(re);
    [size * libm::cosf(im), size * libm::sinf(im)]
}
// EVOLVE-BLOCK-END
