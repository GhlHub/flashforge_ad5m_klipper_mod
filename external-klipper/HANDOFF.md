# Adventurer 5M PC-hosted Klipper handoff

## Current state

The split architecture runs Klipper 0.14 on a Linux PC and keeps Linux on the printer’s Allwinner. The PC handles G-code, motion planning and print state. The Allwinner bridges the two MCU serial connections and runs the X/Y homing sequence locally. The credit-enabled split build completed an 89-layer PETG print on the physical 5M. Both MCUs were restored to standalone after that bench. On December 11 the physical 5M booted the integrated image in external mode. The mainboard and toolhead both report `v0.14.0-20-g83cf963`. PC Klipper and Moonraker are Ready, and the printer runs the bridge and KlipperScreen. The next boot is also set to external.

The PC at `10.0.1.3:7125` has the calibrated 5M profile and `foot_1_PETG_44m28s.gcode`. Moonraker starts at PC boot and Klippy is connected to this 5M. Mainsail at `http://10.0.1.238:4000` points to the PC. The operator imported `foot_1_x2_PETG_16m24s.gcode` from a physical USB stick using the LCD and started the PC copy. During homing, the load cell reported 1,239 g under hand pressure and Klipper shut down. Resetting the two MCUs through the Allwinner bridge and restarting PC Klipper returned the printer to Ready with both heater targets zero and the axes unhomed. The packaged touchscreen uploaded 576,000 bytes from an Allwinner test mount to this PC with matching SHA-256. The simulator completed a separately confirmed print after removal of its source. See the [integrated installation instructions](README.md#integrated-image) and [USB installer](../build_output/packages/Adventurer5M-External-Klipper.tgz), [SHA-256](../build_output/packages/Adventurer5M-External-Klipper.tgz.sha256), and [integration test record](../build_output/external-klipper/integration-39945872/result.json).

The first boot used Ethernet to stage the verified image and the installer’s setup steps. The prior standalone root is retained at `/mnt/data/.klipper_mod/external-39945872.mxIpwj/chroot` on the printer. The integrated image also supports `ad5m-mode standalone` followed by a reboot. [First-boot checks](../build_output/external-klipper/first-boot-39945872.W7MnBJ/result.json) · [Physical LCD](../build_output/external-klipper/first-boot-39945872.W7MnBJ/touchscreen.png).

After first boot, the printer received the Mainsail web files from the rebuilt installer (`0a1285bf`). Mainsail now fetches `/config.json` from the printer each time the dashboard loads. A regular browser session followed three simulated endpoint changes with the service worker active, and the updated dashboard connected to the live PC instance.

| Build | What passed |
|---|---|
| Earlier split build with slot-release reporting, `f21bd57` | A physical 5M connected to Ubuntu on the Ryzen PC over wired Ethernet. The Allwinner completed cold X/Y homing, with matching trigger and stop counts on both motors. Ubuntu jogged to X105/Y105 with the bed at Z220. The mainboard reported 541 cumulative released slots and zero occupied afterward. Both original MCU images were restored and KlipperScreen returned to Ready. |
| Credit-enabled split build, `36e7fd9` | The paced-UART simulator accepted 1,040 commands with a 1,024-slot pool, held the excess, and drained all commands without an overflow. Local X/Y homing, timed-output updates during homing, and shutdown on bridge interruption also passed in simulation. Both MCU images and the ARM bridge were built and checksum-verified. Physical cold homing and the 42 min 26 s split print passed. Mainboard occupancy peaked at 365/1,024 and drained to zero after 964,088 released slots. [Print result](../build_output/external-klipper/36e7fd9/print.YouBing.7H2iD0/result.json). |
| Standalone Allwinner build, `957de91` | Installed on the printer as `v0.13.0-285-gfc2aaae69-ffadm5-Buildroot-move-credit1`. A physical print finished in 42 minutes, 23 seconds. Peak occupancy was 1,024 of 1,024, the queue drained to zero, and the printer returned to Ready. |

The split bench used the [hardware test log](../../FlashForge-5M-External-Klipper/build_output/external-klipper/f21bd57/physical.o3YpC3/hardware-test.jsonl) and recorded the [return to the previously installed firmware](../../FlashForge-5M-External-Klipper/build_output/external-klipper/f21bd57/physical.o3YpC3/restored.json). Those records predate the later standalone credit-enabled flash.

## Shared NFS source and artifacts

With the same mount point, continue in `/raid/work/FlashForge-5M-External-Klipper-Credits`. The branch is `ad5m-klipper-014-ethernet-credits`, and the build source commit is `36e7fd9b796e1c5d5e56b6e0470274bab0648875`. This local branch lives in the NFS repository at `/raid/work/FlashForge-5M/source`. The older reporting-only split branch lives in the separate `FlashForge-5M-External-Klipper` worktree.

The linked worktree’s `.git` file uses an absolute path. If the new PC mounts the share elsewhere, clone from the main repository on the share into a local directory. Replace `/raid/work` with the new mount path and choose a destination that does not exist yet.

```sh
nfs_work=/raid/work
git clone --no-hardlinks --branch ad5m-klipper-014-ethernet-credits \
    "$nfs_work/FlashForge-5M/source" "$HOME/ad5m-external-klipper"
```

The ready-to-stage [split bundle](../build_output/external-klipper/36e7fd9/ad5m-klipper-014-ethernet-credit1.tar.gz) is in `FlashForge-5M-External-Klipper-Credits/build_output/external-klipper/36e7fd9/` on NFS. It contains `mainboard.bin`, `eboard.hex`, and `ad5m-allwinner-bridge.tar.gz`. Both MCU images and the bridge report `v0.14.0-20-g83cf963`. Verify the files with [SHA256SUMS](../build_output/external-klipper/36e7fd9/SHA256SUMS). Use the bridge and both MCU images from the same build so the bench wrapper’s firmware version check succeeds.

The [standalone recovery installer](../../FlashForge-5M/source-move-queue-credits/build_output/move-queue-credits/957de91/Adventurer5M-KlipperMod-v00.06-beta-ghlhub.1-credit1-957de91-klipperscreen.tgz) is also on NFS. For a normal split bench rollback, `bench.sh restore` uses the standalone MCU images already installed on the printer.

## What runs where

| Link | Role |
|---|---|
| Linux PC → Allwinner TCP `7120` | Klipper session for the mainboard MCU. The Allwinner owns `/dev/ttyS5`. |
| Linux PC → Allwinner TCP `7121` | Klipper session for the toolhead MCU. The Allwinner owns `/dev/ttyS1`. |
| Linux PC → Allwinner TCP `7122` | X/Y homing requests and results. The toolhead MCU samples the X/Y endstops. The Allwinner coordinates the trigger and routes the stop to the mainboard over UART. The PC does not relay the trigger over Ethernet. |

The bridge accepts the configured PC IP on the wired LAN. It acknowledges a forwarded frame after the MCU accepts it. On a lost link or an acknowledgment timeout it stops both MCUs. Each physical UART has its own credit account. The bridge charges commands before sending, including commands in flight and locally generated homing moves, and takes credit back from the MCU’s cumulative release reports. The firmware reports in batches of 16, and the bridge can query while waiting for a partial batch.

## Temporary bench setup on a new PC

Ubuntu on an x86-64 Ryzen PC was the tested host. Use Git, GNU Make, a native C compiler and Python 3 with virtual-environment support. Put the prepared Klipper checkout, virtual environment, printer data and Unix socket on local storage. The shared NFS mount can hold the source worktree, firmware bundles and copies of test logs. Buildroot’s ARM SDK and the GNU Arm Embedded toolchain are needed only to rebuild the printer-side bundle and MCU images. The bundle already contains the compiled MCU firmware and ARM bridge helper.

Run from the credit-enabled worktree or its local clone. Set `nfs_work` to the share’s mount path. The printer’s address at handoff is `10.0.1.238`. The old PC used `10.0.1.24`. Use the `src` address from `ip route get` as the new PC address for `bench.sh run`.

```sh
nfs_work=/raid/work
artifacts="$nfs_work/FlashForge-5M-External-Klipper-Credits/build_output/external-klipper/36e7fd9"
printer_ip=10.0.1.238
workspace=$(mktemp -d "$HOME/ad5m-split-XXXXXX")
printer_data="$workspace/printer_data"

(cd "$artifacts" && sha256sum -c SHA256SUMS)
ip -4 route get "$printer_ip"
external-klipper/prepare-source.sh "$workspace/klipper"
python3 -m venv "$workspace/venv"
"$workspace/venv/bin/python" -m pip install \
    -r "$workspace/klipper/scripts/klippy-requirements.txt"
python3 external-klipper/prepare-printer-config.py "$printer_ip" "$printer_data"
```

Klipper source is pinned to upstream `716ec7c2d468b5eb402028cba7104afe3033db10` (`v0.14.0-11`) plus the patches in `external-klipper/patches/`. Review the generated printer configuration against the real 5M’s calibration before motion. The generator uses `ad5m://` endpoints and stores G-code and persistent variables in the PC’s data directory. The bench uses the PC’s Klippy Unix socket. Printer-side Moonraker and KlipperScreen are configured for the standalone installation.

## Supervised bench and rollback

First run the paced-UART and local homing tests on the new PC using the [simulation commands](README.md#verify-local-xy-homing). Then wait for the real printer to be idle, confirm heater targets are zero, and back up the currently installed configuration and MCU images. Stage the matched split package inside the printer’s Klipper Mod chroot. Use a new path so the earlier bench staging can remain available. From the PC, with SSH access to the printer:

```sh
bridge_dir=/opt/ad5m-bridge-credit1
ssh "root@$printer_ip" "mkdir -p '$bridge_dir/firmware'"
gzip -dc "$artifacts/ad5m-allwinner-bridge.tar.gz" | \
    ssh "root@$printer_ip" "tar -xf - -C '$bridge_dir'"
ssh "root@$printer_ip" "cat > '$bridge_dir/firmware/mainboard.bin'" \
    < "$artifacts/mainboard.bin"
ssh "root@$printer_ip" "cat > '$bridge_dir/firmware/eboard.hex'" \
    < "$artifacts/eboard.hex"
ssh "root@$printer_ip" "cd '$bridge_dir/firmware' && sha256sum mainboard.bin eboard.hex"
```

Compare the staged MCU SHA-256 hashes with the NFS manifest before flashing. In a printer SSH terminal, stop the standalone Klippy service, flash the split images, and run the bridge in the foreground. Replace `NEW_PC_WIRED_IP` with the address identified above.

```sh
/etc/init.d/S60klipper stop
/opt/ad5m-bridge-credit1/bench.sh flash
/opt/ad5m-bridge-credit1/bench.sh run 10.0.1.238 NEW_PC_WIRED_IP
```

In a PC terminal with the variables from setup, start Klippy. Use `scripts/whconsole.py` on the same Unix socket from a separate PC terminal for status and G-code commands.

```sh
"$workspace/venv/bin/python" "$workspace/klipper/klippy/klippy.py" \
    "$printer_data/config/printer.cfg" \
    -l "$printer_data/logs/klippy.log" -a "$printer_data/comms/klippy.sock"
```

Confirm both MCU versions, zero heater targets, and endstop states before motion. Repeat the [cold homing check](README.md#check-homing-on-the-printer), with Z clearance established before X/Y, then jog. For a repeat bench run, supervise the first print. Record the PC Klippy log, the Allwinner bridge log, job outcome, MCU versions, and `mcu.move_queue` peak, capacity and final occupancy. Put test records on NFS.

After the bench run, stop the PC Klippy and let the bridge exit. Press Ctrl+C in the bridge terminal if it is still running. Then run this command inside the printer’s Klipper Mod chroot.

```sh
/opt/ad5m-bridge-credit1/bench.sh restore
```

Verify that both boards again report `v0.13.0-285-gfc2aaae69-ffadm5-Buildroot-move-credit1`, that Moonraker reports Ready, and that KlipperScreen reconnects. For full rebuild commands and the bridge recovery procedure, see the [split-system README](README.md).
