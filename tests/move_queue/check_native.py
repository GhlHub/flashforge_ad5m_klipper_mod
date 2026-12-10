"""Exercise firmware telemetry over a PTY, then query it through Klippy."""

import argparse
from collections import deque
from contextlib import contextmanager
import json
import socket
from pathlib import Path
import subprocess
import sys
import tempfile
import time


@contextmanager
def running(command, logfile, **kwargs):
    with logfile.open("wb") as log, subprocess.Popen(
        command, stdout=log, stderr=subprocess.STDOUT, **kwargs
    ) as proc:
        try:
            yield proc
        finally:
            proc.terminate()
            proc.wait(timeout=5)


def wait_for_path(path):
    deadline = time.monotonic() + 10
    while not path.exists():
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting for {path}")
        time.sleep(0.02)


def check_firmware(tty, batch):
    import reactor
    import serialhdl

    loop = reactor.Reactor()
    serial = serialhdl.SerialReader(loop)
    reports = deque()
    triggers = deque()
    shutdown_messages = deque()
    errors = []
    results = []

    def report_where(predicate):
        deadline = loop.monotonic() + 3
        while loop.monotonic() < deadline:
            while reports:
                report = reports.popleft()
                if predicate(report):
                    return report
            loop.pause(loop.monotonic() + .005)
        raise AssertionError("Timed out waiting for move queue snapshot")

    def query(predicate=lambda report: True):
        serial.send("get_move_queue")
        return report_where(predicate)

    def exercise(eventtime):
        try:
            serial.connect_pipe(str(tty))
            serial.register_response(reports.append, "move_queue_status")
            serial.register_response(triggers.append, "trsync_state", oid=2)
            serial.register_response(shutdown_messages.append, "shutdown")
            serial.send("allocate_oids count=3")
            serial.send("config_digital_out oid=0 pin=gpio0 value=0"
                        " default_value=0 max_duration=0")
            serial.send("config_stepper oid=1 step_pin=gpio1 dir_pin=gpio2"
                        " invert_step=0 step_pulse_ticks=100")
            serial.send("config_trsync oid=2")
            serial.send("finalize_config crc=0")
            config = serial.send_with_response("get_config", "config")
            capacity = config["move_count"]
            assert config["is_config"] and capacity >= batch + 2, config
            serial.send(f"set_move_queue_reports batch={batch}")
            initial = report_where(lambda report: report["capacity"] > 0)
            assert initial["used"] == initial["freed"] == initial["peak"] == 0
            assert initial["capacity"] == capacity
            base = serial.send_with_response("get_clock", "clock")["clock"]
            freq = serial.get_msgparser().get_constant_int("CLOCK_FREQ")
            for index in range(batch + 2):
                offset = .65 + index * .01 if index < batch else 1.4 + index * .01
                clock = (base + int(offset * freq)) & 0xffffffff
                serial.send(f"queue_digital_out oid=0 clock={clock} on_ticks=1")
            full = query(lambda report: report["used"] == batch + 2)
            assert full["freed"] == 0 and full["peak"] == batch + 2, full
            pushed = report_where(lambda report: report["freed"] >= batch)
            assert pushed["freed"] == batch and pushed["used"] == 2, pushed
            loop.pause(loop.monotonic() + 1.1)
            assert not reports, reports
            tail = query(lambda report: report["used"] == 0)
            assert tail["freed"] == tail["peak"] == batch + 2, tail

            base = serial.send_with_response("get_clock", "clock")["clock"]
            clock = (base + freq) & 0xffffffff
            serial.send(f"reset_step_clock oid=1 clock={clock}")
            serial.send("trsync_start oid=2 report_clock=0 report_ticks=0"
                        " expire_reason=2")
            serial.send("stepper_stop_on_trigger oid=1 trsync_oid=2")
            for _ in range(3):
                serial.send(f"queue_step oid=1 interval={freq // 4} count=4 add=0")
            serial.send(f"queue_digital_out oid=0 clock={clock} on_ticks=1")
            step = query(lambda report: report["used"] == 3)
            assert step["freed"] == tail["freed"] + 1, step
            serial.send("trsync_trigger oid=2 reason=1")
            stopped = query(lambda report: report["used"] == 1)
            assert triggers and triggers[0]["trigger_reason"] == 1, triggers
            assert stopped["freed"] == step["freed"] + 2, stopped
            serial.send("emergency_stop")
            deadline = loop.monotonic() + 2
            while not shutdown_messages:
                assert loop.monotonic() < deadline, "MCU did not shut down"
                loop.pause(loop.monotonic() + .005)
            status = serial.send_with_response("get_config", "config")
            assert status["is_shutdown"], status
            reset = query(lambda report: report["epoch"] != initial["epoch"])
            assert reset["capacity"] == capacity
            assert reset["used"] == reset["freed"] == reset["peak"] == 0, reset
            results.append(capacity)
        except BaseException as exc:
            errors.append(exc)
        finally:
            serial.disconnect()
            loop.end()

    loop.register_callback(exercise)
    loop.run()
    if errors:
        raise errors[0]
    print(f"Native MCU batch {batch}: capacity {results[0]}, push, tail, "
          "stepper, homing trigger and shutdown checks passed")


