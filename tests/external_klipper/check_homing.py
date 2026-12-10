"""Run G28 over TCP while driving simulated endstops independently of Klippy."""
import argparse
from contextlib import ExitStack
import json
import mmap
import os
from pathlib import Path
import signal
import socket
import sys
import tempfile
import time

from paced_uart import paced_uart

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "move_queue"))
from check_native import running, wait_for_path


class KlippyAPI:
    def __init__(self, conn):
        self.conn = conn
        self.incoming = b""
        self.request_id = 0

    def send(self, method, params=None):
        self.request_id += 1
        request = dict(id=self.request_id, method=method, params=params or {})
        self.conn.sendall(json.dumps(request).encode() + b"\x03")

    def receive(self):
        while True:
            while b"\x03" not in self.incoming:
                received = self.conn.recv(65536)
                if not received:
                    raise RuntimeError("Klippy disconnected")
                self.incoming += received
            message, self.incoming = self.incoming.split(b"\x03", 1)
            response = json.loads(message)
            if response.get("id") == self.request_id:
                return response

    def ask(self, method, params=None):
        self.send(method, params)
        return self.receive()

    def position(self):
        return self.ask("objects/query", {"objects": {"toolhead": None}})[
            "result"]["status"]["toolhead"]


def wait_log(logfile, marker, count=1, timeout=6):
    deadline = time.monotonic() + timeout
    while logfile.read_text().count(marker) < count:
        assert time.monotonic() < deadline, logfile.read_text()
        time.sleep(.01)


def add_ports(count):
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(count)]
        for reserved in sockets:
            reserved.bind(("127.0.0.1", 0))
        return [reserved.getsockname()[1] for reserved in sockets]


def make_config(path, main_port, head_port, home_port, production_speed):
    # Linux MCU step timers share an ordinary Ubuntu scheduler. A slower
    # default keeps the functional check reliable without real-time priority.
    speed, second_speed = (25, 2.5) if production_speed else (5, 1)
    path.write_text(f"""[mcu]
serial: ad5m://127.0.0.1:{main_port}
move_queue_report_batch: 8

[mcu eboard]
serial: ad5m://127.0.0.1:{head_port}

[ad5m_homing]
address: 127.0.0.1
port: {home_port}

[pwm_tool main_output]
pin: gpio10
maximum_mcu_duration: 0.65

[pwm_tool head_output]
pin: eboard:gpio10
maximum_mcu_duration: 0.65

[printer]
kinematics: corexy
max_velocity: 600
max_accel: 20000

[stepper_x]
step_pin: gpio0
dir_pin: gpio1
enable_pin: !gpio6
microsteps: 16
rotation_distance: 40
endstop_pin: !eboard:gpio0
position_endstop: 110
position_min: -110
position_max: 110.1
homing_positive_dir: true
homing_speed: {speed}
homing_retract_dist: 5
homing_retract_speed: {speed}
second_homing_speed: {second_speed}

[stepper_y]
step_pin: gpio2
dir_pin: gpio3
enable_pin: !gpio7
microsteps: 16
rotation_distance: 40
endstop_pin: !eboard:gpio1
position_endstop: 110
position_min: -110
position_max: 110.1
homing_positive_dir: true
homing_speed: {speed}
homing_retract_dist: 5
homing_retract_speed: {speed}
second_homing_speed: {second_speed}

[stepper_z]
step_pin: gpio4
dir_pin: gpio5
enable_pin: !gpio8
microsteps: 16
rotation_distance: 8
endstop_pin: !gpio9
position_endstop: 0
position_max: 10
""")


