"""Stream one locally mounted G-code file into the connected printer's Moonraker."""
import hashlib
import http.client
import json
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit
from uuid import uuid4

USB_LINK = Path("/root/printer_data/gcodes/usb")
MEDIA = Path("/media")


def mounted_usb():
    root = USB_LINK.resolve(strict=True)
    if root.parent != MEDIA or not root.is_mount():
        raise OSError("Insert a FAT32 USB drive and tap Refresh.")
    return root


def usb_path(root, relative):
    if mounted_usb() != root:
        raise OSError("USB drive changed. Tap Refresh.")
    path = (root / relative).resolve(strict=True)
    path.relative_to(root)
    return path


def upload(endpoint, api_key, root, relative):
    path = usb_path(root, relative)
    if path.suffix.lower() != ".gcode" or not path.is_file():
        raise ValueError("Choose a .gcode file.")
    # FAT filenames can include non-ASCII characters. Keep the header single-line.
    name = path.name.strip()
    if any(ord(c) < 32 or c in '"\\' for c in name):
        raise ValueError("Rename this file on the USB drive and try again.")
    boundary = uuid4().hex
    directory = "USB/" + uuid4().hex
    prefix = (f'--{boundary}\r\nContent-Disposition: form-data; name="path"\r\n\r\n'
              f'{directory}\r\n--{boundary}\r\nContent-Disposition: form-data; '
              f'name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode()
    checksum_field = (f'\r\n--{boundary}\r\nContent-Disposition: form-data; '
                      'name="checksum"\r\n\r\n').encode()
    end = f"\r\n--{boundary}--\r\n".encode()
    url = urlsplit(endpoint)
    conn_type = {"http": http.client.HTTPConnection, "https": http.client.HTTPSConnection}[url.scheme]
    conn = conn_type(url.hostname, url.port, timeout=60)
    try:
        with path.open("rb") as src:
            info = os.fstat(src.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
                raise ValueError("The selected file is empty or unreadable.")
            conn.putrequest("POST", url.path.rstrip("/") + "/server/files/upload")
            conn.putheader("Content-Type", f"multipart/form-data; boundary={boundary}")
            conn.putheader("Content-Length", str(len(prefix + checksum_field + end) + 64 + info.st_size))
            if api_key:
                conn.putheader("X-Api-Key", api_key)
            conn.endheaders(prefix)
            digest = hashlib.sha256()
            remaining = info.st_size
            while remaining:
                chunk = src.read(min(65536, remaining))
                if not chunk:
                    raise OSError("The drive stopped responding before the upload finished.")
                digest.update(chunk)
                conn.send(chunk)
                remaining -= len(chunk)
            conn.send(checksum_field + digest.hexdigest().encode() + end)
        response = conn.getresponse()
        if response.status != 201:
            raise OSError(f"Moonraker returned HTTP {response.status}.")
        result = json.loads(response.read(65536))
        item = result.get("item", {})
        remote = f"{directory}/{name}"
        if item.get("root") != "gcodes" or item.get("path") != remote:
            raise ValueError("Moonraker did not confirm the uploaded filename.")
        return remote
    finally:
        conn.close()
