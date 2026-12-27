#!/bin/sh
# Checks everything about the kit's program that doesn't need the kit (README.md here).
#
# It builds each version for the kit. It then plays three seconds of sound through each on
# an emulated Cortex-M55, which has to give exactly what this computer gives.
#
#     firmware/test.sh [16-bit sound of five microphones, in turn, at 16 kHz]
set -u
cd "$(dirname "$0")/.."
work=$PWD/target/kit/test
mkdir -p "$work"
if [ $# = 1 ]; then
	cp "$1" "$work/in.raw"
else
	# Noise that comes and goes, partly the same at all microphones.
	python3 - "$work/in.raw" <<'P'
import array, random, sys
random.seed(1)
sound = array.array("h")
for n in range(48000):
    level = 1500 if n // 6000 % 2 else 60
    shared = random.gauss(0, level)
    sound.extend(int(shared + random.gauss(0, level / 3)) for _ in range(5))
sound.tofile(open(sys.argv[1], "wb"))
P
fi

emulate() {
	mkdir -p "$work/$1"
	cp "$work/in.raw" "$work/$1/"
	# Each instruction counts as 1 ns.
	podman run --rm -v "$PWD/target/kit/emulator-$1:/kit:ro" -v "$work/$1:/run/emu" \
		-w /run/emu open-cros-lab-kit timeout 100 qemu-system-arm \
		-M mps3-an547,memory-backend=ddr \
		-object memory-backend-ram,id=ddr,size=2G,reserve=off \
		-nographic -monitor none -serial stdio -icount shift=0,sleep=off \
		-semihosting-config enable=on,target=native -kernel /kit/zephyr/zephyr.elf
}

check() {
	features=$([ "$1" = through ] || echo "$1")
	firmware/build.sh kit "$1" > "$work/kit-$1.log" 2>&1 &&
		firmware/build.sh emulator "$1" > "$work/emulator-$1.log" 2>&1 &&
		cargo run -q --release -p cros-kit --example play --features "$features" -- \
			"$work/in.raw" "$work/$1.raw" > "$work/host-$1.log" 2>&1 &&
		emulate "$1" > "$work/$1.log" 2>&1 &&
		cmp "$work/$1.raw" "$work/$1/out.raw" &&
		echo "$1: the same sound. $(grep '^on' "$work/$1.log" | tail -1)" && return
	echo "$1: FAILED, see $work/*$1.log"
	return 1
}

check through & one=$!
check b6 & two=$!
check b8 & three=$!
failed=0
for job in $one $two $three; do
	wait $job || failed=1
done
exit $failed
