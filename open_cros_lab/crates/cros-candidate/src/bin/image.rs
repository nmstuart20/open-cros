//! Links one candidate into a bare Cortex-M image, to prove that it builds for
//! the target and to measure its constant tables. Never run.
#![no_std]
#![no_main]

use core::{panic::PanicInfo, ptr::addr_of_mut};

use cros_abi::{Block, Out};
use cros_candidate::Algo;

static mut ALGO: Algo = Algo::new();

#[unsafe(no_mangle)]
extern "C" fn _start(x: &Block, y: &mut Out) {
    // SAFETY: nothing else refers to ALGO, and this image never runs.
    unsafe { (*addr_of_mut!(ALGO)).process(x, y) }
}

#[panic_handler]
fn panic(_: &PanicInfo) -> ! {
    loop {}
}
