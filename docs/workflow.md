# The hil-testkit workflow

How to develop and test embedded firmware so that a full regression costs minutes, not days. This document is project-independent. Each project adds its own tests and console commands on top of it.

Status: method written. The Python package and the firmware component are written in this repo step by step, alongside their first user (doorcom v0.3.1). Nothing goes into the kit that a real project did not need.

## 1. The idea

Most of the cost of testing embedded firmware by hand is in work a PC can do:

| Manual work | Replaced by |
|---|---|
| Pressing buttons | A console command on the serial port that forces the logical input |
| Watching a log and deciding whether it worked | A script that waits for an expected line with a timeout |
| Lining up two boards' logs by time | One script that reads all boards and orders checks by its own waits |
| Reading a counter from a periodic log line | A console command that prints all counters on demand |
| Copying and uploading logs | A run folder saved automatically, committed when it needs review |
| Remembering how a test is run | One command per test, written in the step that added it |
| Checking logic that needs no hardware on the board | Host tests on the PC and in CI |

When regression costs a few minutes, it runs after every step, and a break is found in the step that caused it.

## 2. Two layers

| Layer | Lives in | Contains |
|---|---|---|
| The kit | this repo | This method; a Python package (board ports, reset, expect, run records); a firmware component (development console, input override) |
| The project's suite | the project's repo | The project's tests, its console commands, its manual checklist |

A project depends on the kit like any other dependency. Nothing project-specific goes into the kit.

## 3. Development steps

Every step is one patch and one commit, small enough to finish in one sitting, and is written with three parts:

- **Do:** the one command to run.
- **See:** what appears on screen when the step works.
- **Why:** what the step changes or teaches.

A step that adds behaviour adds the test that proves it, in the same commit. The full suite runs after every step, not only at the end of a version.

## 4. What a passing test must prove

Automation verifies required behaviour; it does not redefine it. The project's own test plan stays the authority on what each test means. A test that only checks "the expected log line appeared" is not enough when the behaviour is more than that line.

Every test states, in its docstring:

1. **Initial state:** what must be true before the action.
2. **Action:** what the test does (reset, console command, packet sent).
3. **Expected change:** the state transition the behaviour requires.
4. **Evidence:** the log lines and counter values that show the change.
5. **Failure condition:** what counts as FAIL, including timeouts.

Counter checks are exact deltas, read before and after the action. Every counter the test names has an expected change (often 0), not "one of them went up". Counters that can move for reasons outside the test are recorded in the summary but not judged, unless the test is about them.

## 5. Rules

1. **Ports on the command line.** Ports change between sessions and PCs, so they are never stored. Each project declares its board names, and the kit turns each into an option: a project with boards `gate` and `home` runs `pytest --gate COM7 --home COM5`.
2. **A test needs only the boards it names.** Single-board tests run with only that board's option. A test whose board is not given is skipped, and reported as skipped.
3. **One owner per port.** Nothing else may hold a port during a run (serial monitor, loggers). The kit reports a busy port clearly.
4. **Flashing stays separate.** The project flashes with its usual tool. Tests check which build is on each board from its boot output and record it.
5. **Build identity.** The firmware prints a build identity at boot that changes with every commit and marks uncommitted changes. For ESP-IDF, leave `PROJECT_VER` unset: the app version then comes from `git describe` (for example `v1.2.0-3-g1a2b3c4-dirty`) and is printed as `App version:`. A run counts as a recorded result only if every board reports a clean build. Runs on dirty builds are fine during development and are marked `dirty` in their summary. Known gap: `git describe --dirty` only sees changes to files git already tracks. A build that used a new, not yet committed file (for example a new `sdkconfig.defaults` file) still reports as clean. Commit new files before building a board for a recorded result.
6. **Test facilities exist only in development builds.** The console and input overrides are behind one Kconfig option that depends on the project's release option being off, so a release image cannot contain them.
7. **Test facilities follow the project's architecture.** A console command calls the same public interfaces the rest of the firmware is allowed to use. It does not reach around an ownership boundary because it is "only for tests".
8. **Manual checks are listed, not hidden.** Anything a script cannot judge (sound, light, physical wiring, a phone app) goes on the project's manual checklist, run once per version. A test with a manual prerequisite says so and is reported as partly manual.

## 6. Run records

Every run writes `runs/<date>_<time>/` in the project's test folder (gitignored; commit a run on purpose when it needs review or is a recorded result):

- each board's full log, UTF-8, with the PC time on every line;
- each board's build identity and target, and whether it is dirty;
- the project commit, and whether the working tree had uncommitted changes;
- tool versions: toolchain (for example ESP-IDF), Python, pytest and plugins;
- the port given for each board;
- PASS, FAIL or SKIPPED per test, with the failing check's message.

