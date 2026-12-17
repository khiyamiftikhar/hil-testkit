"""pytest plugin: board options, the ``hil`` fixture and run records.

Loaded automatically when hil-testkit is installed. A project declares its
boards with add_board_options() in its conftest.py; each name becomes an
option (``--gate COM7``). A test that asks for a board whose option was not
given is skipped.

Every run writes ``runs/<date>_<time>/`` next to the project's pytest.ini:
one log per board (PC time on every line), summary.txt and summary.json.
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List

import pytest

from .board import Board, BoardError

_DECLARED: List[str] = []


def add_board_options(parser, names) -> None:
    """Declare the project's board names. Call from the project's pytest_addoption."""
    group = parser.getgroup("hil", "hil-testkit boards")
    for name in names:
        if name not in _DECLARED:
            _DECLARED.append(name)
        try:
            group.addoption(f"--{name}", dest=f"hil_port_{name}", default=None, metavar="PORT",
                        help=f"serial port of the '{name}' board (for example COM7 or /dev/ttyUSB0)")
        except ValueError:
            pass    # already added to this parser


def pytest_addoption(parser):
    group = parser.getgroup("hil", "hil-testkit boards")
    group.addoption("--baud", dest="hil_baud", type=int, default=115200,
                    help="serial baud rate for all boards (default 115200)")
    group.addoption("--runs-dir", dest="hil_runs_dir", default=None,
                    help="where run folders are written (default: runs/ next to pytest.ini)")


# ---------------------------------------------------------------------- run folder

def pytest_configure(config):
    base = config.getoption("hil_runs_dir") or os.path.join(str(config.rootpath), "runs")
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run_dir = Path(base) / stamp
    n = 1
    while run_dir.exists():
        n += 1
        run_dir = Path(base) / f"{stamp}_{n}"
    config._hil_run_dir = run_dir
    config._hil_results = {}
    config._hil_started = datetime.now()
    config._hil_pool = None


class BoardPool:
    """Boards opened on first use and kept open for the whole run."""

    def __init__(self, config):
        self._config = config
        self._boards: Dict[str, Board] = {}
        self._errors: Dict[str, str] = {}

    def port(self, name: str):
        if not hasattr(self._config.option, f"hil_port_{name}"):
            raise pytest.UsageError(f"board '{name}' is not declared; declare it with "
                                    f"hil_testkit.add_board_options() in conftest.py")
        return self._config.getoption(f"hil_port_{name}", None)

    def board(self, name: str) -> Board:
        """The board called ``name``. Skips the test if its port was not given."""
        port = self.port(name)
        if not port:
            pytest.skip(f"board '{name}' not given (use --{name} PORT)")
        if name in self._errors:
            pytest.fail(self._errors[name], pytrace=False)
        if name not in self._boards:
            run_dir = self._config._hil_run_dir
            b = Board(name, port, self._config.getoption("hil_baud"), run_dir / f"{name}.log")
            try:
                b.open()
            except BoardError as e:
                self._errors[name] = str(e)
                pytest.fail(str(e), pytrace=False)
            self._boards[name] = b
            current = getattr(self._config, "_hil_current_test", None)
            if current:
                b.mark(f"test {current}")
        return self._boards[name]

    @property
    def opened(self) -> Dict[str, Board]:
        return dict(self._boards)

    def close(self):
        for b in self._boards.values():
            b.close()


@pytest.fixture(scope="session")
def hil(request):
    """Access to the run's boards: ``hil.board("gate")``."""
    pool = BoardPool(request.config)
    request.config._hil_pool = pool
    yield pool
    pool.close()


@pytest.fixture(autouse=True)
def _hil_mark_test(request):
    """Write a marker with the test's name into every open board's log."""
    request.config._hil_current_test = request.node.nodeid
    pool = request.config._hil_pool
    if pool:
        for b in pool.opened.values():
            b.mark(f"test {request.node.nodeid}")
    yield


# ---------------------------------------------------------------------- results

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    results = item.config._hil_results
    nodeid = item.nodeid
    if rep.when == "call" or (rep.when == "setup" and not rep.passed):
        if rep.skipped:
            reason = rep.longrepr[2] if isinstance(rep.longrepr, tuple) else str(rep.longrepr)
            results[nodeid] = {"outcome": "SKIPPED", "message": reason}
        elif rep.failed:
            msg = ""
            if call.excinfo is not None:
                msg = str(call.excinfo.value).strip().splitlines()[0] if str(call.excinfo.value).strip() else call.excinfo.typename
            results[nodeid] = {"outcome": "FAILED" if rep.when == "call" else "ERROR", "message": msg}
        else:
            results[nodeid] = {"outcome": "PASSED", "message": ""}
    elif rep.when == "teardown" and rep.failed and results.get(nodeid, {}).get("outcome") == "PASSED":
        results[nodeid] = {"outcome": "ERROR", "message": "teardown failed"}