def check_host(src, tty, work, eboard=None):
    config = work / "printer.cfg"
    api = work / "klippy.sock"
    secondary = f"[mcu eboard]\nserial: {eboard}\n" if eboard else ""
    config.write_text(f"""{secondary}
[mcu]
serial: {tty}
move_queue_report_batch: 8

[printer]
kinematics: none
max_velocity: 100
max_accel: 1000

[manual_stepper queue_probe]
step_pin: gpio1
dir_pin: gpio2
microsteps: 1
rotation_distance: 40
velocity: 80
accel: 1000
""")
    with running([sys.executable, str(src / "klippy/klippy.py"), str(config),
                  "-a", str(api), "-l", str(work / "klippy.log")],
                 work / "klippy-stdout.log"):
        wait_for_path(api)
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(5)
            conn.connect(str(api))
            incoming = b""
            request_id = 0

            def ask(method, params):
                nonlocal incoming, request_id
                request_id += 1
                conn.sendall(json.dumps(dict(id=request_id, method=method,
                                             params=params)).encode() + b"\x03")
                while True:
                    while b"\x03" not in incoming:
                        data = conn.recv(65536)
                        if not data:
                            raise RuntimeError("Klippy API closed")
                        incoming += data
                    frame, incoming = incoming.split(b"\x03", 1)
                    reply = json.loads(frame)
                    if reply.get("id") == request_id:
                        if "error" in reply:
                            raise RuntimeError(reply)
                        return reply["result"]

            def status():
                result = ask("objects/query", {"objects": {"mcu": None}})
                return result["status"]["mcu"].get("move_queue", {})

            deadline = time.monotonic() + 10
            while ask("info", {})["state"] != "ready":
                assert time.monotonic() < deadline, "Klippy did not become ready"
                time.sleep(.1)
            before = status()
            # Use widely spaced pulses so the native Linux timer can run
            # the test without real-time scheduling privileges.
            ask("gcode/script", {"script": "MANUAL_STEPPER STEPPER=queue_probe"
                                         " MOVE=8 SPEED=8 ACCEL=0\nM400"})
            deadline = time.monotonic() + 5
            while True:
                after = status()
                if after.get("freed", 0) > before.get("freed", 0) and not after["used"]:
                    break
                assert time.monotonic() < deadline, after
                time.sleep(.1)
            assert after["peak"] > 0 and after["host_heap_pending"] == 0, after
            # This stepper starts with last_step_clock == 0. Its first
            # queue_step uses a slot even when the legacy heap skips it.
            assert after["host_move_commands"] == after["freed"], after
            assert after["host_move_commands"] == after["host_heap_insertions"] + 1, after
            print("Klippy API after virtual movement:", json.dumps(after, sort_keys=True))


