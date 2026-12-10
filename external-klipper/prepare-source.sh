#!/bin/sh
set -eu

if [ "$#" -ne 1 ]; then
    echo "Usage: $0 NEW_KLIPPER_DIRECTORY" >&2
    exit 2
fi

here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
target=$1
if [ -e "$target" ] || [ -L "$target" ]; then
    echo "Choose a new checkout path. Already exists: $target" >&2
    exit 2
fi

revision=$(cat "$here/revision")
git init -q "$target"
git -C "$target" remote add origin https://github.com/Klipper3d/klipper.git
git -C "$target" fetch --depth=32 origin "$revision" \
    refs/tags/v0.14.0:refs/tags/v0.14.0
git -C "$target" checkout --detach "$revision"
git -C "$target" -c user.name='AD5M Klipper build' \
    -c user.email='ad5m-build@localhost' am "$here"/patches/*.patch
