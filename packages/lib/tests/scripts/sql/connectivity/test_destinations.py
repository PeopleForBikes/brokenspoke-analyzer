"""Guard the filters of the destination scripts.

Each destination script inserts the points that are not already inside one of
its polygons: the tag conditions are joined with ``OR`` and the ``NOT EXISTS``
check with ``AND``. ``AND`` binds tighter than ``OR``, so without brackets
around the tag conditions the check only applies to the last one, and the
other points are counted a second time, once as their building and once as
themselves (issue #1341).
"""

import pathlib

import pytest
from sqlfluff.core import (
    FluffConfig,
    Linter,
)
lazy from sqlfluff.core.parser import BaseSegment

# packages/lib/tests/scripts/sql/connectivity/test_destinations.py
# -> packages/lib -> repository root.
REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[6]
DESTINATIONS = (
    REPOSITORY_ROOT / "packages/lib/src/bna/lib/scripts/sql/connectivity/destinations"
)


def parse(script: pathlib.Path) -> BaseSegment:
    """Parse a SQL script with the repository's sqlfluff configuration.

    The local configuration is ignored, as ``just lint-sql`` does, so that
    sqlfluff does not list the directories above the repository.

    Parameters:
        script: the SQL script to parse.

    Returns:
        The root segment of the parse tree.
    """
    config = FluffConfig.from_root(
        extra_config_path=str(REPOSITORY_ROOT / "pyproject.toml"),
        ignore_local_config=True,
    )
    parsed = Linter(config=config).parse_path(str(script))
    tree = next(iter(parsed)).tree
    assert tree is not None, f"{script.name} could not be parsed"
    assert not list(tree.recursive_crawl("unparsable")), (
        f"{script.name} has unparsable sections"
    )
    return tree


def top_level_operators(where_clause: BaseSegment) -> set[str]:
    """Return the boolean operators of the outermost expression of a filter.

    Operators inside brackets or sub-queries belong to nested segments, so
    they are not included.

    Parameters:
        where_clause: a ``where_clause`` segment.

    Returns:
        The ``AND`` and ``OR`` operators joining the filter's terms.
    """
    expression = where_clause.get_child("expression")
    if expression is None:
        return set()
    return {
        segment.raw.upper()
        for segment in expression.segments
        if segment.raw.upper() in {"AND", "OR"}
    }


def test_destination_scripts_are_found() -> None:
    """Ensure the parametrized test below has scripts to check."""
    assert sorted(DESTINATIONS.glob("*.sql"))


@pytest.mark.parametrize(
    "script",
    sorted(DESTINATIONS.glob("*.sql")),
    ids=lambda path: path.name,
)
def test_filters_do_not_mix_and_with_or(script: pathlib.Path) -> None:
    """Ensure no filter mixes ``AND`` and ``OR`` without brackets."""
    tree = parse(script)
    for where_clause in tree.recursive_crawl("where_clause"):
        operators = top_level_operators(where_clause)
        assert operators != {"AND", "OR"}, (
            f"{script.name}: bracket the OR conditions of {where_clause.raw!r}"
        )