def check_shutdown(tty):
    import reactor
    import serialhdl

    loop = reactor.Reactor()
    link = serialhdl.SerialReader(loop)
    result = []

    def query(eventtime):
        try:
            link.connect_pipe(str(tty))
            result.append(link.send_with_response("get_config", "config"))
        finally:
            link.disconnect()
            loop.end()

    loop.register_callback(query)
    loop.run()
    assert result and result[0]["is_shutdown"], result


def check_bridge(src, firmware, work):
    main = work / "main.tty"
    eboard = work / "eboard.tty"
    with socket.socket() as main_port, socket.socket() as eboard_port:
        main_port.bind(("127.0.0.1", 0))
        eboard_port.bind(("127.0.0.1", 0))
        main_port_num = main_port.getsockname()[1]
        eboard_port_num = eboard_port.getsockname()[1]
    bridge_log = work / "bridge.log"
    with running([str(firmware), "-I", str(main)], work / "main.log"), \
         running([str(firmware), "-I", str(eboard)], work / "eboard.log"):
        wait_for_path(main)
        wait_for_path(eboard)
        command = [sys.executable, str(src / "klippy/ad5m_bridge.py"),
                   "--bind", "127.0.0.1", "--host", "127.0.0.1", "--test-pipe",
                   "--uart", str(main), str(main_port_num),
                   "--uart", str(eboard), str(eboard_port_num)]
        with running(command, bridge_log) as bridge:
            deadline = time.monotonic() + 10
            while bridge_log.read_text().count("Listening on") != 2:
                assert bridge.poll() is None and time.monotonic() < deadline
                time.sleep(.02)
            check_host(src, f"ad5m://127.0.0.1:{main_port_num}", work,
                       eboard=f"ad5m://127.0.0.1:{eboard_port_num}")
            assert bridge.wait(timeout=5) == 1, bridge_log.read_text()
            assert "Klippy disconnected" in bridge_log.read_text()
        check_shutdown(main)
        check_shutdown(eboard)
        recovered = work / "recovered"
        recovered.mkdir()
        recovery_log = recovered / "bridge.log"
        with running(command + ["--reset-mcus"], recovery_log) as bridge:
            deadline = time.monotonic() + 10
            while recovery_log.read_text().count("Listening on") != 2:
                assert bridge.poll() is None and time.monotonic() < deadline, (
                    recovery_log.read_text())
                time.sleep(.02)
            assert "Both MCU resets confirmed" in recovery_log.read_text()
            check_host(src, f"ad5m://127.0.0.1:{main_port_num}", recovered,
                       eboard=f"ad5m://127.0.0.1:{eboard_port_num}")
            assert bridge.wait(timeout=5) == 1, recovery_log.read_text()
    print("TCP bridge forwarded mainboard motion and stopped both MCUs on disconnect")
    print("Both MCUs reset and accepted motion after a bridge restart")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("klipper_source", type=Path)
    parser.add_argument("--bridge", action="store_true")
    args = parser.parse_args()
    src = args.klipper_source.resolve()
    sys.path.insert(0, str(src / "klippy"))
    firmware = src / "out-linux/klipper.elf"
    work = Path(tempfile.mkdtemp(prefix="telemetry-", dir=src.parent))
    print("Native test logs:", work, flush=True)
    if args.bridge:
        check_bridge(src, firmware, work)
        return
    for batch in (8, 16):
        tty = work / f"mcu-{batch}.tty"
        with running([str(firmware), "-I", str(tty)], work / f"mcu-{batch}.log"):
            wait_for_path(tty)
            check_firmware(tty, batch)
    tty = work / "host-mcu.tty"
    with running([str(firmware), "-I", str(tty)], work / "host-mcu.log"):
        wait_for_path(tty)
        check_host(src, tty, work)


if __name__ == "__main__":
    main()
