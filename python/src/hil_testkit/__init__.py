"""hil-testkit: hardware-in-the-loop test helpers.

A project declares its board names in its conftest.py:

    import hil_testkit

    def pytest_addoption(parser):
        hil_testkit.add_board_options(parser, ["gate", "home"])

Tests then get boards from the ``hil`` fixture:

    def test_boot(hil):
        gate = hil.board("gate")      # skipped if --gate was not given
        gate.reset()
        gate.expect(r"App version:", timeout=5)
"""

from .board import Board, BoardError, CommandError, ExpectTimeout, parse_kv
from .plugin import add_board_options

__all__ = ["Board", "BoardError", "CommandError", "ExpectTimeout", "add_board_options", "parse_kv"]
__version__ = "0.4.0"
