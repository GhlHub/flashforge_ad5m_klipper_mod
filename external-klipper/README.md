# External Klipper for the Adventurer 5M

This branch pins Klipper 0.14 at upstream commit
`716ec7c2d468b5eb402028cba7104afe3033db10` (`v0.14.0-11`).
The patch series under `patches/` carries forward the 5M mainboard and
toolhead support, the Flashforge load cell and TVOC drivers, and move-slot
release reporting. The legacy USB installer build remains in the root of the
repository. The external build is under development.

## Build Klippy and the MCU images

On Ubuntu, use Git, GNU Make, a native C compiler, Python 3 with virtual
environment support, and the GNU Arm Embedded toolchain. Run from this
repository's root.

```sh
workspace=$(mktemp -d)
external-klipper/prepare-source.sh "$workspace/klipper"
python3 -m venv "$workspace/venv"
"$workspace/venv/bin/pip" install -r "$workspace/klipper/scripts/klippy-requirements.txt"
external-klipper/build-mcus.sh "$workspace/klipper" "$workspace/firmware"
```

Set `CROSS_PREFIX` if the Arm tools are outside `PATH`. The build produces
`klipper.bin` and `klipper.hex` in both `firmware/mainboard/` and
`firmware/eboard/`. The mainboard application starts at `0x08000000`.
The toolhead application starts at `0x08010000`, after the factory bootloader.
Use these outputs for development and testing. An external-mode printer
installation still requires local X/Y homing support and validation on the
printer.

## Verify slot reporting without printer hardware

Use the prepared Klipper source in the disposable workspace above. The
GPIO fixture substitutes virtual pins for the Linux MCU's physical GPIOs.

```sh
cp tests/move_queue/test_gpio.c "$workspace/klipper/src/linux/gpio.c"
printf 'CONFIG_MACH_LINUX=y\n' > "$workspace/linux.config"
make -C "$workspace/klipper" OUT=out-linux/ KCONFIG_CONFIG="$workspace/linux.config" olddefconfig
make -C "$workspace/klipper" OUT=out-linux/ KCONFIG_CONFIG="$workspace/linux.config"
"$workspace/venv/bin/python" tests/move_queue/check_native.py "$workspace/klipper"
```

The tests check batches of 8 and 16 released slots, partial-batch queries,
homing-trigger cleanup, shutdown cleanup, and the first step command in the
Klippy report. `host_move_commands` includes the first step command even
when its clock is zero. `host_heap_insertions` still reports how many entries
the existing queue predictor recorded. These counters serve as diagnostics.

## Verify the Ethernet transport

After building the native Linux MCU above, run the same host test through
the bridge with both UARTs represented by separate simulated MCUs.

```sh
"$workspace/venv/bin/python" tests/move_queue/check_native.py "$workspace/klipper" --bridge
```

The Allwinner-side bridge owns the physical UART sessions and uses each
MCU's acknowledgment before advancing the corresponding Ethernet session.
The test sends motion to the simulated mainboard, reads its move-slot
reports on Klippy, and confirms both simulated MCUs enter shutdown when
Klippy disconnects. This test uses TCP loopback on Ubuntu. It does not
measure the bridge's timing or throughput on the Allwinner.
