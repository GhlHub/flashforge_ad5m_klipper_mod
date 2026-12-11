# External Klipper for the Adventurer 5M

This branch pins Klipper 0.14 at upstream commit
`716ec7c2d468b5eb402028cba7104afe3033db10` (`v0.14.0-11`).
The patch series under `patches/` carries forward the 5M mainboard and
toolhead support, the Flashforge load cell and TVOC drivers, and move-slot
release reporting with credit-based flow control. It adds an Allwinner bridge for both MCU UARTs and moves
the entire X/Y homing sequence into that bridge. The legacy USB installer
build remains in the root of the repository.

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
The mod's flasher uses the mainboard's `klipper.bin` and the toolhead's
`klipper.hex`. Cold homing and a short jog have passed on a physical 5M.
Sustained printing performance is still unverified.

## Prepare the two Linux systems

Generate a 5M configuration and data directory on Ubuntu. Replace the
example values with the printer's and Ryzen host's wired IPv4 addresses.

```sh
printer_ip=10.0.1.238
ryzen_ip=10.0.1.24
printer_data="$workspace/printer_data"
python3 external-klipper/prepare-printer-config.py "$printer_ip" "$printer_data"

CROSS_CC=/path/to/sdk/bin/arm-buildroot-linux-gnueabihf-gcc \
    external-klipper/build-allwinner.sh "$workspace/klipper" "$workspace/allwinner"
```

The Ubuntu configuration retains the base machine settings, load cell,
start/end and filament macros, and enables 16-slot reports on the
mainboard. The Allwinner enforces independent credits on both physical UARTs.
Ubuntu retains its normal motion timing and sends commands to the bridge.
The same credit balance covers forwarded and bridge-generated commands for
each MCU, including local X/Y homing. The bridge charges before transmit,
counts commands in transit, and refills from the firmware's cumulative
release reports. An independent UART command queue polls for partial batches
while a command is blocked. The bridge's existing acknowledgment timeout
still stops the links when a forwarded frame cannot complete in time.

It uses Ubuntu for G-code and persistent variables. The printer's
local audio calls are silent in this configuration. Screen brightness, mod
removal, and embedded OS shutdown belong to the printer's system.

The archive in `allwinner/ad5m-allwinner-bridge.tar.gz` includes the bridge,
an ARM C helper built against the existing mod's SDK, and the mod flasher.
Extract it inside the mod chroot at `/opt/ad5m-bridge`. Stage the built
mainboard binary as `/opt/ad5m-bridge/firmware/mainboard.bin` and the
toolhead Intel HEX file as `/opt/ad5m-bridge/firmware/eboard.hex`.
Use `gzip -dc` on Ubuntu and feed the resulting plain tar stream to the
printer's `tar -xf -` when staging the archive over SSH.

For a supervised bench run, wait for the printer to finish its job, stop
the on-printer Klippy service, and flash the staged MCU images.

```sh
/etc/init.d/S60klipper stop
/opt/ad5m-bridge/bench.sh flash
```

The bench command runs the mod's MCU boot step after flashing both boards.
This step starts the toolhead application through its bootloader and resets
the mainboard. Start the bridge in the foreground in the mod chroot.

```sh
/opt/ad5m-bridge/bench.sh run "$printer_ip" "$ryzen_ip"
```

Start the host using the configuration and Unix socket on Ubuntu.

```sh
"$workspace/venv/bin/python" "$workspace/klipper/klippy/klippy.py" \
    "$printer_data/config/printer.cfg" \
    -l "$printer_data/logs/klippy.log" -a "$printer_data/comms/klippy.sock"
```

The Ethernet listeners accept the specified host address on a trusted
wired network. If the bridge detects a lost Klippy link it shuts down
both MCUs and exits. A foreground Ctrl+C follows the same shutdown path.
To recover without power cycling, run
`bench.sh run "$printer_ip" "$ryzen_ip" --reset-mcus` from the chroot.
The bridge confirms both MCU shutdowns, resets the boards, and verifies
their fresh configuration before it opens the TCP listeners. Restart
Klippy and home the printer again before resuming motion.

To return to the installed mode, stop the bridge and wait for it to exit,
then run `/opt/ad5m-bridge/bench.sh restore` inside the mod chroot.
It flashes the installed mode's images, runs the MCU boot step, and
starts the installed Klippy service. The normal boot sequence also checks
the installed mode's MCU version against the version marker and restores
the installed firmware when they differ.

The bench commands and the foreground bridge share a lock so they cannot
flash or open the same UARTs concurrently.

## Check homing on the printer

