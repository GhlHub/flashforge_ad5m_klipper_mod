"""Wait for a fresh printer boot without opening either MCU transport."""
from configparser import RawConfigParser
from pathlib import Path
import socket
import time

# Read the address independently of custom G-code and SAVE_CONFIG syntax.
section = Path("printer_data/config/printer.cfg").read_text().split("[ad5m_homing]", 1)[1]
config = RawConfigParser()
config.read_string("[homing]\n" + section.split("\n[", 1)[0])
endpoint = (config["homing"]["address"], config["homing"].getint("port"))
while True:
    try:
        # EOF with no homing request releases the connection without motion.
        with socket.create_connection(endpoint, timeout=2):
            break
    except OSError:
        time.sleep(2)
