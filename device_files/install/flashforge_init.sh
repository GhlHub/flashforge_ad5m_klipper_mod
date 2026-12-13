#!/bin/sh
set -ex

# workdir contains our update files
cd "$(dirname "$0")"
WORK_DIR="$(pwd)"
MACHINE=$1
PID=$2
MOD_INIT_FILE="/etc/init.d/S00klipper_mod"
NEW_INIT_FILE="/etc/.S00klipper_mod.new"
MOD_INIT_FILE_OLD="/etc/init.d/S90klipper_mod"
MOD_DIR="/data/.klipper_mod"
CHROOT_DIR="${MOD_DIR}/chroot"
PREVIOUS_DIR="${MOD_DIR}/chroot.previous"
STAGING_DIR=""

# error handling
error_handler() {
  if [ -n "$STAGING_DIR" ] &&
     awk -v stage="$STAGING_DIR/" 'index($2, stage) == 1 { found = 1 }
                                  END { exit found }' /proc/mounts; then
    rm -rf "$STAGING_DIR" || true
  fi
  rm -f "$NEW_INIT_FILE" || true
  xzcat "$WORK_DIR/img/install_fail_error.img.xz" > /dev/fb0 || true
  sync
  # always exit without error, to prevent immediate boot of flashforge software
  exit 0
}
trap '[ $? -eq 0 ] && exit 0 || error_handler' EXIT

extract_chroot() {
    # Check both processes on stock shells that do not support pipefail.
    fifo="$STAGING_DIR/archive.pipe"
    mkfifo "$fifo"
    xz -dc "$WORK_DIR/chroot.tar.xz" > "$fifo" &
    decoder=$!
    result=0
    tar -xf - -C "$STAGING_DIR/root" < "$fifo" || result=1
    wait "$decoder" || result=1
    rm -f "$fifo"
    return "$result"
}

do_setup()
{
    # safety check, only install on supported printer
    if ([ "$MACHINE" != "Adventurer5M" ] && [ "$MACHINE" != "Adventurer5MPro" ]) || \
       ([ "$PID" != "0023" ] && [ "$PID" != "0024" ]) || \
        [ "$(uname -m)" != "armv7l" ]
     then
        echo "Update file does not match machine type."
        xzcat $WORK_DIR/img/install_fail_vers.img.xz > /dev/fb0
        exit 0
    fi

    # Install only on supported stock firmware versions.
    FF_VERSION="$(cat /root/version)"
    if ! printf '%s\n' "$FF_VERSION" | awk -F. '
        NR == 1 && /^[0-9]+\.[0-9]+\.[0-9]+$/ {
            valid = ($1 > 2 || ($1 == 2 && ($2 > 4 || ($2 == 4 && $3 >= 5))))
        }
        END { exit !(NR == 1 && valid) }'
    then
        echo "Printer software version not supported."
        xzcat $WORK_DIR/img/install_fail_vers.img.xz > /dev/fb0
        exit 0
    fi

    # update start image
    xzcat $WORK_DIR/img/install_start.img.xz > /dev/fb0

    # check free space, we require 512MB before installation for safety reasons
    FREE_SPACE=$(df -Pk /data | awk 'END {print $4}')
    MIN_SPACE=524288
    case "$FREE_SPACE" in
        ''|*[!0-9]*) return 1 ;;
    esac
    if [ "$FREE_SPACE" -lt "$MIN_SPACE" ]
    then
        echo "Not enough free space on data partition. 512MB required!";
        xzcat $WORK_DIR/img/install_fail_mem.img.xz > /dev/fb0
        exit 0
    fi

    # calculate checksums to be printed in the log
    if ls /mnt/Adventurer5M*; then
      md5sum /mnt/Adventurer5M*
    fi
    md5sum $WORK_DIR/chroot.tar.xz

    # Stage the rootfs and initialize it while the old system is still in place.
    mkdir -p "$MOD_DIR"
    STAGING_DIR=$(mktemp -d "$MOD_DIR/install.XXXXXX")
    staging_root="$STAGING_DIR/root"
    mkdir "$staging_root"
    extract_chroot
    test -x "$staging_root/etc/init/S00klipper_mod"
    test -s "$staging_root/opt/klipper/firmware/mainboard.bin"
    test -s "$staging_root/opt/klipper/firmware/eboard.hex"
    if [ -e "$PREVIOUS_DIR" ]; then
        # External upgrades keep older recovery copies and save this installation separately.
        if [ ! -f "$staging_root/etc/ad5m-mode" ] || [ ! -d "$CHROOT_DIR" ]; then
            echo "An earlier installation left a rollback copy at $PREVIOUS_DIR."
            return 1
        fi
        backup_dir=$(mktemp -d "$MOD_DIR/rollback.XXXXXX")
        PREVIOUS_DIR="$backup_dir/chroot"
        echo "Saving current installation to $PREVIOUS_DIR"
    fi
    "$staging_root/etc/init/S00klipper_mod" setup "$staging_root"
    cp "$staging_root/etc/init/S00klipper_mod" "$NEW_INIT_FILE"
    sync

    if [ -d "$CHROOT_DIR" ]; then
        mv "$CHROOT_DIR" "$PREVIOUS_DIR"
    fi
    if ! mv "$staging_root" "$CHROOT_DIR"; then
        if [ -d "$PREVIOUS_DIR" ]; then
            mv "$PREVIOUS_DIR" "$CHROOT_DIR"
        fi
        return 1
    fi
    if ! mv -f "$NEW_INIT_FILE" "$MOD_INIT_FILE"; then
        mv "$CHROOT_DIR" "$staging_root"
        if [ -d "$PREVIOUS_DIR" ]; then
            mv "$PREVIOUS_DIR" "$CHROOT_DIR"
        fi
        return 1
    fi
    rm -f "$MOD_INIT_FILE_OLD"
    rmdir "$STAGING_DIR"
    sync

    # update end image
    # --------------------------------
    xzcat $WORK_DIR/img/install_ok.img.xz > /dev/fb0
}

# write log (if mount point is found)
if grep "^/dev/sd[ab12]* /mnt " /proc/mounts; then
  do_setup &> /mnt/klipper_mod_install.log
  sync
else
  do_setup
fi

exit 0
