"""Exercise the packaged KlipperScreen under Xvfb against an isolated simulated printer."""
import argparse
import json
import os
import re
from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote
from urllib.request import Request, urlopen

from check_homing import add_ports, make_config, running, wait_for_path, wait_log


@contextmanager
def simulator(work, klipper, firmware, klippy_python, moonraker_python):
    data = work / "printer_data"
    for name in ("config", "comms", "gcodes", "logs"):
        (data / name).mkdir(parents=True)
    main, head, home, port = add_ports(4)
    conf = data / "config/printer.cfg"
    make_config(conf, main, head, home, False)
    with conf.open("a") as config:
        config.write(f"\n[virtual_sdcard]\npath: {data}/gcodes\n[display_status]\n[pause_resume]\n")
    (data / "config/moonraker.conf").write_text(
        f"[server]\nhost: 127.0.0.1\nport: {port}\nklippy_uds_address: {data}/comms/klippy.sock\n"
        "[authorization]\ntrusted_clients: 127.0.0.1\n[machine]\nprovider: none\n"
        "validate_config: false\nvalidate_service: false\n[history]\n")
    with ExitStack() as stack:
        for name in ("main", "head"):
            gpio = work / (name + ".gpio")
            gpio.write_bytes(bytes(16))
            stack.enter_context(running([firmware, "-I", work / name], work / (name + ".log"),
                                        env=dict(os.environ, KLIPPER_TEST_GPIO_FILE=str(gpio))))
            wait_for_path(work / name)
        bridge_log = work / "bridge.log"
        bridge_command = [
            klippy_python, klipper / "klippy/ad5m_bridge.py", "--bind", "127.0.0.1",
            "--host", "127.0.0.1", "--test-pipe", "--uart", work / "main", str(main),
            "--uart", work / "head", str(head), "--home-port", str(home)]
        bridge = stack.enter_context(running(bridge_command, bridge_log))
        wait_log(bridge_log, "Local homing listening")
        stack.enter_context(running([
            klippy_python, klipper / "klippy/klippy.py", conf, "-I", data / "comms/klippy.tty",
            "-a", data / "comms/klippy.sock", "-l", data / "logs/klippy.log"], work / "klippy.log"))
        stack.enter_context(running([moonraker_python, "-m", "moonraker", "-d", data], work / "moonraker.log"))
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            try:
                with urlopen(f"http://127.0.0.1:{port}/server/info", timeout=1) as info:
                    if json.load(info)["result"]["klippy_state"] == "ready":
                        break
            except OSError:
                pass
            time.sleep(.1)
        else:
            raise RuntimeError((work / "moonraker.log").read_text())
        def reset_bridge():
            bridge.terminate()
            bridge.wait(timeout=5)
            log = work / "bridge-recovery.log"
            stack.enter_context(running([*bridge_command, "--reset-mcus"], log))
            wait_log(log, "Local homing listening", timeout=12)
            assert "Both MCU resets confirmed" in log.read_text()

        yield port, reset_bridge


