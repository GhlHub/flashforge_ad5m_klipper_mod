# Move queue tests

These Linux tests use a Klipper MCU process connected to a private pseudo-terminal. Fake GPIO lets the process exercise timed outputs and steppers without connecting to a printer. The tests check 8- and 16-slot report batches, partial-batch queries, homing and shutdown cleanup, and host accounting for the first `queue_step`.

Run from the root of this branch with Git, GCC, GNU Make, and Python 3 with virtual environment support installed.

```sh
mod_source=$(pwd)
test_dir=$(mktemp -d)
klipper_source="$test_dir/klipper"

git clone https://github.com/xblax/klipper.git "$klipper_source"
git -C "$klipper_source" checkout --detach fc2aaae692b5f703420915390a3dcb8cd514c384
for patch in "$mod_source"/build_scripts/buildroot/package/klipper/000*.patch; do
    git -C "$klipper_source" apply "$patch"
done

cp "$mod_source/tests/move_queue/test_gpio.c" "$klipper_source/src/linux/gpio.c"
printf 'CONFIG_MACH_LINUX=y\n' > "$test_dir/linux.config"
make -C "$klipper_source" OUT=out-linux/ KCONFIG_CONFIG="$test_dir/linux.config" olddefconfig
make -C "$klipper_source" OUT=out-linux/ KCONFIG_CONFIG="$test_dir/linux.config"

# The Buildroot patches expect the host C helper to be built ahead of time.
(
    cd "$klipper_source/klippy/chelper" || exit
    gcc -O2 -Wall -shared -fPIC -flto -fwhole-program -fno-use-linker-plugin \
        -o c_helper.so ./*.c
)

python3 -m venv "$test_dir/venv"
"$test_dir/venv/bin/python" -m pip install -r "$klipper_source/scripts/klippy-requirements.txt"
"$test_dir/venv/bin/python" "$mod_source/tests/move_queue/check_native.py" "$klipper_source"
```
