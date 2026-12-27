//! For `firmware/`, which is in C. Its `kit.h` declares the same. All of these may only be called
//! from the one thread that handles sound.
#![allow(unsafe_code)]

use cros_abi::MICS;

use crate::{Heard, Kit, Played};

static mut KIT: Kit = Kit::new();

#[cfg(not(feature = "b8"))]
static mut UNIT: crate::NoUnit = crate::NoUnit;
#[cfg(all(feature = "b8", feature = "software-unit"))]
static mut UNIT: emulated::Emulated = emulated::Emulated(crate::SoftwareUnit::new());
#[cfg(all(feature = "b8", not(feature = "software-unit")))]
static mut UNIT: neural::Neural = neural::Neural::new();

#[cfg(all(feature = "b8", feature = "software-unit"))]
mod emulated {
    use crate::{FEATURES, GAINS, SoftwareUnit, Unit};

    unsafe extern "C" {
        /// In `main.c`. The kit's processor doesn't do this part, so its time doesn't count.
        fn kit_leave_out(running: bool);
    }

    pub struct Emulated(pub SoftwareUnit);

    impl Unit for Emulated {
        fn start(&mut self, features: &[f32; FEATURES]) -> bool {
            // SAFETY: it only looks at the clock.
            unsafe { kit_leave_out(true) };
            let worked = self.0.start(features);
            // SAFETY: as above.
            unsafe { kit_leave_out(false) };
            worked
        }

        fn finish(&mut self, gains: &mut [f32; GAINS]) -> bool {
            self.0.finish(gains)
        }
    }
}

#[cfg(all(feature = "b8", not(feature = "software-unit")))]
mod neural {
    use crate::{FEATURES, GAINS, Unit};

    unsafe extern "C" {
        /// In `unit.c`.
        fn unit_start(features: *const i16) -> bool;
        fn unit_finish(gains: *mut i16) -> bool;
        /// What a step of 1 stands for in the features.
        static unit_feature_step: f32;
    }

    pub struct Neural {
        features: [i16; FEATURES],
        gains: [i16; GAINS],
    }

    impl Neural {
        pub const fn new() -> Self {
            Self {
                features: [0; FEATURES],
                gains: [0; GAINS],
            }
        }
    }

    impl Unit for Neural {
        fn start(&mut self, features: &[f32; FEATURES]) -> bool {
            // SAFETY: a constant in `unit.c`.
            let steps = 1.0 / unsafe { unit_feature_step };
            for (whole, x) in self.features.iter_mut().zip(features) {
                let x = x * steps;
                *whole = (x + if x < 0.0 { -0.5 } else { 0.5 }).clamp(-32767.0, 32767.0) as i16;
            }
            // SAFETY: it reads `FEATURES` numbers before it returns.
            unsafe { unit_start(self.features.as_ptr()) }
        }

        fn finish(&mut self, gains: &mut [f32; GAINS]) -> bool {
            // SAFETY: it writes at most `GAINS` numbers before it returns.
            let worked = unsafe { unit_finish(self.gains.as_mut_ptr()) };
            for (gain, &whole) in gains.iter_mut().zip(&self.gains) {
                *gain = f32::from(whole) / 32768.0;
            }
            worked
        }
    }
}

fn kit() -> &'static mut Kit {
    // SAFETY: only one thread calls these functions, and none keeps the reference.
    unsafe { &mut *(&raw mut KIT) }
}

#[unsafe(no_mangle)]
extern "C" fn kit_prepare() {
    kit().prepare();
}

/// # Safety
/// `heard` and `played` point to whole blocks.
#[unsafe(no_mangle)]
unsafe extern "C" fn kit_play(heard: *const Heard, played: *mut Played) -> bool {
    // SAFETY: as above.
    unsafe { kit().play(&*heard, &mut *played) }
}

#[unsafe(no_mangle)]
extern "C" fn kit_think() -> bool {
    // SAFETY: as in `kit`.
    kit().think(unsafe { &mut *(&raw mut UNIT) })
}

#[unsafe(no_mangle)]
extern "C" fn kit_press() {
    kit().press();
}

#[unsafe(no_mangle)]
extern "C" fn kit_fault() {
    kit().fault();
}

#[unsafe(no_mangle)]
extern "C" fn kit_is_on() -> bool {
    kit().is_on()
}

/// # Safety
/// `levels` has room for one number for each microphone.
#[unsafe(no_mangle)]
unsafe extern "C" fn kit_levels(levels: *mut [f32; MICS]) {
    // SAFETY: as above.
    unsafe { *levels = kit().levels() }
}

unsafe extern "C" {
    /// In `main.c`. Restarts the kit, which starts silent.
    fn kit_panic() -> !;
}

#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    // SAFETY: it takes nothing and doesn't return.
    unsafe { kit_panic() }
}
