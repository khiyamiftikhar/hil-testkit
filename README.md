# hil-testkit

Hardware-in-the-loop testing for embedded projects: a PC resets the boards, drives their inputs over the serial port, waits for expected output, and records every run. The goal is a full regression in minutes, run after every development step.

- **[docs/workflow.md](docs/workflow.md)**: the method and its rules. Start here.
- **`python/`** (planned): pytest helpers: board ports as command-line options, reset, expect-with-timeout, run records.
- **`esp-idf/components/test_console/`** (planned): development-only serial console with `ver`, `stat` and input override, for ESP-IDF projects.

The Python package and the firmware component are written here, step by step, alongside their first user (doorcom). Nothing goes in that a real project did not need.
