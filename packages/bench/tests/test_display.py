"""Test how the report is printed on standard output."""

import io

import pytest

from bna.bench import display

MARKDOWN = """# bna-bench compare

**Summary**: 1 SAME.

| File | Verdict |
| --- | --- |
| mileage.csv | SAME |
"""


class Terminal(io.StringIO):
    """A stream that says it is a terminal."""

    def isatty(self) -> bool:
        """Say it is a terminal."""
        return True


@pytest.mark.parametrize(
    ("chosen", "terminal", "expected"),
    [
        (display.Format.AUTO, True, display.Format.RICH),
        (display.Format.AUTO, False, display.Format.MARKDOWN),
        (display.Format.RICH, False, display.Format.RICH),
        (display.Format.RICH, True, display.Format.RICH),
        (display.Format.MARKDOWN, True, display.Format.MARKDOWN),
        (display.Format.MARKDOWN, False, display.Format.MARKDOWN),
    ],
)
def test_resolve(
    chosen: display.Format, *, terminal: bool, expected: display.Format
) -> None:
    """Ensure ``auto`` follows the terminal, and the others are kept."""
    assert display.resolve(chosen, terminal=terminal) is expected


def assert_rendered(text: str) -> None:
    """Ensure the Markdown was rendered: no pipes or hashes, a drawn table."""
    assert "| --- |" not in text
    assert "# bna-bench" not in text
    assert "bna-bench compare" in text
    assert "mileage.csv" in text
    assert "─" in text


@pytest.mark.parametrize("stream", [io.StringIO(), Terminal()], ids=["pipe", "tty"])
def test_markdown_is_written_as_is(stream: io.StringIO) -> None:
    """Ensure ``--format markdown`` writes the Markdown, even on a terminal."""
    display.print_report(MARKDOWN, display.Format.MARKDOWN, stream)
    assert stream.getvalue() == MARKDOWN


def test_auto_writes_markdown_to_a_pipe() -> None:
    """Ensure ``auto`` leaves the Markdown alone when not on a terminal."""
    stream = io.StringIO()
    display.print_report(MARKDOWN, display.Format.AUTO, stream)
    assert stream.getvalue() == MARKDOWN


def test_auto_renders_on_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure ``auto`` renders on a terminal."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    stream = Terminal()
    display.print_report(MARKDOWN, display.Format.AUTO, stream)
    assert_rendered(stream.getvalue())
    assert "\x1b[" in stream.getvalue()


def test_rich_renders_into_a_pipe_with_colours(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure ``--format rich`` keeps its colours through a pipe (``less -R``)."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    stream = io.StringIO()
    display.print_report(MARKDOWN, display.Format.RICH, stream)
    assert_rendered(stream.getvalue())
    assert "\x1b[" in stream.getvalue()


def test_rich_honours_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure NO_COLOR removes the colours, not the rendering."""
    monkeypatch.setenv("NO_COLOR", "1")
    stream = io.StringIO()
    display.print_report(MARKDOWN, display.Format.RICH, stream)
    assert_rendered(stream.getvalue())
    assert "\x1b[3" not in stream.getvalue()


def test_print_report_defaults_to_standard_output(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ensure standard output is used when no stream is given."""
    display.print_report(MARKDOWN, display.Format.AUTO)
    assert capsys.readouterr().out == MARKDOWN
