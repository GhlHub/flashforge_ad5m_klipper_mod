"""Operator-initiated recovery of the local bridge and this printer's PC Klippy."""
import json
from pathlib import Path
import subprocess
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk
from ks_includes.screen_panel import ScreenPanel

EXTERNAL_MODE = Path("/run/ad5m-external")
MAINSAIL_CONFIG = Path("/run/ad5m-mainsail.json")


def reset_bridge():
    result = subprocess.run(["/etc/init.d/S61ad5m-bridge", "recover"],
                            capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "The MCU bridge could not start.")


class Panel(ScreenPanel):
    def __init__(self, screen, title):
        super().__init__(screen, title)
        self.status = Gtk.Label(label="Clear the bed and nozzle, then reset the controllers.",
                                wrap=True)
        self.reset = self._gtk.Button("refresh", "Reset controllers", "color2")
        self.reset.connect("clicked", self.recover)
        self.content.pack_start(self.status, True, True, 0)
        self.content.pack_end(self.reset, False, False, 0)

    def recover(self, button):
        if not button.get_sensitive():
            return
        button.set_sensitive(False)
        self.status.set_text("Checking the printer and reconnecting the controllers…")
        client = self._screen.apiclient

        def worker():
            try:
                if not EXTERNAL_MODE.is_file():
                    raise ValueError("Recovery requires external Klipper mode.")
                config = json.loads(MAINSAIL_CONFIG.read_text())
                if client.endpoint != f"http://{config['hostname']}:{config['port']}":
                    raise ValueError("Select this 5M before resetting its controllers.")
                info = client.get_printer_info()
                if not info or info.get("state") not in ("shutdown", "error"):
                    raise ValueError("Recovery requires a connected printer reporting a fault.")
                reset_bridge()
                # The bridge resets the MCUs before listening. Restart only the host here.
                if not client.post_request("printer/restart"):
                    raise ValueError("Could not restart Klipper on the PC. Check its connection.")
                message = "Klipper is restarting. Wait for Ready."
            except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
                message = str(exc)
            GLib.idle_add(self.finished, message)

        threading.Thread(target=worker, daemon=True).start()

    def finished(self, message):
        self.status.set_text(message)
        self.reset.set_sensitive(True)
        return False
