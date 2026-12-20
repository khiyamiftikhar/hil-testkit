#!/usr/bin/env bash
# Builds esp-idf/examples/console_demo for each console port, and checks that
# the release option switches the console off. Runs in the ESP-IDF Docker image.
set -euo pipefail
. "$IDF_PATH/export.sh" >/dev/null
git config --global --add safe.directory '*'
cd "$(dirname "$0")/../examples/console_demo"

build() {   # name target defaults
    echo; echo "=== $1"
    rm -f sdkconfig
    idf.py -B "build_$1" -D SDKCONFIG="build_$1/sdkconfig" -D SDKCONFIG_DEFAULTS="$3" set-target "$2" build \
        > "build_$1.log" 2>&1 || { tail -60 "build_$1.log"; exit 1; }
    echo "built"
}

build uart_esp32            esp32   "sdkconfig.defaults"
grep -q '^CONFIG_HIL_CONSOLE_ENABLE=y' build_uart_esp32/sdkconfig
build usb_serial_jtag_s3    esp32s3 "sdkconfig.defaults;sdkconfig.defaults.usb_serial_jtag"
grep -q '^CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y' build_usb_serial_jtag_s3/sdkconfig
grep -q '^CONFIG_HIL_CONSOLE_ENABLE=y' build_usb_serial_jtag_s3/sdkconfig
build release_esp32         esp32   "sdkconfig.defaults;sdkconfig.defaults.release"
if grep -q '^CONFIG_HIL_CONSOLE_ENABLE=y' build_release_esp32/sdkconfig; then
    echo "FAIL: the console is enabled in a release build"; exit 1
fi
echo "release build: console off, as required"
echo; echo "=== all builds passed"
