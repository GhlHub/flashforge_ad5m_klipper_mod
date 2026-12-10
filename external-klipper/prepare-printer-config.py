#!/usr/bin/env python3
"""Prepare Adventurer 5M printer configuration for Klippy on Ubuntu."""
import argparse
import ipaddress
from pathlib import Path
import re
import shutil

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
    args = parser.parse_args()

    source = Path(__file__).resolve().parents[1] / "printer_configs"
    data = args.new_printer_data.resolve()
    data.mkdir()
    config = data / "config"
    config.mkdir()
    (data / "gcodes").mkdir()
    (data / "logs").mkdir()
    (data / "comms").mkdir()
    for name in ("client.cfg", "macros-pro.cfg", "timelapse.cfg"):
        shutil.copyfile(source / name, config / name)
    top = (source / "printer.cfg").read_text().replace(
        "~/printer_data/config/variables.cfg", str(config / "variables.cfg"))
    top += f"\n[ad5m_homing]\naddress: {args.printer_ip}\nport: 7122\n"
    (config / "printer.cfg").write_text(top)
    base = (source / "printer.base.cfg").read_text()
    base = base.replace("serial: /dev/ttyS5\nbaud: 230400",
                        f"serial: ad5m://{args.printer_ip}:7120")
    base = base.replace("serial: /dev/ttyS1\nbaud: 230400",
                        f"serial: ad5m://{args.printer_ip}:7121")
    base = base.replace("/root/printer_data/gcodes", str(data / "gcodes"))
    (config / "printer.base.cfg").write_text(base)
    macros = external_macros((source / "macros.cfg").read_text())
    (config / "macros.cfg").write_text(macros)
    print(config / "printer.cfg")


if __name__ == "__main__":
    main()
