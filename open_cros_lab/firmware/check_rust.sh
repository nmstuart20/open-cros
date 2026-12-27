#!/bin/sh
# Fails if the compiler made a mistake that Rust 1.99.1 (LLVM 23.1.1) can make for this
# processor's vector unit. Turning whole numbers into fractions, as in `n as f32 / 64.0`,
# takes one instruction that contains the 6 of 2^6. If the program also needs a 6 nearby,
# LLVM may name the register with that 6 instead, which the instruction can't do. What is
# written into the program then divides by something else, without any warning.
#
#     check_rust.sh <folder with the assembly of all crates>
set -eu
ls "$1"/cros_kit*.s "$1"/libm*.s > /dev/null
if grep -nE 'vcvt[a-z]*\.[a-z0-9.]+[[:space:]]+q[0-9]+, q[0-9]+, r[0-9]+' "$1"/*.s; then
	echo "The compiler got these conversions wrong. Write them in another way." >&2
	exit 1
fi
