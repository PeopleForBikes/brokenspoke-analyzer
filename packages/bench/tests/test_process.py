"""Test the subprocess helper."""

import os
import shlex
import sys
lazy import pathlib

import pytest

from bna.bench import process

PYTHON = sys.executable


def test_run_returns_the_exit_code(tmp_path: pathlib.Path) -> None:
    """Ensure the exit code is returned, zero or not."""
    env = process.environment()
    assert process.run([PYTHON, "-c", "pass"], cwd=tmp_path, log=None, env=env) == 0
    code = process.run(
        [PYTHON, "-c", "raise SystemExit(3)"], cwd=tmp_path, log=None, env=env
    )
    assert code == 3


def test_run_missing_executable_is_127(tmp_path: pathlib.Path) -> None:
    """Ensure a command that cannot be started returns 127 and says so."""
    log = tmp_path / "x.log"
    code = process.run(
        ["bna-bench-no-such-command"], cwd=tmp_path, log=log, env=process.environment()
    )
    assert code == 127
    assert "127" in log.read_text()


def test_run_appends_the_command_and_its_output(tmp_path: pathlib.Path) -> None:
    """Ensure each command is logged first, then its output and errors."""
    log = tmp_path / "logs" / "baseline.log"
    env = process.environment()
    script = "import sys; print('out'); print('err', file=sys.stderr)"
    process.run([PYTHON, "-c", script], cwd=tmp_path, log=log, env=env)
    process.run("echo 'second' && exit 1", cwd=tmp_path, log=log, env=env)
    lines = log.read_text().splitlines()
    assert lines[0] == "$ " + shlex.join([PYTHON, "-c", script])
    assert set(lines[1:3]) == {"out", "err"}
    assert lines[3:] == ["$ echo 'second' && exit 1", "second"]


def test_run_passes_the_environment_and_working_directory(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure the command sees the given environment and directory only."""
    log = tmp_path / "env.log"
    env = process.environment({"BNA_BENCH_TEST": "42"}, remove=["HOME"])
    script = (
        "import os; "
        "print(os.environ.get('BNA_BENCH_TEST'), 'HOME' in os.environ, os.getcwd())"
    )
    assert process.run([PYTHON, "-c", script], cwd=tmp_path, log=log, env=env) == 0
    output = log.read_text().splitlines()[1]
    assert output == f"42 False {os.path.realpath(tmp_path)}"


def test_capture_returns_stdout(tmp_path: pathlib.Path) -> None:
    """Ensure the output is returned without its trailing newline."""
    assert process.capture([PYTHON, "-c", "print('abc')"], cwd=tmp_path) == "abc"


def test_capture_raises_with_stderr(tmp_path: pathlib.Path) -> None:
    """Ensure a failure raises with the command's error output."""
    script = "import sys; sys.exit('bad ref')"
    with pytest.raises(process.ProcessError, match="bad ref"):
        process.capture([PYTHON, "-c", script], cwd=tmp_path)


def test_capture_missing_executable_raises(tmp_path: pathlib.Path) -> None:
    """Ensure a command that cannot be started raises."""
    with pytest.raises(process.ProcessError, match="bna-bench-no-such-command"):
        process.capture(["bna-bench-no-such-command"], cwd=tmp_path)
