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

# Run the console for real on the host (ESP-IDF's linux target): type ver and
# stat, check the replies. Catches start-up failures that a build cannot.
echo; echo "=== linux: run and talk to the console"
rm -f sdkconfig
idf.py --preview -B build_linux -D SDKCONFIG=build_linux/sdkconfig -D SDKCONFIG_DEFAULTS="sdkconfig.defaults" \
    set-target linux build > build_linux.log 2>&1 || { tail -60 build_linux.log; exit 1; }
( sleep 2; printf 'ver\n'; sleep 1; printf 'stat\n'; sleep 1; printf 'in list\n'; sleep 1
  printf 'in btn press\n'; sleep 1; printf 'out\n'; sleep 1; printf 'in btn off\n'; sleep 1; printf 'out\n'; sleep 1
  printf 'in nosuch press\n'; sleep 1 ) \
    | timeout 18 ./build_linux/console_demo.elf > linux_run.log 2>&1 || true
cat linux_run.log | tr -d '\r' | sed 's/\x1b\[[0-9;]*m//g' | grep -E 'T> |hil_console|demo: btn|panic|abort' || true
grep -q 'T> ver app=.* role=demo' linux_run.log || { echo "FAIL: no ver reply"; exit 1; }
grep -q 'T> stat ticks=[0-9]* uptime_ticks=[0-9]*' linux_run.log || { echo "FAIL: no stat reply"; exit 1; }
grep -q 'T> in list btn=off' linux_run.log || { echo "FAIL: no in list reply"; exit 1; }
grep -q 'T> in btn press' linux_run.log || { echo "FAIL: no in press reply"; exit 1; }
grep -q 'demo: btn pressed' linux_run.log || { echo "FAIL: override did not press the input"; exit 1; }
grep -q 'demo: btn released' linux_run.log || { echo "FAIL: in off did not return to the real level"; exit 1; }
grep -q 'T> out led=1' linux_run.log || { echo "FAIL: out did not show the LED on while pressed"; exit 1; }
grep -q 'T> out led=0' linux_run.log || { echo "FAIL: out did not show the LED off after release"; exit 1; }
grep -q "T> ERR in no input named 'nosuch'" linux_run.log || { echo "FAIL: no ERR for an unknown input"; exit 1; }
echo "console answered ver, stat, in and out; the override pressed and released the input, out followed the LED"
echo; echo "=== all builds passed"
