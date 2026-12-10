# Adventurer 5M firmware changes

The slot-reporting KlipperScreen build `v00.06-beta-ghlhub.1-4-g7c84264` adds mainboard move queue diagnostics to the GhlHub stability build `v00.06-beta-6-g3339428`. It inherits filament runout recovery, installer hardening, and memory reductions. [Slot-reporting prerelease](https://github.com/GhlHub/flashforge_ad5m_klipper_mod/releases/tag/v00.06-beta-ghlhub.1-slot-report1) · [Upstream base release](https://github.com/xblax/flashforge_ad5m_klipper_mod/releases/tag/v00.06-beta)

## Filament runout

- **Timeout.** After 10 minutes of inactivity during a runout pause, the nozzle heater turns off. The bed stays at its target and the motors stay energized to hold position.
- **Reloading.** Load, Unload, and Purge restore the saved nozzle target after cooldown and wait for it before moving filament. KlipperScreen shows the live and target temperatures. Heating can be cancelled from the dialog.

## Installer, stability, and memory

- **Upgrade and recovery.** The installer checks free space, verifies the staged system, and keeps the previous system for recovery. The updater records success after both controller updates report success.
- **Heater and runtime limits.** The nozzle and bed limits now match their ratings of 280 °C and 110 °C. The launcher delays KlipperScreen restarts, shell commands use bounded output handling, and USB cleanup removes empty mount directories.
- **Memory and print history.** A 1 MiB XZ dictionary cut peak decoder memory from about 10.0 to 4.5 MiB in a host test. Single-threaded timelapse processing also lowered peak memory in emulation, with longer renders. The image bundles the LMDB dependency Moonraker needs to migrate saved history to SQLite.

## Verification

A virtual printer test confirmed that Load waited at 219 °C and fed filament once at the 220 °C target. A GTK test verified that the temperature display updated during reheating. The packaged ARM runtime passed installer staging and preserved all 251 print history records in the migration test.

The installer enables mainboard reports after every 16 slot releases and includes an explicit diagnostic count for the first step command. It uses the original timing-based scheduler and 1,024-slot pool. An Adventurer 5M completed an 11-minute print with a peak of 1,014 occupied slots. [Move queue notes and test results](MOVE_QUEUE.md)

Runout recovery on the physical printer is still pending for this build. See the [installation and upgrade guide](INSTALL.md).
