"""Fill and drain a simulated MCU move queue across the paced AD5M bridge."""
import argparse
from collections import deque
from pathlib import Path
import socket
import sys
import tempfile
import time

from paced_uart import paced_uart

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "move_queue"))
from check_native import running, wait_for_path

BATCH = 16


def poll_queue(eventtime, link, deadline):
    if eventtime < deadline:
        link.send("get_move_queue")
    return eventtime + .15


def check_queue(klipper, endpoint):
    sys.path.insert(0, str(klipper / "klippy"))
    import reactor
    import serialhdl

    loop = reactor.Reactor()
    link = serialhdl.SerialReader(loop)
    reports = deque()
    faults = deque()
    errors = []

    def wait_report(condition, deadline):
        while loop.monotonic() < deadline:
            assert not faults, list(faults)
            while reports:
                report = reports.popleft()
                if condition(report):
                    return report
            loop.pause(loop.monotonic() + .004)
        raise AssertionError("Timed out waiting for the expected move queue report")

    def heartbeat(eventtime):
        # Klippy keeps the bridge lease alive with clock polls.
        link.send("get_clock")
        return eventtime + 1.

    def exercise(eventtime):
        try:
            link.connect_ad5m_bridge(endpoint)
            parser = link.get_msgparser()
            assert parser.get_constant_int("SERIAL_BAUD") == 230400
            assert parser.get_constant_int("RECEIVE_WINDOW") == 192
            link.register_response(reports.append, "move_queue_status")
            link.register_response(faults.append, "shutdown")
            link.register_response(lambda params: None, "stats")
            link.send("allocate_oids count=1")
            link.send("config_digital_out oid=0 pin=gpio0 value=0"
                      " default_value=0 max_duration=0")
            link.send("finalize_config crc=0")
            status = link.send_with_response("get_config", "config")
            capacity = status["move_count"]
            assert status["is_config"] and capacity == 1024, status
            link.send(f"set_move_queue_reports batch={BATCH}")
            wait_report(lambda r: r["capacity"] == capacity and not r["used"],
                        loop.monotonic() + 2.)
            clock = link.send_with_response("get_clock", "clock")["clock"]
            freq = parser.get_constant_int("CLOCK_FREQ")
            start = loop.monotonic()
            link.register_response(lambda params: None, "clock")
            loop.register_timer(heartbeat, start + 1.)

            def queue_output(offset):
                when = (clock + round(offset * freq)) & 0xffffffff
                link.send(f"queue_digital_out oid=0 clock={when} on_ticks=1")

            for index in range(BATCH):
                queue_output(1.8 + index * .003)
            for index in range(capacity - BATCH):
                queue_output(3. + index * .002)
            for index in range(BATCH):
                queue_output(5.3 + index * .005)
            # Submit the extra commands immediately. The Allwinner must hold
            # the excess across the real credit-controlled UART send path.
            link.send("get_move_queue")
            full = wait_report(lambda r: r["used"] == capacity, start + 3.5)
            assert full["freed"] == 0 and full["peak"] == capacity, full
            refilled = wait_report(
                lambda r: r["used"] == capacity and r["freed"] == BATCH,
                start + 3.5)
            assert refilled["peak"] == capacity, refilled
            link.send("get_move_queue")
            drain_deadline = start + 7.
            poll = loop.register_timer(lambda now: poll_queue(now, link, drain_deadline),
                                       loop.monotonic())
            try:
                drained = wait_report(
                    lambda r: r["freed"] == capacity + BATCH and not r["used"],
                    drain_deadline)
            finally:
                loop.unregister_timer(poll)
            assert drained["peak"] == capacity and not faults, (drained, list(faults))
            print(f"Bridge held {BATCH} extra commands at {capacity}/{capacity} slots. "
                  f"All {drained['freed']} commands drained without overflow.", flush=True)
        except BaseException as exc:
            errors.append(exc)
        finally:
            link.disconnect()
            loop.end()

    loop.register_callback(exercise)
    loop.run()
    if errors:
        raise errors[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("klipper_source", type=Path)
    args = parser.parse_args()
    klipper = args.klipper_source.resolve()
    work = Path(tempfile.mkdtemp(prefix="queue-load-", dir=klipper.parent))
    firmware = str(klipper / "out-linux/klipper.elf")
    mcu_pty = work / "mcu.tty"
    with socket.socket() as assigned:
        assigned.bind(("127.0.0.1", 0))
        port = assigned.getsockname()[1]
    print("Queue load test logs:", work, flush=True)
    with running([firmware, "-I", str(mcu_pty)], work / "mcu.log"):
        wait_for_path(mcu_pty)
        with paced_uart(mcu_pty, 230400) as uart:
            command = [sys.executable, str(klipper / "klippy/ad5m_bridge.py"),
                       "--bind", "127.0.0.1", "--host", "127.0.0.1",
                       "--uart", uart, str(port)]
            logfile = work / "bridge.log"
            with running(command, logfile) as bridge:
                deadline = time.monotonic() + 10
                while "Listening on" not in logfile.read_text():
                    assert bridge.poll() is None and time.monotonic() < deadline, (
                        logfile.read_text())
                    time.sleep(.02)
                check_queue(klipper, f"ad5m://127.0.0.1:{port}")
                assert bridge.wait(timeout=5) == 1, logfile.read_text()


if __name__ == "__main__":
    main()