def check_screen(rootfs, port, reset_bridge):
    sys.path.insert(0, str(rootfs / "opt/klipperscreen"))
    os.chdir(rootfs / "opt/klipperscreen")
    from screen import GLib, Gtk, KlipperScreen
    from ks_includes import ad5m_usb

    url = f"http://127.0.0.1:{port}"

    def api(path):
        with urlopen(url + path, timeout=3) as response:
            return json.load(response)["result"]

    def pump(predicate, message):
        deadline = time.monotonic() + 25
        while not predicate():
            if time.monotonic() > deadline:
                raise AssertionError(message)
            GLib.MainContext.default().iteration(False)
            time.sleep(.005)

    def job():
        return api("/printer/objects/query?print_stats")["status"]["print_stats"]

    def click(panel, label):
        next(row for row in panel.entries.get_children() if row.get_label() == label).clicked()

    # /dev/shm supplies a real mount boundary for the automounter's symlink.
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        tmp, folder = Path(tmp), Path(folder)
        template = (rootfs / "opt/ad5m-external/KlipperScreen.conf").read_text()
        config = re.sub(r"(?m)^moonraker_host: .+$", "moonraker_host: 127.0.0.1", template)
        config = re.sub(r"(?m)^moonraker_port: .+$", f"moonraker_port: {port}", config)
        config = config.replace("/root/printer_data/config/KlipperScreen.conf",
                                str(rootfs / "root/printer_data/config/KlipperScreen.conf"))
        (tmp / "KlipperScreen.conf").write_text(config)
        ad5m_usb.USB_LINK = tmp / "usb"
        ad5m_usb.MEDIA = Path("/dev")
        KlipperScreen.set_screen_brightness = lambda *args: None  # No Allwinner backlight under Xvfb.
        win = KlipperScreen(SimpleNamespace(configfile=str(tmp / "KlipperScreen.conf"), monitor=0))
        assert not win._config.get_errors(), win._config.get_errors()
        pump(lambda: win._cur_panels[-1:] == ["main_menu"], "KlipperScreen did not reach the main menu")
        win.panels["main_menu"].labels["usb_import"].clicked()
        panel = win.panels["usb_import"]
        assert "Insert a FAT32" in panel.status.get_text()
        assert not panel.print_button.get_sensitive()
        fixture = folder / "Café part 1.gcode"
        payload = b"; USB import fixture\n" * 16000 + b"G4 P250\nM400\n"
        fixture.write_bytes(payload)
        (folder / "notes.txt").write_text("hidden")
        (folder / "removed.gcode").touch()
        (folder / "empty.gcode").touch()
        for number in range(16):
            (folder / f"part-{number:02d}.gcode").touch()
        long_name = "foot_1_x2_PETG_16m24s_" + "long_filename_" * 7 + ".gcode"
        (folder / long_name).touch()
        ad5m_usb.USB_LINK.symlink_to("/dev/shm")
        panel.refresh.clicked()
        click(panel, folder.name + "/")
        assert "notes.txt" not in [r.get_label() for r in panel.entries.get_children()]
        rows = panel.entries.get_children()
        viewport = panel.entries.get_parent()
        pump(lambda: rows[-1].get_allocated_height() > 1, "File list was not laid out")
        row_height = rows[0].get_allocated_height()
        assert 3 <= viewport.get_allocated_height() // row_height <= 4
        for button in (panel.refresh, panel.print_button):
            x, y = button.translate_coordinates(win, 0, 0)
            assert button.get_allocated_height() >= 60 and y >= 0
            assert x + button.get_allocated_width() <= 800 and y + button.get_allocated_height() <= 480
        long_label = next(row.get_child() for row in rows if row.get_label() == long_name)
        assert long_label.get_layout().get_line_count() > 1 and win.get_size().width == 800
        adjustment = viewport.get_parent().get_vadjustment()
        adjustment.set_value(adjustment.get_upper() - adjustment.get_page_size())
        assert adjustment.get_value() > 0
        adjustment.set_value(0)
        (folder / "removed.gcode").unlink()
        click(panel, "removed.gcode")
        pump(lambda: not panel.busy, "Failed source read timed out")
        assert "Import failed" in panel.status.get_text() and not panel.print_button.get_sensitive()
        click(panel, "empty.gcode")
        pump(lambda: not panel.busy, "Empty source read timed out")
        assert "empty" in panel.status.get_text() and not panel.print_button.get_sensitive()
        client = win.apiclient
        win.apiclient = SimpleNamespace(endpoint="http://127.0.0.1:0", api_key=None)
        click(panel, fixture.name)
        pump(lambda: not panel.busy, "Failed upload timed out")
        assert "Import failed" in panel.status.get_text() and not panel.print_button.get_sensitive()
        win.apiclient = client
        import http.client
        interrupted = folder / "interrupted.gcode"
        interrupted.write_bytes(payload)
        panel.browse(None, Path(folder.name))
        send = http.client.HTTPConnection.send

        def interrupt_after_chunk(connection, chunk):
            send(connection, chunk)
            if len(chunk) == 65536:
                interrupted.write_bytes(b"")

        with patch.object(http.client.HTTPConnection, "send", interrupt_after_chunk):
            click(panel, interrupted.name)
            pump(lambda: not panel.busy, "Interrupted source read timed out")
        assert "before the upload finished" in panel.status.get_text()
        assert not panel.print_button.get_sensitive()
        assert not any(item["path"].endswith("/" + interrupted.name)
                       for item in api("/server/files/list?root=gcodes"))
        before = job()
        for attempt in range(2):
            click(panel, fixture.name)
            assert not panel.print_button.get_sensitive()
            pump(lambda: not panel.busy, "Moonraker upload timed out")
            assert panel.print_button.get_sensitive(), panel.status.get_text()
            new_path = panel.imported[1]
            with urlopen(url + "/server/files/gcodes/" + quote(new_path)) as saved:
                assert saved.read() == payload
            if attempt == 0:
                first = new_path
        assert first != new_path
        ad5m_usb.USB_LINK.unlink()
        fixture.unlink()
        assert job()["filename"] == before["filename"]
        panel.print_button.clicked()
        win.confirm.response(Gtk.ResponseType.CANCEL)
        assert job()["filename"] == before["filename"]
        panel.print_button.clicked()
        win.confirm.response(Gtk.ResponseType.OK)
        pump(lambda: job()["state"] == "complete" and job()["filename"] == new_path,
             "Simulator did not finish the explicitly confirmed print")
        print("PASS: packaged main menu, missing drive, file selection, missing/empty file, interrupted transfer, offline host, "
              "duplicate import, byte-identical upload, removal, Cancel, and confirmed simulated print.",
              flush=True)
        from panels import ad5m_recover
        endpoint = tmp / "endpoint.json"
        endpoint.write_text(json.dumps({"hostname": "127.0.0.1", "port": port}))
        with patch.object(ad5m_recover, "EXTERNAL_MODE", endpoint), \
                patch.object(ad5m_recover, "MAINSAIL_CONFIG", endpoint), \
                patch.object(ad5m_recover, "reset_bridge", side_effect=reset_bridge) as reset:
            win.show_panel("ad5m_recover", "Recover printer")
            recovery = win.panels["ad5m_recover"]
            recovery.reset.clicked()
            pump(recovery.reset.get_sensitive, "Ready guard timed out")
            reset.assert_not_called()
            with urlopen(Request(url + "/printer/emergency_stop", method="POST"), timeout=5):
                pass
            pump(lambda: win._cur_panels[-1:] == ["splash_screen"], "Missing shutdown screen")
            win.panels["splash_screen"].labels["menu"].clicked()
            win.panels[win._cur_panels[-1]].labels["ad5m_recover"].clicked()
            win.panels["ad5m_recover"].reset.clicked()
            pump(lambda: api("/server/info")["klippy_state"] == "ready", "Fault did not clear")
            reset.assert_called_once()
            assert job()["state"] == "standby"
            assert not api("/printer/objects/query?toolhead=homed_axes")["status"]["toolhead"]["homed_axes"]
            print("PASS: error-screen recovery resets both simulated MCUs and returns to Ready unhomed.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path, help="Extracted installer rootfs")
    parser.add_argument("instance", type=Path, help="Host directory containing klipper, venv and moonraker-env")
    parser.add_argument("firmware", type=Path, help="Test Linux MCU executable from the homing tests")
    args = parser.parse_args()
    instance = args.instance.resolve()
    with tempfile.TemporaryDirectory(prefix="ad5m-usb-sim-") as temp:
        with simulator(Path(temp), instance / "klipper", args.firmware.resolve(),
                       instance / "venv/bin/python", instance / "moonraker-env/bin/python") as simulation:
            check_screen(args.rootfs.resolve(), *simulation)
