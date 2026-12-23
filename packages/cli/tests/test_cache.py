"""Test the cache sub-command."""

from __future__ import annotations

import sys
from typing import (
    TYPE_CHECKING,
    Any,
)

import pytest

from bna.cli import root
from bna.lib import file_utils

if TYPE_CHECKING:
    import pathlib


@pytest.mark.parametrize("flags", [[], ["-v"]])
def test_clean_hides_the_stack_trace_below_debug(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: pathlib.Path,
    flags: list[str],
) -> None:
    """Ensure a cache that cannot be read is one error, and a failed command."""

    def deny(*_: Any, **__: Any) -> None:
        raise PermissionError("cache is locked")

    monkeypatch.setattr(file_utils, "get_user_cache_dir", lambda: tmp_path)
    monkeypatch.setattr(file_utils, "delete_folder_contents_safe", deny)
    monkeypatch.setattr(sys, "argv", ["bna", *flags, "cache", "clean"])
    with pytest.raises(SystemExit) as exit_info:
        root.main()
    assert exit_info.value.code == 1
    output = capsys.readouterr()
    assert "PermissionError: cache is locked" in output.err
    assert "Traceback" not in output.err
    assert "Cache cleaned." not in output.err
