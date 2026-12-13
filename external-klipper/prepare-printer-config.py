#!/usr/bin/env python3
"""Prepare Adventurer 5M printer configuration for Klippy on Ubuntu."""
import argparse
import ipaddress
from pathlib import Path
import re
import shutil
import tempfile
from textwrap import dedent

LOCAL_MACROS = {
    "LCD_ON", "LCD_OFF", "REBOOT_STOCK_SYSTEM", "_REBOOT_STOCK_SYSTEM",
    "REMOVE_KLIPPER_MOD", "_REMOVE_KLIPPER_MOD", "SHUTDOWN",
    "_SHUTDOWN_STAGE", "AUTO_SHUTDOWN",
}
LOCAL_DELAYED = {"AUTO_SHUTDOWN_CHECK"}
SECTION = re.compile(r"(?m)^\[([^]\n]+)\][^\n]*\n")


def external_macros(source):
    sections = SECTION.split(source)
    pieces = [sections[0]]
    for label, body in zip(sections[1::2], sections[2::2]):
        kind, _, name = label.partition(" ")
        if kind == "gcode_shell_command":
            continue
        if kind == "gcode_macro" and name in LOCAL_MACROS:
            continue
        if kind == "delayed_gcode" and name in LOCAL_DELAYED:
            continue
        if kind == "gcode_macro" and name in {"M300", "PLAY_MIDI"}:
            body = "gcode:\n    # Printer audio is local to the Allwinner.\n\n"
        if kind == "gcode_macro" and name == "_SHUTDOWN_BUTTON_TRIGGER":
            body = body.replace(
                "        SHUTDOWN\n",
                "        TURN_OFF_HEATERS\n        M84\n",
            )
        pieces.append(f"[{label}]\n{body}")
    return "".join(pieces)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("printer_ip", type=ipaddress.IPv4Address)
    parser.add_argument("new_printer_data", type=Path)
    parser.add_argument("--source", type=Path, help="Existing 5M configuration directory")
    parser.add_argument("--host-ip", type=ipaddress.IPv4Address,
                        help="Also configure Moonraker on this wired PC address")
    parser.add_argument("--port", type=int, default=7125)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Port must be in the range 1 through 65535")

    source = args.source or Path(__file__).resolve().parents[1] / "printer_configs"
    data = args.new_printer_data.resolve()
    if data.exists() or data.is_symlink():
        parser.error(f"Choose a new printer data directory: {data}")
    with tempfile.TemporaryDirectory(dir=data.parent) as tmp:
        stage = Path(tmp) / "printer_data"
        stage.mkdir()
        write_config(args, source.resolve(), data, stage)
        stage.rename(data)
    print(data / "config/printer.cfg")


def write_config(args, source, data, stage):
    config = stage / "config"
    config.mkdir()
    (stage / "gcodes").mkdir()
    (stage / "logs").mkdir()
    (stage / "comms").mkdir()
    for path in source.rglob("*.cfg"):
        if path.name in {"printer.cfg", "printer.base.cfg", "macros.cfg"} and path.parent == source:
            continue
        dest = config / path.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
    top = (source / "printer.cfg").read_text().replace(
        "~/printer_data/config/variables.cfg", str(data / "config/variables.cfg"))
    # Klippy requires the SAVE_CONFIG block to be the last part of printer.cfg.
    body, marker, saved = top.partition("#*# <---------------------- SAVE_CONFIG")
    top = body + f"\n[ad5m_homing]\naddress: {args.printer_ip}\nport: 7122\n\n" + marker + saved
    (config / "printer.cfg").write_text(top)
    base = (source / "printer.base.cfg").read_text()
    base = base.replace("serial: /dev/ttyS5\nbaud: 230400",
                        f"serial: ad5m://{args.printer_ip}:7120")
    base = base.replace("serial: /dev/ttyS1\nbaud: 230400",
                        f"serial: ad5m://{args.printer_ip}:7121")
    base = base.replace("/root/printer_data/gcodes", str(data / "gcodes"))
    if any(f"ad5m://{args.printer_ip}:{port}" not in base for port in (7120, 7121)):
        raise ValueError("Expected the 5M mainboard on ttyS5 and toolhead on ttyS1 at 230400 baud.")
    (config / "printer.base.cfg").write_text(base)
    macros = external_macros((source / "macros.cfg").read_text())
    (config / "macros.cfg").write_text(macros)
    if args.host_ip:
        (config / "moonraker.conf").write_text(dedent(f"""\
            [server]
            host: {args.host_ip}
            port: {args.port}
            klippy_uds_address: {data}/comms/klippy.sock

            [machine]
            provider: none
            validate_service: false
            validate_config: false

            [authorization]
            trusted_clients:
                {args.printer_ip}
                {args.host_ip}
            cors_domains:
                http://{args.printer_ip}:4000
                http://{args.printer_ip}:4001

            [history]
            [octoprint_compat]
            """))


if __name__ == "__main__":
    main()
