#!/bin/sh
set -eu

if [ "$#" -ne 2 ]; then
    echo "Usage: CROSS_CC=SDK_C_COMPILER $0 KLIPPER_DIRECTORY NEW_OUTPUT_DIRECTORY" >&2
    exit 2
fi

: "${CROSS_CC:?Set CROSS_CC to the C compiler from the printer's Buildroot SDK}"
source=$(CDPATH= cd -- "$1" && pwd)
git -C "$source" cat-file -e HEAD:klippy/ad5m_bridge.py
git -C "$source" cat-file -e HEAD:klippy/ad5m_local_homing.py
mkdir -- "$2"
out=$(CDPATH= cd -- "$2" && pwd)
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

git -C "$source" archive --output="$out/source.tar" HEAD klippy COPYING
tar -xf "$out/source.tar" -C "$out"
rm -- "$out/source.tar"
(
    cd "$out/klippy/chelper"
    "$CROSS_CC" -Wall -O2 -shared -fPIC -flto -fwhole-program \
        -fno-use-linker-plugin -pthread -o c_helper.so ./*.c -lm
)
git -C "$source" describe --always --tags --long > "$out/klippy/.version"
install -m 0755 "$here/../build_overlays/common/usr/libexec/mcu_update.sh" \
    "$out/update-mcus.sh"
install -m 0755 "$here/bench.sh" "$out/bench.sh"
tar -czf "$out/ad5m-allwinner-bridge.tar.gz" -C "$out" \
    klippy COPYING update-mcus.sh bench.sh