def home_axis(api, klippy, gpio, logfile, axis, pin, pause_host=False,
              check_outputs=None):
    gpio[pin] = 1
    api.send("gcode/script", {"script": f"G28 {axis}"})
    wait_log(logfile, f"Local {axis} homing: approach")
    try:
        if pause_host:
            klippy.send_signal(signal.SIGSTOP)
        time.sleep(.63)
        gpio[pin] = 0
        wait_log(logfile, f"Local {axis} homing: retract")
        if check_outputs is not None:
            check_outputs()
        time.sleep(.37)
        gpio[pin] = 1
        wait_log(logfile, f"Local {axis} homing: slow approach")
        if check_outputs is not None:
            check_outputs()
        time.sleep(.84)
        gpio[pin] = 0
        wait_log(logfile, f"Local {axis} homing completed")
    finally:
        if pause_host:
            klippy.send_signal(signal.SIGCONT)
    result = api.receive()
    assert "error" not in result, result
    position = api.position()
    assert axis.lower() in position["homed_axes"], position
    assert abs(position["position"][pin] - 110.) < .2, position


def check_paced_motion(api):
    def queue_status():
        reply = api.ask("objects/query", {"objects": {"mcu": ["move_queue"]}})
        return reply["result"]["status"]["mcu"]["move_queue"]

    before = queue_status()
    moves = ["G1 X-.2 Y-.2 F300", "G1 X.2 Y.2"] * 32
    script = "\n".join(["G91", "M204 S100", *moves, "M400"])
    result = api.ask("gcode/script", {"script": script})
    assert "error" not in result, result
    deadline = time.monotonic() + 3
    while True:
        after = queue_status()
        generated = after["host_move_commands"] - before["host_move_commands"]
        released = after["freed"] - before["freed"]
        if generated >= len(moves) and released >= len(moves):
            break
        assert time.monotonic() < deadline, after
        time.sleep(.02)
    position = api.position()["position"]
    assert all(abs(value - 109.5) < .2 for value in position[:2]), position
    print(f"Paced UART motion reported {generated} host commands and "
          f"{released} released MCU slots", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("klipper_source", type=Path)
    parser.add_argument("--production-speed", action="store_true",
                        help="Use the 5M's 25 and 2.5 mm/s homing speeds")
    parser.add_argument("--paced-uart", action="store_true",
                        help="Use the production serial path through 230400-baud PTYs")
    parser.add_argument("--interrupt-bridge", action="store_true",
                        help="Interrupt the bridge during X homing instead of testing a stuck switch")
    args = parser.parse_args()
    klipper = args.klipper_source.resolve()
    firmware = str(klipper / "out-linux/klipper.elf")
    work = Path(tempfile.mkdtemp(prefix="local-homing-", dir=klipper.parent))
    print("Local homing test logs:", work, flush=True)
    main_tty, head_tty = work / "main.tty", work / "head.tty"
    main_port, head_port, home_port = add_ports(3)
    main_gpio_path = work / "main-gpio"
    head_gpio_path = work / "head-gpio"
    for path in (main_gpio_path, head_gpio_path):
        path.write_bytes(bytes(16))
    bridge_log = work / "bridge.log"
    config = work / "printer.cfg"
    api_path = work / "klippy.sock"
    make_config(config, main_port, head_port, home_port, args.production_speed)

    with ExitStack() as stack:
        stack.enter_context(running([firmware, "-I", str(main_tty)],
                                    work / "main.log",
                                    env={**os.environ,
                                         "KLIPPER_TEST_GPIO_FILE": str(main_gpio_path)}))
        stack.enter_context(running([firmware, "-I", str(head_tty)],
                                    work / "head.log",
                                    env={**os.environ,
                                         "KLIPPER_TEST_GPIO_FILE": str(head_gpio_path)}))
        main_gp_file = stack.enter_context(main_gpio_path.open("r+b"))
        main_gpio = stack.enter_context(mmap.mmap(main_gp_file.fileno(), 16))
        gp_file = stack.enter_context(head_gpio_path.open("r+b"))
        gpio = stack.enter_context(mmap.mmap(gp_file.fileno(), 16))
        gpio[0] = gpio[1] = 1
        wait_for_path(main_tty)
        wait_for_path(head_tty)
        if args.paced_uart:
            main_uart = stack.enter_context(paced_uart(main_tty, 230400))
            head_uart = stack.enter_context(paced_uart(head_tty, 230400))
            transport_args = []
        else:
            main_uart, head_uart = str(main_tty), str(head_tty)
            transport_args = ["--test-pipe"]
        bridge = stack.enter_context(running([
            sys.executable, str(klipper / "klippy/ad5m_bridge.py"),
            "--bind", "127.0.0.1", "--host", "127.0.0.1", *transport_args,
            "--uart", main_uart, str(main_port),
            "--uart", head_uart, str(head_port),
            "--home-port", str(home_port),
        ], bridge_log))
        wait_log(bridge_log, "Local homing listening")
        klippy = stack.enter_context(running([
            sys.executable, str(klipper / "klippy/klippy.py"), str(config),
            "-a", str(api_path), "-l", str(work / "klippy.log"),
        ], work / "klippy-stdout.log"))
        wait_for_path(api_path)
        conn = stack.enter_context(socket.socket(socket.AF_UNIX))
        conn.settimeout(15)
        conn.connect(str(api_path))
        api = KlippyAPI(conn)
        deadline = time.monotonic() + 10
        while api.ask("info")["result"]["state"] != "ready":
            assert time.monotonic() < deadline, (work / "klippy.log").read_text()
            time.sleep(.05)
        if args.paced_uart:
            status = api.ask("objects/query", {"objects": {
                "mcu": ["mcu_constants"], "mcu eboard": ["mcu_constants"],
            }})["result"]["status"]
            for name, mcu_status in status.items():
                constants = mcu_status["mcu_constants"]
                assert constants.get("SERIAL_BAUD") == 230400, (name, constants)
                assert constants.get("RECEIVE_WINDOW") == 192, (name, constants)

        home_axis(api, klippy, gpio, bridge_log, "X", 0, pause_host=True)
        result = api.ask("gcode/script", {
            "script": "SET_PIN PIN=main_output VALUE=1\n"
                      "SET_PIN PIN=head_output VALUE=1\nM400",
        })
        assert "error" not in result, result

        def check_outputs():
            assert (main_gpio[10], gpio[10]) == (1, 1), bridge_log.read_text()

        home_axis(api, klippy, gpio, bridge_log, "Y", 1,
                  check_outputs=check_outputs)
        check_outputs()
        result = api.ask("gcode/script", {"script": "G91\nG1 X-.5 Y-.5 F60\nM400"})
        assert "error" not in result, result
        moved = api.position()
        assert moved["homed_axes"] == "xy", moved
        assert all(abs(value - 109.5) < .2 for value in moved["position"][:2]), moved
        print("Homed X while Klippy was suspended, homed Y, and resumed motion",
              flush=True)
        print("Both timed outputs kept receiving updates through local Y homing",
              flush=True)
        if args.paced_uart:
            check_paced_motion(api)
            check_outputs()

        if args.interrupt_bridge:
            gpio[0] = 1
            api.send("gcode/script", {"script": "G28 X"})
            wait_log(bridge_log, "Local X homing: approach", count=2)
            time.sleep(.65)
            assert bridge.poll() is None
            bridge.send_signal(signal.SIGINT)
            result = api.receive()
            wait_log(bridge_log, "Bridge service stopped")
        else:
            # Leave the X endstop asserted across all stages of the request.
            result = api.ask("gcode/script", {"script": "G28 X"})
            wait_log(bridge_log, "Endstop stayed triggered after retract")
        assert "error" in result, result
        assert bridge.wait(timeout=3) == 1
        assert (main_gpio[10], gpio[10]) == (0, 0)
        assert "x" not in api.position()["homed_axes"]
        if args.interrupt_bridge:
            print("Ctrl+C during X homing left X unhomed and shut down both MCU outputs",
                  flush=True)
        else:
            print("A stuck endstop failed homing and shut down the MCU links", flush=True)


if __name__ == "__main__":
    main()
