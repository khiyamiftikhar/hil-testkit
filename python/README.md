# hil-testkit (Python)

pytest helpers for hardware-in-the-loop tests. See `../docs/workflow.md` for the method.

## Install

From a project's pinned requirements file, for example:

```
hil-testkit @ git+https://github.com/khiyamiftikhar/hil-testkit@v0.4.1#subdirectory=python
```

Installing it registers a pytest plugin; nothing needs importing to enable it.

## Use

Declare the project's boards in its `conftest.py`. Each name becomes a command-line option:

```python
import hil_testkit

def pytest_addoption(parser):
    hil_testkit.add_board_options(parser, ["gate", "home"])
```

```
pytest --gate COM7 --home COM5
```

In a test, the `hil` fixture gives the boards. A board whose option was not given makes the test skip.

```python
def test_boot(hil):
    gate = hil.board("gate")
    gate.reset()                                        # RTS pulse; searching starts after it
    gate.expect(r"App version:\s*(\S+)", timeout=5)     # fails with a clear message on timeout
```

`Board` methods:

| Method | What it does |
|---|---|
| `reset()` | Hard reset through RTS (DTR kept inactive, so the chip boots normally). Later `expect()` calls search only lines received after it. |
| `hold_reset(hold=True)` | Keep the chip in reset (RTS on) until `hold_reset(False)`, which boots it like `reset()`. The board is then off for the rest of the system: use it to test what happens when a device disappears. Needs a USB-UART bridge with the auto-reset circuit, not a native USB port. |
| `expect(pattern, timeout=…)` or `expect(pattern, deadline=…)` | Wait for a line matching the regular expression. Returns the match. Moves the search position past that line, so consecutive calls check order. Raises `ExpectTimeout` (a test failure) naming the pattern and the last line received. |
| `last_line` | The line the last `expect()` matched. `last_line.t` is when it arrived (`time.monotonic()`): use it to measure time between lines, not the time `expect()` returned. |
| `write(text)` | Send one line, for example a console command. |
| `mark(text)` | Write a marker into the log; later searches start after it. |
| `find_last(pattern)` | Last match anywhere in the run's log, without moving the search position. |
| `command(text, timeout=3)` | Send a console command; return the payload of its `T> <command> <payload>` reply. `T> ERR ...` raises `CommandError`. Only replies after the command count, and `expect()`'s search position is not moved, so log lines around the reply can still be expected. |
| `kv(text, timeout=3)` | Same, with the payload parsed from `key=value` pairs into a dict (whole numbers as ints). |
| `reset_at`, `reconnected_since(t)` | Time of the last reset; whether the port dropped and came back (native-USB boards do this when they reset). |

Boards stay open for the whole run. A board whose port drops (as native USB does during reset) is reopened automatically for up to 8 s.

## Run records

Each run writes `runs/<date>_<time>/` next to the project's `pytest.ini`:

- `<board>.log`: every line from that board, UTF-8, PC time (`HH:MM:SS.mmm`) on each line; lines sent to the board start with `>>`, kit notes with `---`, test markers with `===`.
- `summary.txt` and `summary.json`: result and counts, command line, project commit and uncommitted changes, each board's port, `App version`, target and ESP-IDF version as printed at boot, tool versions, and PASS / FAILED / ERROR / SKIPPED per test with the failure message.

A run is marked eligible as a recorded result only if every board reported an `App version` without `-dirty`.

Projects that do not declare boards get no run folder.

## Options

| Option | Default |
|---|---|
| `--<board> PORT` | not given: tests using that board are skipped |
| `--baud N` | 115200 |
| `--runs-dir DIR` | `runs/` next to `pytest.ini` |

## Testing the kit

No hardware needed: the tests use pyserial's `loop://` port, which echoes what is written.

```
pip install -e python
python -m pytest python/tests -p pytester
```
