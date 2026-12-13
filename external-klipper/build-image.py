#!/usr/bin/env python3
"""Compose the external AD5M USB installer from the tested standalone and split builds."""
import argparse
import hashlib
import ipaddress
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PRINTER = HERE / "printer"
BASE_SHA256 = "65943858747978975c917328e5c604cea1593e9df653814b19bc29015dd84a84"
SPLIT_SHA256 = {
    "mainboard.bin": "88374a1d65b1159bdf85eca79adcff1adf0baecb39eaa0dc09bc078181fe37cc",
    "eboard.hex": "9916253d823e47cfb8e2aaa24d329abc01e2f8d985c4821aa9e2737d38034779",
    "ad5m-allwinner-bridge.tar.gz": "555b2f25e4914594f87126789197a48805b1fdc02468ff7b77e11c6194f5e361",
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_updater(rootfs):
    # The standalone base predates AD5M_KLIPPER_DIR. A mode-aware S54 alone
    # would select the old firmware on every external boot.
    with tarfile.open(rootfs) as archive:
        boot = archive.extractfile("./usr/libexec/mcu_update.sh").read()
        bridge = archive.extractfile("./opt/ad5m-external/update-mcus.sh").read()
        if boot != bridge or b"AD5M_KLIPPER_DIR" not in boot:
            raise ValueError("The boot updater must match the mode-aware bridge firmware updater.")


def compose(args, tmp):
    overlay = tmp / "overlay"
    outer = tmp / "installer"
    outer.mkdir()
    packed = outer / "chroot.tar.xz"
    raw = tmp / "rootfs.tar"
    with tarfile.open(args.standalone) as base:
        with packed.open("wb") as dst:
            shutil.copyfileobj(base.extractfile("./chroot.tar.xz"), dst)
    with raw.open("wb") as dst:
        subprocess.run(["xz", "-dc", packed], stdout=dst, check=True)
    shutil.copytree(ROOT / "device_files/install", outer, dirs_exist_ok=True)
    common = ROOT / "build_overlays/common"
    touch = ROOT / "build_overlays/variant-klipperscreen"
    files = {
        "usr/libexec/mcu_update.sh": common / "usr/libexec/mcu_update.sh",
        "etc/init/install_steps.sh": common / "etc/init/install_steps.sh",
        "etc/init.d/S80klipperscreen": touch / "etc/init.d/S80klipperscreen",
        "etc/init.d/S53ad5m-mode": PRINTER / "S53ad5m-mode",
        "etc/init.d/S61ad5m-bridge": PRINTER / "S61ad5m-bridge",
        "usr/bin/ad5m-mode": PRINTER / "ad5m-mode",
        "opt/klipperscreen/panels/usb_import.py": PRINTER / "usb_import.py",
        "opt/klipperscreen/panels/ad5m_recover.py": PRINTER / "ad5m_recover.py",
        "opt/klipperscreen/ks_includes/ad5m_usb.py": PRINTER / "ad5m_usb.py",
    }
    for script in ("S54mcu_update", "S60klipper", "S65moonraker"):
        files[f"etc/init.d/{script}"] = common / "etc/init.d" / script
    for name, src in files.items():
        dest = overlay / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        dest.chmod(0o644 if name.endswith(".py") else 0o755)

    ext = overlay / "opt/ad5m-external"
    ext.mkdir()
    subprocess.run(["tar", "-xzf", args.split / "ad5m-allwinner-bridge.tar.gz",
                    "--no-same-owner", "-C", ext], check=True)
    (ext / "firmware").mkdir()
    for name in ("mainboard.bin", "eboard.hex"):
        shutil.copyfile(args.split / name, ext / "firmware" / name)
    (ext / "network").write_text(f"PRINTER_IP={args.printer_ip}\nHOST_IP={args.host_ip}\n")
    conf = (PRINTER / "KlipperScreen.conf.in").read_text()
    (ext / "KlipperScreen.conf").write_text(conf.replace("@HOST_IP@", str(args.host_ip))
                                            .replace("@PORT@", str(args.port)))
    (overlay / "etc/ad5m-mode").write_text("external\n")
    mainsail = "opt/mainsail"
    subprocess.run(["tar", "-xf", raw, "--no-same-owner", "-C", overlay, "./" + mainsail], check=True)
    site = overlay / mainsail
    subprocess.run([sys.executable, ROOT / "build_scripts/buildroot/package/mainsail/patch-config-cache.py",
                    site], check=True)
    config = site / "config.json"
    orig = config.read_bytes()
    with tarfile.open(raw) as fs:
        replace = [p for p in files if "./" + p in fs.getnames()] + [mainsail]
    (ext / "mainsail-standalone.json").write_bytes(orig)
    external = dict(json.loads(orig), hostname=str(args.host_ip), port=args.port)
    (ext / "mainsail-external.json").write_text(json.dumps(external, indent=4) + "\n")
    config.unlink()
    config.symlink_to("/run/ad5m-mainsail.json")
    subprocess.run(["tar", "--delete", "-f", raw, *("./" + p for p in replace)], check=True)
    additions = [*files, "etc/ad5m-mode", mainsail, "opt/ad5m-external"]
    subprocess.run(["tar", "--owner=0", "--group=0", "-rf", raw, "-C", overlay,
                    *("./" + p for p in additions)], check=True)
    verify_updater(raw)
    with packed.open("wb") as dst:
        subprocess.run(["xz", "-c", "-T2", "-6", "--lzma2=dict=1MiB", raw], stdout=dst, check=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=args.output.parent, delete=False) as output:
        stage = Path(output.name)
    try:
        subprocess.run(["tar", "--owner=0", "--group=0", "-cf", stage, "-C", outer, "."], check=True)
        stage.chmod(0o644)
        stage.replace(args.output)
    finally:
        stage.unlink(missing_ok=True)
    checksum = f"{sha256(args.output)}  {args.output.name}\n"
    with tempfile.NamedTemporaryFile(mode="w", dir=args.output.parent, delete=False) as manifest:
        manifest.write(checksum)
    Path(manifest.name).chmod(0o644)
    Path(manifest.name).replace(args.output.with_suffix(args.output.suffix + ".sha256"))
    print(checksum, end="", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("standalone", type=Path)
    p.add_argument("split", type=Path)
    p.add_argument("printer_ip", type=ipaddress.IPv4Address)
    p.add_argument("host_ip", type=ipaddress.IPv4Address)
    p.add_argument("--port", type=int, default=7125)
    p.add_argument("--output", type=Path, default=ROOT / "build_output/packages/Adventurer5M-External-Klipper.tgz")
    args = p.parse_args()
    if not 1 <= args.port <= 65535 or args.printer_ip == args.host_ip:
        p.error("Use distinct IPv4 addresses and a port between 1 and 65535.")
    for path, expected in [(args.standalone, BASE_SHA256),
                           *((args.split / n, s) for n, s in SPLIT_SHA256.items())]:
        if sha256(path) != expected:
            p.error(f"Unexpected SHA-256 for {path}")
    with tempfile.TemporaryDirectory(prefix="ad5m-image-") as tmp:
        compose(args, Path(tmp))


if __name__ == "__main__":
    main()
