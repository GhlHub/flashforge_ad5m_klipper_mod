"""KlipperScreen panel for the local USB port of an externally hosted AD5M."""
import logging
from pathlib import Path
import threading

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango
from ks_includes import ad5m_usb
from ks_includes.screen_panel import ScreenPanel


class Panel(ScreenPanel):
    def __init__(self, screen, title):
        super().__init__(screen, title)
        self.folder = Path(".")
        self.root = None
        self.busy = False
        self.imported = None
        self.status = Gtk.Label(wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.status.set_max_width_chars(48)
        self.status.set_lines(2)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.content.pack_start(self.status, False, False, 0)
        self.entries = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.add(self.entries)
        self.content.pack_start(scroll, True, True, 0)
        bar = Gtk.Box(homogeneous=True, spacing=6)
        self.refresh = Gtk.Button(label="Refresh")
        self.refresh.connect("clicked", self.browse, Path("."))
        self.print_button = Gtk.Button(label="Print imported file")
        self.print_button.connect("clicked", self.print_imported)
        self.print_button.set_sensitive(False)
        for button in (self.refresh, self.print_button):
            button.set_size_request(-1, round(self._gtk.font_size * 3.6))
            button.get_style_context().add_class("color1" if button == self.refresh else "color2")
            bar.pack_start(button, True, True, 0)
        self.content.pack_end(bar, False, False, 0)

    def activate(self):
        if not self.busy:
            self.browse(None, Path("."))

    def browse(self, widget, folder):
        for child in self.entries.get_children():
            child.destroy()
        self.print_button.set_sensitive(self.can_print())
        try:
            self.root = ad5m_usb.mounted_usb()
            here = ad5m_usb.usb_path(self.root, folder)
            children = sorted(here.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold()))
            if folder != Path("."):
                self.add_row("Up one folder", self.browse, folder.parent)
            for child in children:
                if child.is_symlink():
                    continue
                if child.is_dir():
                    self.add_row(child.name + "/", self.browse, folder / child.name)
                elif child.suffix.lower() == ".gcode" and child.is_file():
                    self.add_row(child.name, self.select_file, folder / child.name)
            self.folder = folder
            self.status.set_text("Tap a G-code file to import." if self.entries.get_children()
                                 else "No .gcode files in this folder.")
        except (OSError, ValueError):
            self.status.set_text("Insert a FAT32 USB drive and tap Refresh.")
        self.entries.show_all()

    def add_row(self, label, callback, relative):
        button = Gtk.Button(label=label)
        button.set_size_request(-1, round(self._gtk.font_size * 4.4))
        text = button.get_child()
        text.set_xalign(0)
        text.set_margin_start(8)
        text.set_line_wrap(True)
        text.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        text.set_max_width_chars(36)
        attrs = Pango.AttrList()
        attrs.insert(Pango.attr_scale_new(1.3))
        text.set_attributes(attrs)
        button.connect("clicked", callback, relative)
        self.entries.pack_start(button, False, False, 0)

    def select_file(self, widget, relative):
        if self.busy:
            return
        self.busy = True
        self.imported = None
        for control in (self.print_button, self.entries, self.refresh):
            control.set_sensitive(False)
        self.status.set_text(f"Importing {relative.name}…")
        client = self._screen.apiclient
        root = self.root

        def worker():
            try:
                path = ad5m_usb.upload(client.endpoint, client.api_key, root, relative)
                GLib.idle_add(self.finished, client, path, "")
            except FileNotFoundError:
                GLib.idle_add(self.finished, client, None, "USB file or drive was removed.")
            except Exception as exc:
                logging.warning("USB import failed: %s", exc)
                GLib.idle_add(self.finished, client, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def finished(self, client, path, error):
        self.busy = False
        self.refresh.set_sensitive(True)
        self.entries.set_sensitive(True)
        if path and client is self._screen.apiclient:
            self.imported = (client, path)
            self.status.set_text(f"Imported {Path(path).name}. You can remove the drive.")
            self.print_button.set_sensitive(self.can_print())
        else:
            self.status.set_text(f"Import failed: {error}" if error else "Printer connection changed.")
        return False

    def can_print(self):
        return (self.imported is not None and self.imported[0] is self._screen.apiclient
                and self._printer.state == "ready")

    def print_imported(self, widget):
        if self.can_print():
            self._screen._confirm_send_action(widget, "Start printing the imported file?",
                                              "printer.print.start", {"filename": self.imported[1]})
