"""One board on one serial port.

A Board owns its port for the whole run. A reader thread receives every line,
stamps it with the PC clock and writes it to the board's log file, so the log
is complete even for lines no test is waiting for.

Tests read the board with expect(): it searches the lines received since the
last match (or since the last reset) for a regular expression, and fails with a
clear message if none matches in time.
"""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import serial

_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

# How long the reader keeps trying to reopen a port that disappeared. Boards
# with a native USB port (for example ESP32-S3 USB-Serial-JTAG) drop off the
# bus while they reset, and come back as the same port a moment later.
_REOPEN_WINDOW_S = 8.0


class BoardError(Exception):
    """The board could not be used at all (port missing, busy, or lost)."""


class ExpectTimeout(AssertionError):
    """No received line matched within the timeout. Reported as a test failure."""


class CommandError(AssertionError):
    """The board replied ``T> ERR <command> <reason>``. Reported as a test failure."""


def parse_kv(text: str) -> dict:
    """Parse ``key=value key=value ...`` into a dict; whole numbers become ints."""
    out = {}
    for tok in text.split():
        if "=" not in tok:
            continue
        k, v = tok.split("=", 1)
        try:
            out[k] = int(v)
        except ValueError:
            out[k] = v
    return out


class Line:
    __slots__ = ("t", "wall", "text")

    def __init__(self, t: float, wall: str, text: str):
        self.t = t          # time.monotonic() when the line was complete
        self.wall = wall    # PC wall-clock time, HH:MM:SS.mmm
        self.text = text

    def __repr__(self) -> str:
        return f"{self.wall} {self.text}"


def _now_wall() -> str:
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