For the cold bench check, open Klippy's console on Ubuntu after the
bridge and host are ready.

```sh
"$workspace/venv/bin/python" "$workspace/klipper/scripts/whconsole.py" \
    "$printer_data/comms/klippy.sock"
```

Read both MCU versions, the endstop states, and the heater targets before
commanding motion.

```json
{"id":1,"method":"objects/query","params":{"objects":{"mcu":["mcu_version","move_queue"],"mcu eboard":["mcu_version"],"extruder":["target"],"heater_bed":["target"]}}}
{"id":2,"method":"query_endstops/status"}
```

With the build plate cleared and both heater targets at zero, run the
configured `G28` sequence and sample the host state again.

```json
{"id":3,"method":"gcode/script","params":{"script":"G28\nM400"}}
{"id":4,"method":"objects/query","params":{"objects":{"toolhead":["homed_axes","position"],"mcu":["move_queue"]}}}
```

The 5M configuration homes Z first, then X and Y, and parks at
`X105 Y105 Z210`. The Allwinner log should show the approach, retract,
slow approach, and completion for each of X and Y. On Ubuntu, verify that
Klippy reports `xyz` homed and that `mcu.move_queue.freed` increased. Keep
both logs for the bench result. The bridge log confirms that the endstop
sequence ran on the Allwinner.

### Physical bench result

Commit `f21bd57` was tested on a 5M with both MCUs reporting
`v0.14.0-18-g1338856`. Ubuntu issued separate Z, X, and Y homing commands
with the heaters at zero and the bed at Z220 for X/Y. The Allwinner
logged both complete X/Y sequences, and the reported trigger and stopped
step counts matched on both motors. Ubuntu then jogged to X105 Y105
without moving Z. The mainboard reported 541 cumulative released slots
and zero occupied slots out of 1,024. Both original MCU versions were
restored and KlipperScreen reconnected.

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
The MCU's counts also include the steps the Allwinner queued during local
homing, while the host counters cover the commands queued by Klippy.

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
Klippy disconnects. It then tests that `--reset-mcus` allows a new Klippy
instance to reconnect and move again. These tests use TCP loopback on
Ubuntu.

## Verify local X/Y homing

```sh
"$workspace/venv/bin/python" tests/external_klipper/check_homing.py "$workspace/klipper"
```

The test drives the simulated endstop inputs outside Klippy. It suspends
Klippy during X homing and observes the complete approach, retract and
second approach on the bridge. It then resumes Klippy, homes Y, and jogs
both axes. Two simulated timed outputs, one on each MCU, require periodic
refreshes from Klippy and stay active through Y homing. A stuck-switch test
checks that a failed home leaves the axis unhomed, shuts down both links,
and returns both outputs to their shutdown state.

Use `--interrupt-bridge` to send the foreground Ctrl+C signal during local
X homing and check for the same MCU shutdown and unhomed axis.

The default test uses reduced speeds for the native MCU's Linux scheduler.
Use `--production-speed` to exercise the 5M's 25 and 2.5 mm/s profile. A
Linux simulator without real-time scheduling can trip the stepper timing
limit at those rates.

For a test through the bridge's production serial-port path, rebuild the
simulated MCUs with the 5M UART baud rate and receive window advertised.
The test inserts a paced PTY in each direction, runs the homing sequence,
and checks slot reporting during a sequence of short direction changes.

```sh
cp tests/move_queue/test_gpio.c "$workspace/klipper/src/linux/gpio.c"
printf '\nDECL_CONSTANT("SERIAL_BAUD", 230400);\nDECL_CONSTANT("RECEIVE_WINDOW", 192);\n' \
    >> "$workspace/klipper/src/linux/gpio.c"
make -C "$workspace/klipper" OUT=out-linux/ KCONFIG_CONFIG="$workspace/linux.config"
"$workspace/venv/bin/python" tests/external_klipper/check_homing.py \
    "$workspace/klipper" --paced-uart
"$workspace/venv/bin/python" tests/external_klipper/check_queue_load.py \
    "$workspace/klipper"
```

The queue-load test submits 1,040 timed GPIO commands over the paced
bridge. The Allwinner holds the excess when 1,024 slots are occupied and
resumes forwarding as real slots are freed. The test checks that all 1,040
commands drain without an overflow. Tests with the credit scheduler have run
in simulation. The physical test described above used the earlier
reporting-only build.

The same homing test has also passed with the cross-built bridge and
Buildroot's ARM Python and libraries under Cortex-A7 QEMU user emulation.
Repeated physical homing and a sustained print would provide additional
timing coverage.
