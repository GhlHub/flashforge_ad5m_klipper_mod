#!/bin/sh
# Run inside the printer's Klipper Mod chroot.
set -eu

usage() {
    echo "Usage: $0 flash | run PRINTER_IP RYZEN_IP [--reset-mcus] | restore" >&2
    exit 2
}

action=${1:-}
case "$action" in
    flash|restore) [ "$#" -eq 1 ] || usage ;;
    run)
        case "$#" in
            3) ;;
            4) [ "$4" = "--reset-mcus" ] || usage ;;
            *) usage ;;
        esac
        [ -n "$2" ] && [ -n "$3" ] || usage
        ;;
    *) usage ;;
esac
shift

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
command -v start-stop-daemon >/dev/null
exec 9>/run/ad5m-bridge.lock
if ! flock -n 9; then
    echo "Another external Klipper bench command owns the MCU ports." >&2
    exit 1
fi
if start-stop-daemon -K -t -p /run/klipper.pid >/dev/null 2>&1; then
    echo "Stop the installed Klippy service before using the MCU ports." >&2
    exit 1
fi

case "$action" in
    flash)
        # The wrapper holds the lock. Keep it out of vendor flasher children.
        AD5M_KLIPPER_DIR="$here" "$here/update-mcus.sh" update 9>&-
        /etc/init.d/S55mcu_boot start 9>&-
        ;;
    run)
        AD5M_KLIPPER_DIR="$here" "$here/update-mcus.sh" check_update 9>&-
        printer_ip=$1
        ryzen_ip=$2
        shift 2
        exec /usr/bin/python3 "$here/klippy/ad5m_bridge.py" \
            --bind "$printer_ip" --host "$ryzen_ip" \
            --uart /dev/ttyS5 7120 --uart /dev/ttyS1 7121 --home-port 7122 "$@"
        ;;
    restore)
        unset AD5M_KLIPPER_DIR
        "$here/update-mcus.sh" update 9>&-
        /etc/init.d/S55mcu_boot start 9>&-
        /etc/init.d/S60klipper start 9>&-
        ;;
esac
