"""
Print a report on standard output: rendered for the terminal, or as Markdown.

The report is always built as Markdown (``report.render_markdown``). On a
terminal it is rendered with Rich, which draws its headings, tables and code
spans; anywhere else (a pipe, a file) it is written as is, so that
``bna-bench … | mdcat`` or ``> report.md`` get the Markdown. ``--format`` forces
either. The files ``bna-bench`` writes stay Markdown and JSON.
"""

import enum
import sys
from typing import IO

lazy from rich.console import Console
lazy from rich.markdown import Markdown


class Format(enum.StrEnum):
    """How to print the report on standard output."""

    AUTO = "auto"
    RICH = "rich"
    MARKDOWN = "markdown"


def resolve(chosen: Format, *, terminal: bool) -> Format:
    """
    Resolve ``auto`` to Rich on a terminal, and to Markdown anywhere else.

    Parameters:
        chosen: the format given with ``--format``.
        terminal: whether standard output is a terminal.

    Returns:
        ``Format.RICH`` or ``Format.MARKDOWN``.

    Examples:
        >>> resolve(Format.AUTO, terminal=True).value
        'rich'
        >>> resolve(Format.AUTO, terminal=False).value
        'markdown'
        >>> resolve(Format.RICH, terminal=False).value
        'rich'
    """
    if chosen is Format.AUTO:
        return Format.RICH if terminal else Format.MARKDOWN
    return chosen


def print_report(markdown: str, chosen: Format, stream: IO[str] | None = None) -> None:
    """
    Print a Markdown report, rendered or as is.

    Parameters:
        markdown: the report, as Markdown.
        chosen: the format given with ``--format``.
        stream: where to print; standard output by default.
    """
    out = stream if stream is not None else sys.stdout
    if resolve(chosen, terminal=out.isatty()) is Format.MARKDOWN:
        out.write(markdown)
        out.flush()
        return
    # Forced, so that `--format rich` keeps its colours through a pipe, such as
    # `| less -R`. Rich still honours NO_COLOR.
    Console(file=out, force_terminal=True).print(Markdown(markdown))
