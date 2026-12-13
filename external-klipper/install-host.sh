#!/bin/bash
# Install an independent Klipper/Moonraker pair for one printer on the wired PC.
set -euo pipefail
if (( $# < 3 || $# > 5 )); then
    echo "Usage: $0 INSTANCE PRINTER_IPV4 PC_IPV4 [MOONRAKER_PORT [SOURCE_CONFIG_DIR]]" >&2
    exit 2
fi
instance=$1
printer=$2
pc=$3
port=${4:-7125}
[[ $instance =~ ^[a-zA-Z0-9][a-zA-Z0-9_-]*$ ]] || { echo "Invalid instance name" >&2; exit 2; }
here=$(cd -- "$(dirname -- "$0")" && pwd)
base="$HOME/.local/share/ad5m/$instance"
data="$base/printer_data"
mkdir -p "$base"
exec 9>"$base/../setup.lock"
flock -n 9 || { echo "Another setup is running for $instance" >&2; exit 1; }
if [[ -d $data ]]; then
    python3 - "$data" "$printer" "$pc" "$port" <<'PY'
from configparser import ConfigParser
from pathlib import Path
import sys
data, printer, pc, port = sys.argv[1:]
cfg = ConfigParser()
cfg.read(Path(data)/"config/moonraker.conf")
if (cfg.get("server","host"),cfg.getint("server","port")) != (pc,int(port)) or f"ad5m://{printer}:7120" not in (Path(data)/"config/printer.base.cfg").read_text():
    sys.exit("Existing instance has different endpoints. Choose a new instance or update its configuration.")
PY
fi
if [[ ! -d $data ]]; then
    python3 - "$base" "$printer" "$pc" "$port" <<'PYTHON'
import configparser
import ipaddress
from pathlib import Path
import socket
import sys
base, printer, pc, port = sys.argv[1:]
if ipaddress.IPv4Address(printer) == ipaddress.IPv4Address(pc):
    sys.exit("The printer and PC need distinct wired addresses.")
for path in Path(base).parent.glob("*/printer_data/config/printer.base.cfg"):
    if f"ad5m://{printer}:7120" in path.read_text():
        sys.exit(f"Printer already configured in {path}")
    conf = configparser.ConfigParser()
    conf.read(path.with_name("moonraker.conf"))
    if (conf["server"]["host"], conf["server"].getint("port")) == (pc, int(port)):
        sys.exit(f"Moonraker address already configured in {path.parent}")
with socket.socket() as probe:
    probe.bind((pc, int(port)))
PYTHON
fi
if [[ ! -d $base/klipper ]]; then
    checkout=$(mktemp -d "$base/source.XXXXXX")
    trap 'rm -rf -- "$checkout"' EXIT
    "$here/prepare-source.sh" "$checkout/klipper"
    mv "$checkout/klipper" "$base/klipper"
fi
reqs="$base/klipper/scripts/klippy-requirements.txt"
if ! cmp -s "$reqs" "$base/venv/.ad5m-requirements"; then
    python3 -m venv "$base/venv"
    "$base/venv/bin/pip" install -r "$reqs"
    cp "$reqs" "$base/venv/.ad5m-requirements"
fi
# The two services require different Jinja2 versions.
moonrev=71f9e677b81afcc6b99dd5002f595025c38edc7b
if [[ ! -f $base/moonraker-env/.ad5m-revision ]] || ! grep -Fxq "$moonrev" "$base/moonraker-env/.ad5m-revision"; then
    python3 -m venv "$base/moonraker-env"
    "$base/moonraker-env/bin/pip" install "moonraker @ git+https://github.com/Arksine/moonraker.git@$moonrev"
    printf '%s\n' "$moonrev" > "$base/moonraker-env/.ad5m-revision"
fi
if [[ ! -d $data ]]; then
    source_args=()
    if (( $# == 5 )); then source_args=(--source "$5"); fi
    python3 "$here/prepare-printer-config.py" "$printer" "$data" --host-ip "$pc" --port "$port" "${source_args[@]}"
fi
install -m 644 "$here/host/wait-for-bridge.py" "$base/"
units="$HOME/.config/systemd/user"
mkdir -p "$units"
install -m 644 "$here"/host/*.service "$units/"
systemctl --user daemon-reload
systemctl --user enable --now --no-block "ad5m-moonraker@$instance" "ad5m-klipper@$instance"
if ! loginctl --no-ask-password enable-linger "$(id -un)"; then
    echo "Unattended boot requires an administrator to enable lingering for $(id -un)." >&2
fi
echo "Moonraker: http://$pc:$port  Printer data: $data"
