"""Connect simulated MCU serial ports through rate-limited PTYs."""
from contextlib import contextmanager
import errno
import os
import pty
import select
import threading
import tty


@contextmanager
def paced_uart(mcu_pty, baud):
    mcu_fd = os.open(mcu_pty, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    master_fd, slave_fd = pty.openpty()
    tty.setraw(slave_fd)
    os.set_blocking(master_fd, False)
    stopped = threading.Event()
    errors = []

    def transfer(source, target):
        try:
            while not stopped.is_set():
                readable, _, _ = select.select([source], [], [], .05)
                if not readable:
                    continue
                try:
                    data = os.read(source, 4096)
                except BlockingIOError:
                    continue
                # Model one start bit, eight data bits, and one stop bit.
                if not data or stopped.wait(len(data) * 10 / baud):
                    return
                while data and not stopped.is_set():
                    _, writable, _ = select.select([], [target], [], .05)
                    if not writable:
                        continue
                    try:
                        data = data[os.write(target, data):]
                    except BlockingIOError:
                        continue
        except OSError as exc:
            if exc.errno != errno.EIO:
                errors.append(exc)

    workers = [
        threading.Thread(target=transfer, args=(master_fd, mcu_fd)),
        threading.Thread(target=transfer, args=(mcu_fd, master_fd)),
    ]
    try:
        for worker in workers:
            worker.start()
        yield os.ttyname(slave_fd)
    finally:
        stopped.set()
        for worker in workers:
            worker.join()
        for fd in (master_fd, slave_fd, mcu_fd):
            os.close(fd)
    if errors:
        raise errors[0]
