"""Plugin tests: board options, skipping, failures and the run record."""

import json

pytest_plugins = ["pytester"]

CONFTEST = """
import hil_testkit

def pytest_addoption(parser):
    hil_testkit.add_board_options(parser, ["gate", "home"])
"""

TESTS = """
def test_gate_echo(hil):
    gate = hil.board("gate")
    gate.write("I (575) app_init: App version:      v0.3.0-2-g1234abc")
    gate.write("I (580) app_init: ESP-IDF:          v6.0.3")
    gate.expect("App version", timeout=2)

def test_home_echo(hil):
    home = hil.board("home")
    home.write("hello")
    home.expect("hello", timeout=2)
"""


def _run_dir(pytester):
    runs = list((pytester.path / "runs").iterdir())
    assert len(runs) == 1
    return runs[0]


def test_board_not_given_is_skipped_and_run_recorded(pytester):
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile(TESTS)
    pytester.makeini("[pytest]\n")
    res = pytester.runpytest("--gate", "loop://")
    res.assert_outcomes(passed=1, skipped=1)

    run = _run_dir(pytester)
    assert (run / "gate.log").exists()
    assert not (run / "home.log").exists()
    summary = json.loads((run / "summary.json").read_text())
    assert summary["result"] == "PASS"
    assert summary["boards"]["gate"]["app_version"] == "v0.3.0-2-g1234abc"
    assert summary["boards"]["gate"]["dirty"] is False
    assert summary["boards"]["gate"]["esp_idf"] == "v6.0.3"
    assert summary["recorded_result_eligible"] is True
    outcomes = {k.split("::")[-1]: v["outcome"] for k, v in summary["tests"].items()}
    assert outcomes == {"test_gate_echo": "PASSED", "test_home_echo": "SKIPPED"}
    text = (run / "summary.txt").read_text()
    assert "Result: PASS" in text and "test_home_echo" in text
    assert "=== test" in (run / "gate.log").read_text()


def test_missing_port_fails_with_clear_message(pytester):
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile(TESTS)
    pytester.makeini("[pytest]\n")
    res = pytester.runpytest("--gate", "/dev/hil-testkit-no-such-port", "--home", "loop://")
    res.assert_outcomes(passed=1, failed=1)
    res.stdout.fnmatch_lines(["*gate: cannot open /dev/hil-testkit-no-such-port*"])
    summary = json.loads((_run_dir(pytester) / "summary.json").read_text())
    assert summary["result"] == "FAIL"


def test_dirty_build_is_not_recorded_result(pytester):
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile("""
def test_dirty(hil):
    g = hil.board("gate")
    g.write("App version:      v0.3.0-dirty")
    g.expect("dirty", timeout=2)
""")
    pytester.makeini("[pytest]\n")
    pytester.runpytest("--gate", "loop://").assert_outcomes(passed=1)
    summary = json.loads((_run_dir(pytester) / "summary.json").read_text())
    assert summary["boards"]["gate"]["dirty"] is True
    assert summary["recorded_result_eligible"] is False
