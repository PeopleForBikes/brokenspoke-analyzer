"""Test the comparison rules."""

import pytest

from bna.bench import rules
from bna.lib.core import exporter

EXPORTED_FILES = sorted(
    f"{table}.{suffix}"
    for suffix in ("csv", "geojson")
    for table in exporter.TABLE_CATALOG.get(suffix, [])
)


@pytest.mark.parametrize("name", EXPORTED_FILES)
def test_every_exported_file_has_a_rule(name: str) -> None:
    """Ensure a new CSV or GeoJSON export cannot be left without a rule."""
    assert name in rules.FILE_RULES


@pytest.mark.parametrize("name", sorted(rules.FILE_RULES))
def test_keys_are_never_ignored_columns(name: str) -> None:
    """Ensure no rule keys its rows on a column the comparator skips."""
    rule = rules.FILE_RULES[name]
    assert rule.key
    assert not set(rule.key) & rules.IGNORED_COLUMNS
    assert not set(rule.key) & rule.set_columns


def test_shapefiles_are_never_compared() -> None:
    """Ensure Shapefile parts and compared files are told apart."""
    assert not rules.NOT_COMPARED_SUFFIXES & rules.COMPARED_SUFFIXES
    assert ".dbf" in rules.NOT_COMPARED_SUFFIXES


def test_unknown_file_gets_the_default_rule() -> None:
    """Ensure a file without a rule is compared as a multiset."""
    assert rules.rule_for("unknown.csv") == rules.FileRule()