## 7. Reset and liveness are different tests

- **Reset smoke test:** reset the board, then expect the boot banner (which proves the reset happened), the build identity, the project's identity line, and its first periodic "alive" line, each within a timeout.
- **Liveness check:** no reset; wait for the next periodic "alive" line. Used only for a board that cannot be reset from the PC. It is reported under its own name and never counts as a reset test, because the boot lines have already passed and nothing proves the board rebooted.

## 8. The development console

A serial console in development builds, so the PC can ask for state and drive inputs. For ESP-IDF it is the kit's `hil_console` component (`esp-idf/components/hil_console`), built on `esp_console`. It runs on whichever port ESP-IDF uses for its console: UART, USB-Serial-JTAG or USB-CDC.

- **Reply format.** One line per reply: `T> <command> <payload>`, or `T> ERR <command> <reason>` when a command fails. The `T> ` prefix lets a test pick replies out from log lines on the same port, and a failing command fails the test on its reply, not on a timeout.
- **Base commands from the kit:**
  - `ver`: `T> ver app=<app version> idf=<IDF version> target=<chip>` plus fields the project adds (for example role, node id, IP address).
  - `stat`: all counters on one line as `key=value` pairs. The project registers providers; per-instance counters use a dotted prefix (for example `peer2.rx_ok=41`). A line that does not fit ends with `truncated=1`.
  - `in <name> <press|release|off>`: the input override below. Replies `T> in <name> <mode>`; `in list` replies `T> in list <name>=<mode> ...`.
  - `out`: the last level the firmware drove on each registered output (`T> out <name>=<0|1> ...`), for checking LED and other output logic. The project registers outputs with `hil_output_register(name, id)` and calls `hil_output_set(id, on)` wherever it drives one. It shows what the firmware decided, not whether the LED physically lights.
- **Project commands** are registered with `esp_console_cmd_register()` after `hil_console_start()`, and reply with `hil_reply()` / `hil_reply_err()`.
- **Development builds only.** The component's option `HIL_CONSOLE_ENABLE` depends on `!HIL_RELEASE_BUILD`; the project's release option selects `HIL_RELEASE_BUILD` (for example `config MY_RELEASE_IMAGE ... select HIL_RELEASE_BUILD`), so the two cannot be on together. Without the option, the component's functions are no-ops and the project needs no `#if`.
- **On the PC:** `board.command("stat")` returns the payload, `board.kv("stat")` returns it as a dict, and an `ERR` reply raises `CommandError`.

## 9. Input override

Lets the PC press buttons (or drive any digital input) without bypassing the firmware's own input handling.

- The kit knows nothing about what an input does. At startup the project registers each input with a name of its choosing and how to read it (for example a GPIO number and its active level). The kit only keeps a table of names, modes and read functions.
- The project's input code reads one **effective level** per input through the kit's hook instead of reading the pin directly. For ESP-IDF: `hil_input_register("talk", TALK_GPIO)` once, then wherever the pin is read, `active = hil_input_apply(TALK_GPIO, active)`.
- Each input is in one of three modes:
  - `off` (the default at boot): effective level = the real pin.
  - `press`: effective level = active, whatever the pin says.
  - `release`: effective level = inactive, whatever the pin says.
- Everything after the effective level (debounce, hold timing, state machines) is unchanged, so a forced press exercises the same code as a real one.
- A test always returns its inputs to `off` when it ends, pass or fail.
- Without the development option, the hook compiles to a direct pin read: no override exists.

What it does not test: the physical input, its wiring, and its pull-up or pull-down. Those stay on the manual checklist, or move to a helper board later.

## 10. Host tests and CI

Logic that needs no hardware (parsers, state machines, protocol framing, replay windows) is built and tested on the PC, and in CI on every push. CI starts as feedback: a check on each commit. Making it a required check before merging is a later, separate decision.

## 11. Adopting the kit in a project

The order that gives the earliest real result and builds each piece on a working one:

1. Install the kit's Python package with pinned versions; declare the project's board names.
2. Reset smoke test on one board, with no firmware change.
3. All boards in one test, with the project's basic "they talk to each other" check.
4. Run records.
5. Host tests in CI.
6. Development console: `ver` and `stat`.
7. Input override and the first test with no hands.
8. Convert the project's remaining tests one per commit, each with the five-part contract.
9. Full regression in one command, plus the manual checklist.

## 12. Out of scope (for now)

- Automated flashing, and self-hosted CI runners with boards attached.
- A helper board that drives input pins and reads output pins electrically.
- Judging audio, light or other physical output automatically.
- Support for toolchains other than ESP-IDF in the firmware component, until a project needs one. The method and the Python package are not tied to ESP-IDF.
