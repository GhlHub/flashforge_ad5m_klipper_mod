# Hash checking of gcode files
#
# See https://github.com/Klipper3d/klipper/commit/ba2b3909cdc51e4d00521510788a3bf95de273a7
# Copyright (C) 2025  minicx <minicx@disroot.org>
# This file may be distributed under the terms of the GNU GPLv3 license.
import hashlib
import re


class Md5Check:
    MAX_HEADER_BYTES = 512
    CHUNK_BYTES = 64 * 1024
    WORK_SLICE = 0.010

    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object("gcode")
        self.reactor = self.printer.get_reactor()
        self.prefix = (";" + config.get("md5_prefix", " MD5:")).encode()
        if len(self.prefix) + 34 > self.MAX_HEADER_BYTES:
            raise config.error("md5_checker: md5_prefix is too long")
        self.printer.register_event_handler("klippy:connect", self.on_connect)

    def on_connect(self):
        self.vc = self.printer.lookup_object("virtual_sdcard", None)
        if self.vc is None:
            raise self.printer.config_error("md5_checker requires virtual_sdcard")
        self.printer.register_event_handler("virtual_sdcard:load_file", self.on_load_file)

    def on_load_file(self):
        try:
            with open(self.vc.file_path(), "rb") as gcode_file:
                header = gcode_file.readline(self.MAX_HEADER_BYTES)
                if not header.startswith(self.prefix):
                    self.gcode.respond_info("md5_check: No MD5 header, skipping check.")
                    return
                expected = header[len(self.prefix):].strip()
                if not header.endswith(b"\n") or not re.fullmatch(b"[0-9a-fA-F]{32}", expected):
                    raise ValueError("Invalid MD5 header")

                digest = hashlib.md5()
                deadline = self.reactor.monotonic() + self.WORK_SLICE
                while True:
                    chunk = gcode_file.read(self.CHUNK_BYTES)
                    if not chunk:
                        break
                    digest.update(chunk)
                    now = self.reactor.monotonic()
                    if now >= deadline:
                        self.reactor.pause(now)
                        deadline = self.reactor.monotonic() + self.WORK_SLICE
                actual = digest.hexdigest()
                if actual.encode() != expected.lower():
                    raise ValueError("MD5 mismatch (computed %s)" % actual)
        except (OSError, ValueError) as exc:
            self.vc.do_cancel()
            raise self.gcode.error("md5_check: %s" % exc) from exc
        self.gcode.respond_info("md5_check: MD5 match: %s" % actual)


def load_config(config):
    return Md5Check(config)