class Board:
    def __init__(self, name: str, port: str, baud: int, log_path: Path):
        self.name = name
        self.port = port
        self.baud = baud
        self.log_path = Path(log_path)

        self._ser: Optional[serial.Serial] = None
        self._log = None
        self._lines: List[Line] = []
        self._partial = b""
        self._cursor = 0
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.reset_at: Optional[float] = None   # monotonic time of the last reset()
        self.last_line: Optional[Line] = None   # the line the last expect() matched
        self.reconnects: List[float] = []       # monotonic times the port came back

    # ------------------------------------------------------------------ open / close

    def _open_serial(self) -> serial.Serial:
        ser = serial.serial_for_url(self.port, do_not_open=True)
        ser.baudrate = self.baud
        ser.timeout = 0.05
        # Opening a port can assert DTR and RTS, which on the usual ESP32
        # auto-reset circuit holds the chip in reset or in its bootloader.
        # Set both inactive before opening.
        ser.dtr = False
        ser.rts = False
        ser.open()
        return ser

    def open(self) -> "Board":
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = open(self.log_path, "a", encoding="utf-8", newline="\n")
        try:
            self._ser = self._open_serial()
        except serial.SerialException as e:
            self._log.close()
            msg = str(e)
            hint = ""
            low = msg.lower()
            if "access is denied" in low or "permission" in low or "busy" in low:
                hint = (" The port is in use by another program. Close idf.py monitor, "
                        "logger.py or any serial terminal on it, then run again.")
            elif "could not open" in low or "no such file" in low or "cannot find" in low:
                hint = " The port does not exist. Check the board is plugged in and the port name."
            raise BoardError(f"{self.name}: cannot open {self.port}: {msg}.{hint}") from e

        self._note(f"--- opened {self.port} at {self.baud} baud")
        self._thread = threading.Thread(target=self._reader, name=f"hil-{self.name}", daemon=True)
        self._thread.start()
        return self

    def close(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        with self._cond:
            if self._partial:
                self._add_line(self._partial)
                self._partial = b""
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass
        if self._log:
            self._note(f"--- closed {self.port}")
            self._log.close()
            self._log = None

    # ------------------------------------------------------------------ reader

    def _note(self, text: str) -> None:
        """A line written by the kit itself, not received from the board."""
        if self._log:
            self._log.write(f"{_now_wall()} {text}\n")
            self._log.flush()

    def _add_line(self, raw: bytes) -> None:
        text = _ANSI.sub("", raw.decode("utf-8", errors="replace")).rstrip("\r")
        line = Line(time.monotonic(), _now_wall(), text)
        self._lines.append(line)
        if self._log:
            self._log.write(f"{line.wall} {text}\n")
            self._log.flush()
        self._cond.notify_all()

    def _reader(self) -> None:
        while not self._stop.is_set():
            try:
                data = self._ser.read(4096)
            except (serial.SerialException, OSError) as e:
                if not self._reopen(e):
                    return
                continue
            if not data:
                continue
            with self._cond:
                buf = self._partial + data
                *complete, self._partial = buf.split(b"\n")
                for raw in complete:
                    self._add_line(raw)

    def _reopen(self, err: Exception) -> bool:
        self._note(f"--- port lost ({err}); trying to reopen")
        try:
            self._ser.close()
        except Exception:
            pass
        end = time.monotonic() + _REOPEN_WINDOW_S
        while not self._stop.is_set() and time.monotonic() < end:
            time.sleep(0.1)
            try:
                self._ser = self._open_serial()
            except serial.SerialException:
                continue
            with self._cond:
                self.reconnects.append(time.monotonic())
                self._cond.notify_all()
            self._note(f"--- port {self.port} reopened")
            return True
        self._note(f"--- port {self.port} did not come back within {_REOPEN_WINDOW_S:.0f} s")
        return False

    # ------------------------------------------------------------------ actions

    def write(self, text: str) -> None:
        """Send one line to the board (for example a console command)."""
        self._note(f">> {_ANSI.sub('', text)}")
        self._ser.write((text + "\n").encode("utf-8"))
        self._ser.flush()

    def reset(self) -> None:
        """Hard-reset the chip through the USB serial adapter's RTS line.

        On the usual ESP32 auto-reset circuit RTS drives EN (reset) and DTR
        drives IO0 (boot mode). DTR stays inactive so the chip boots normally.
        """
        with self._cond:
            self._cursor = len(self._lines)
        self._note("--- reset (RTS pulse)")
        self.reset_at = time.monotonic()
        try:
            self._ser.dtr = False
            self._ser.rts = True
            self._ser.dtr = self._ser.dtr    # Windows: makes the RTS change take effect
            time.sleep(0.1)
            self._ser.rts = False
            self._ser.dtr = self._ser.dtr
        except (serial.SerialException, OSError):
            # A native-USB board can drop off the bus as it resets; the reader
            # reopens the port.
            pass

    def hold_reset(self, hold: bool = True) -> None:
        """Hold the chip in reset (``hold=True``) until ``hold_reset(False)``.

        Keeps RTS asserted (EN low on the usual auto-reset circuit), so the
        board is off as far as the rest of the system can tell: no Wi-Fi, no
        traffic. Releasing it boots the board, like reset(): later expect()
        calls search only lines from the new boot. Works through a USB-UART
        bridge with the auto-reset circuit, not through a chip's native USB
        port (that port disappears while the chip is in reset).
        """
        self._note("--- held in reset (RTS on)" if hold else "--- released from reset (RTS off)")
        if not hold:
            with self._cond:
                self._cursor = len(self._lines)
            self.reset_at = time.monotonic()
        try:
            self._ser.dtr = False
            self._ser.rts = bool(hold)
            self._ser.dtr = self._ser.dtr    # Windows: makes the RTS change take effect
        except (serial.SerialException, OSError):
            pass

    def mark(self, text: str) -> None:
        """Write a marker into the log and search only after it from now on."""
        with self._cond:
            self._cursor = len(self._lines)
        self._note(f"=== {text}")

    # ------------------------------------------------------------------ reading

    def expect(self, pattern: str, timeout: Optional[float] = None,
               deadline: Optional[float] = None) -> "re.Match[str]":
        """Wait for a line matching ``pattern`` (a regular expression).

        Searches the lines received since the last match, mark() or reset().
        Give either ``timeout`` (seconds from now) or ``deadline`` (a
        time.monotonic() value). On success the search position moves past the
        matching line, so a sequence of expect() calls checks order.

        ``last_line`` is set to the matched line: ``last_line.t`` is when it
        arrived (time.monotonic()), which is the time to use for measuring
        gaps between lines. The time expect() returns can be much later, when
        the line arrived before expect() was called.
        """
        if deadline is None:
            deadline = time.monotonic() + (10.0 if timeout is None else timeout)
        rx = re.compile(pattern)
        with self._cond:
            while True:
                for i in range(self._cursor, len(self._lines)):
                    m = rx.search(self._lines[i].text)
                    if m:
                        self._cursor = i + 1
                        self.last_line = self._lines[i]
                        return m
                self._cursor = len(self._lines)
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(timeout=min(left, 0.2))
            last = self._lines[-1] if self._lines else None
        waited = "the deadline" if timeout is None else f"{timeout:g} s"
        last_txt = f" Last line received: {last.wall} {last.text!r}." if last else " Nothing was received."
        raise ExpectTimeout(f"{self.name} ({self.port}): no line matching {pattern!r} within {waited}.{last_txt}")

    def command(self, text: str, timeout: float = 3.0) -> str:
        """Send a console command and return its reply payload.

        Waits for the hil_console reply line ``T> <command> <payload>`` and
        returns ``<payload>``. A reply ``T> ERR <command> <reason>`` raises
        CommandError; no reply in time raises ExpectTimeout (is the console
        enabled in this build?).

        Does not move expect()'s search position: log lines that arrive
        around the reply can still be expected afterwards.
        """
        name = text.split()[0]
        rx = re.compile(rf"T> (ERR )?{re.escape(name)}(?:\s+(.*))?$")
        with self._cond:
            start = len(self._lines)
        self.write(text)
        deadline = time.monotonic() + timeout
        m = None
        with self._cond:
            i = start
            while m is None:
                while i < len(self._lines) and m is None:
                    m = rx.search(self._lines[i].text)
                    i += 1
                if m is not None:
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self._cond.wait(timeout=min(left, 0.2))
        if m is None:
            raise ExpectTimeout(
                f"{self.name} ({self.port}): no reply to {text!r} within {timeout:g} s. "
                f"Is the test console in this build? Check the board's App version.")
        payload = (m.group(2) or "").strip()
        if m.group(1):
            raise CommandError(f"{self.name}: command {text!r} failed: {payload}")
        return payload

    def kv(self, text: str, timeout: float = 3.0) -> dict:
        """Send a console command whose reply is ``key=value`` pairs; return them as a dict."""
        return parse_kv(self.command(text, timeout=timeout))

    def reconnected_since(self, t: float) -> bool:
        with self._cond:
            return any(r >= t for r in self.reconnects)

    @property
    def lines(self) -> List[Line]:
        with self._cond:
            return list(self._lines)

    def find_last(self, pattern: str) -> Optional["re.Match[str]"]:
        """Last match of ``pattern`` anywhere in this run's log (not moving the cursor)."""
        rx = re.compile(pattern)
        for line in reversed(self.lines):
            m = rx.search(line.text)
            if m:
                return m
        return None