def _git(root: Path, *args) -> str:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:
        return ""


def _pkg_version(name: str) -> str:
    try:
        from importlib.metadata import version
        return version(name)
    except Exception:
        return "unknown"


_RX_APP_VERSION = r"App version:\s*(\S+)"
_RX_IDF = r"ESP-IDF:\s*(\S+)"
_RX_TARGET = r"\bboot\.(esp32\w*)|ESP-ROM:(esp32\w*)"


def _board_identity(b: Board) -> dict:
    ver = b.find_last(_RX_APP_VERSION)
    idf = b.find_last(_RX_IDF)
    tgt = b.find_last(_RX_TARGET)
    version = ver.group(1) if ver else None
    return {
        "port": b.port,
        "app_version": version,
        "dirty": (version.endswith("-dirty") if version else None),
        "esp_idf": idf.group(1) if idf else None,
        "target": (tgt.group(1) or tgt.group(2)) if tgt else None,
        "log": b.log_path.name,
    }


def pytest_sessionfinish(session, exitstatus):
    config = session.config
    run_dir: Path = config._hil_run_dir
    results = config._hil_results
    pool = config._hil_pool
    if pool:
        pool.close()      # flush logs before reading identities
    declared = [n for n in _DECLARED if hasattr(config.option, f"hil_port_{n}")]
    if not declared:
        return            # not a hil-testkit project: write nothing
    if not results and not (pool and pool.opened):
        return            # nothing ran (for example --help or collection only)
    run_dir.mkdir(parents=True, exist_ok=True)

    root = Path(str(config.rootpath))
    boards = {name: _board_identity(b) for name, b in (pool.opened.items() if pool else [])}
    for name in declared:
        if name not in boards and config.getoption(f"hil_port_{name}", None):
            boards[name] = {"port": config.getoption(f"hil_port_{name}", None), "app_version": None,
                            "dirty": None, "esp_idf": None, "target": None, "log": None}

    counts = {k: 0 for k in ("PASSED", "FAILED", "ERROR", "SKIPPED")}
    for r in results.values():
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    overall = "PASS" if counts["FAILED"] == 0 and counts["ERROR"] == 0 and counts["PASSED"] > 0 else (
        "FAIL" if counts["FAILED"] or counts["ERROR"] else "NOTHING PASSED")

    commit = _git(root, "rev-parse", "--short=12", "HEAD")
    tree_dirty = bool(_git(root, "status", "--porcelain")) if commit else None
    clean_builds = bool(boards) and all(b["app_version"] and b["dirty"] is False for b in boards.values())

    summary = {
        "result": overall,
        "counts": counts,
        "started": config._hil_started.isoformat(timespec="seconds"),
        "finished": datetime.now().isoformat(timespec="seconds"),
        "command": " ".join(["pytest", *config.invocation_params.args]),
        "recorded_result_eligible": clean_builds,
        "project": {"root": str(root), "commit": commit or None, "uncommitted_changes": tree_dirty},
        "boards": boards,
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "pytest": _pkg_version("pytest"),
            "pyserial": _pkg_version("pyserial"),
            "hil-testkit": _pkg_version("hil-testkit"),
            "ESP_IDF_VERSION": os.environ.get("ESP_IDF_VERSION"),
            "IDF_PATH": os.environ.get("IDF_PATH"),
        },
        "tests": results,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines = [
        f"Result: {overall}  ({counts['PASSED']} passed, {counts['FAILED']} failed, "
        f"{counts['ERROR']} errors, {counts['SKIPPED']} skipped)",
        f"Started:  {summary['started']}",
        f"Finished: {summary['finished']}",
        f"Command:  {summary['command']}",
        "",
        f"Project commit: {commit or 'unknown'}"
        + ("" if tree_dirty is None else ("  (uncommitted changes)" if tree_dirty else "  (clean)")),
        "Recorded-result eligible: " + ("yes (all boards on clean builds)" if clean_builds
                                         else "no (a board's build is dirty or unknown)"),
        "",
        "Boards:",
    ]
    for name, b in boards.items():
        lines.append(f"  {name:<8} port {b['port']}  app {b['app_version'] or 'unknown'}"
                     f"  target {b['target'] or 'unknown'}  ESP-IDF {b['esp_idf'] or 'unknown'}")
    if not boards:
        lines.append("  none")
    lines += ["", "Environment:"]
    for k, v in summary["environment"].items():
        lines.append(f"  {k}: {v}")
    lines += ["", "Tests:"]
    for nodeid, r in results.items():
        lines.append(f"  {r['outcome']:<8} {nodeid}")
        if r["message"]:
            lines.append(f"           {r['message']}")
    (run_dir / "summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    run_dir = getattr(config, "_hil_run_dir", None)
    if run_dir and (run_dir / "summary.txt").exists():
        terminalreporter.write_sep("-", "hil-testkit")
        terminalreporter.write_line(f"Run record: {run_dir}")
