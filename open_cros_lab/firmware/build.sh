#!/bin/sh
# Builds the kit's program in its container, into target/kit/<board>-<algorithm>.
#
#     firmware/build.sh kit|emulator through|b6|b8 [more options, such as -DCONFIG_KIT_RECORD=y]
set -eu
cd "$(dirname "$0")/.."
case $1 in
kit) board=alif_e8_dk/ae822fa0e5597xx0/rtss_hp ;;
emulator) board=mps3/corstone300/an547 ;;
*) exit 2 ;;
esac
out=target/kit/$1-$2
option=-DCONFIG_KIT_$(echo "$2" | tr a-z A-Z)=y
shift 2
exec podman run --rm --network=host -v "$PWD:/lab" -w /lab open-cros-lab-kit \
	west -z /work/zephyr build -p auto -d "$out" -b "$board" firmware -- "$option" "$@"
