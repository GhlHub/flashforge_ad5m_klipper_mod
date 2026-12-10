#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    echo "Usage: $0 KLIPPER_DIRECTORY NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
source=$(CDPATH= cd -- "$1" && pwd)
mkdir -- "$2"
out=$(CDPATH= cd -- "$2" && pwd)

for board in mainboard eboard; do
    config="$out/$board.config"
    cp -- "$here/mcu/$board.config" "$config"
    make -C "$source" OUT="$out/$board/" KCONFIG_CONFIG="$config" \
        CROSS_PREFIX="${CROSS_PREFIX:-arm-none-eabi-}" olddefconfig
    make -C "$source" OUT="$out/$board/" KCONFIG_CONFIG="$config" \
        CROSS_PREFIX="${CROSS_PREFIX:-arm-none-eabi-}" all "$out/$board/klipper.hex"
done
