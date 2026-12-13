#!/bin/sh
# This script is called once during install after initial
# setup of the chroot (executed within the chroot)
set -ex
export PATH=/sbin:/bin:/usr/sbin:/usr/bin

# prepare swap
fallocate -l 128M /mnt/swap
mkswap /mnt/swap
chmod 0600 /mnt/swap

##############################
# static data setup
##############################

static_dir="/mnt/data/.klipper_mod/static"
mkdir -p $static_dir

setup_static_data()
{
  # initial static data is initialized from the chroot
  if [ ! -e "$static_dir$1" ] && [ ! -L "$static_dir$1" ]; then
    if [ ! -e "$1" ] && [ ! -L "$1" ]; then
      return 0
    fi
    mkdir -p "$static_dir$(dirname "$1")"
    mv "$1" "$static_dir$1"
  fi

  # symlink the target to the static data dir
  rm -rf "$1"
  ln -s "$static_dir$1" "$1"
}

# keep essential network settings
setup_static_data /etc/hostname
setup_static_data /var/lib/iwd
setup_static_data /etc/network/interfaces
setup_static_data /etc/wpa_supplicant.conf

# keep dropbear keys (that is a symlink to /var/run/dropbear originally)
rm -f /etc/dropbear
mkdir -p /etc/dropbear
setup_static_data /etc/dropbear
# keep /root/.ssh
mkdir -p /root/.ssh
chmod 700 /root/.ssh
setup_static_data /root/.ssh

# keep moonraker database
mkdir -p /root/printer_data/database
setup_static_data /root/printer_data/database
# keep gcode files
mkdir -p /root/printer_data/gcodes
setup_static_data /root/printer_data/gcodes

##############################
# Preserve this printer's calibrated standalone profile on external-image upgrades.
previous_config=/mnt/data/.klipper_mod/chroot/root/printer_data/config
if [ -f /etc/ad5m-mode ] && [ -d "$previous_config" ]; then
    cp -a "$previous_config/." /root/printer_data/config/
fi

# user provided overlay
##############################

# install usb flash drive is mounted to /media if available
if [ -d /media/klipper_mod/ ]; then
    # copy everything into the chroot
    rsync -rltvK /media/klipper_mod/ /
fi

# MCU firmware is updated during the first boot of the installed rootfs.
exit 0
