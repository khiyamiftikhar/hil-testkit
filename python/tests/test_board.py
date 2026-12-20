"""Board tests without hardware: pyserial's loop:// port echoes what is written."""

import time

import pytest

from hil_testkit import Board, BoardError, ExpectTimeout


@pytest.fixture
def board(tmp_path):
    b = Board("dut", "loop://", 115200, tmp_path / "dut.log").open()
    yield b
    b.close()


def test_expect_finds_line(board):
    board.write("I (575) app_init: App version:      v1.2.0-3-gabc1234")
    m = board.expect(r"App version:\s*(\S+)", timeout=2)
    assert m.group(1) == "v1.2.0-3-gabc1234"


def test_expect_checks_order(board):
    board.write("first")
    board.write("second")
    board.expect("second", timeout=2)
    # "first" came before the last match, so it is no longer searched.
    with pytest.raises(ExpectTimeout):
        board.expect("first", timeout=0.3)


def test_timeout_message_names_pattern_and_last_line(board):
    board.write("something else")
    board.expect("something else", timeout=2)
    with pytest.raises(ExpectTimeout) as e:
        board.expect(r"never \d+", timeout=0.3)
    msg = str(e.value)
    assert "dut (loop://)" in msg and "never" in msg and "something else" in msg


def test_reset_and_mark_start_a_new_search(board):
    board.write("old line")
    time.sleep(0.2)
    board.reset()
    with pytest.raises(ExpectTimeout):
        board.expect("old line", timeout=0.3)
    board.write("old line")           # the same text again, after the reset
    board.expect("old line", timeout=2)
    assert board.reset_at is not None


def test_log_has_pc_time_and_no_ansi(board, tmp_path):
    board.write("\x1b[0;32mI (10) tag: green\x1b[0m")
    board.expect("green", timeout=2)
    board.close()
    text = (tmp_path / "dut.log").read_text(encoding="utf-8")
    assert "\x1b" not in text
    line = [l for l in text.splitlines() if l.endswith("I (10) tag: green")][0]
    hh, mm, rest = line.split(" ")[0].split(":")
    assert len(hh) == 2 and len(mm) == 2 and len(rest) == 6   # HH:MM:SS.mmm


def test_deadline_instead_of_timeout(board):
    board.write("late")
    board.expect("late", deadline=time.monotonic() + 2)


def test_find_last_does_not_move_cursor(board):
    board.write("App version: v1")
    board.write("App version: v2")
    board.expect("v2", timeout=2)
    assert board.find_last(r"App version:\s*(\S+)").group(1) == "v2"


def test_missing_port_is_a_board_error(tmp_path):
    b = Board("gate", "/dev/hil-testkit-no-such-port", 115200, tmp_path / "gate.log")
    with pytest.raises(BoardError) as e:
        b.open()
    assert "gate" in str(e.value) and "no-such-port" in str(e.value)


def test_parse_kv():
    from hil_testkit import parse_kv
    assert parse_kv("a=1 b=x peer1.rx_ok=42 neg=-3 junk") == {"a": 1, "b": "x", "peer1.rx_ok": 42, "neg": -3}


def test_command_returns_payload(board):
    # loop:// echoes: put the board's reply on the line, then send the command.
    board.write("hil> I (100) tag: a log line on the same port")
    board.write("T> stat peer1.rx_ok=12 underruns=0")
    assert board.kv("stat", timeout=2) == {"peer1.rx_ok": 12, "underruns": 0}


def test_command_error_reply(board):
    from hil_testkit import CommandError
    board.write("T> ERR in no input named 'tlak'")
    with pytest.raises(CommandError) as e:
        board.command("in tlak press", timeout=2)
    assert "no input named" in str(e.value)


def test_command_without_reply_times_out(board):
    with pytest.raises(ExpectTimeout) as e:
        board.command("ver", timeout=0.3)
    assert "T> " in str(e.value)
