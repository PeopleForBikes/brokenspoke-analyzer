"""
Define how the exported files are compared.

The rules say which differences between two exports are not results: the order
of the rows (matched by a natural key instead), the order of the elements of
set-like array columns, random identifiers, and floating-point noise within a
tolerance. They come from the ``bna-bench`` spike
(``specs/0008-bna-bench/spike.md``, §4, §5.1 and §5.5).
"""

import dataclasses
from typing import Final
lazy from collections.abc import Mapping

# Two numbers closer than this, relatively or absolutely, are considered equal.
DEFAULT_TOLERANCE: Final = 1e-9

# Columns never compared: `tdg_id` was a random UUID regenerated on every run,
# in the exports made before #1328.
IGNORED_COLUMNS: Final = frozenset({"tdg_id"})

# Shapefiles duplicate the GeoJSON layers: they are listed, not compared.
NOT_COMPARED_SUFFIXES: Final = frozenset({".cpg", ".dbf", ".prj", ".shp", ".shx"})

# Files the comparator reads.
COMPARED_SUFFIXES: Final = frozenset({".csv", ".geojson"})

# The destination layers, keyed on their `id`, with their census blocks in a
# set-like `blockid20` array.
DESTINATIONS: Final = (
    "colleges",
    "community_centers",
    "dentists",
    "doctors",
    "hospitals",
    "parks",
    "pharmacies",
    "retail",
    "schools",
    "social_services",
    "supermarkets",
    "transit",
    "universities",
)


@dataclasses.dataclass(frozen=True)
class FileRule:
    """
    Describe how to compare one exported file.

    Parameters:
        key: columns identifying a row across runs; empty to compare the rows as
            a multiset.
        set_columns: array columns whose order carries no meaning.
    """

    key: tuple[str, ...] = ()
    set_columns: frozenset[str] = frozenset()


FILE_RULES: Final[Mapping[str, FileRule]] = {
    "neighborhood_ways.geojson": FileRule(key=("road_id",)),
    "neighborhood_census_blocks.geojson": FileRule(
        key=("geoid20",), set_columns=frozenset({"road_ids"})
    ),
    "neighborhood_ways_intersections.geojson": FileRule(key=("int_id",)),
    "neighborhood_boundary.geojson": FileRule(key=("gid",)),
    **{
        f"neighborhood_{destination}.geojson": FileRule(
            key=("id",), set_columns=frozenset({"blockid20"})
        )
        for destination in DESTINATIONS
    },
    "neighborhood_connected_census_blocks.csv": FileRule(
        key=("source_blockid20", "target_blockid20")
    ),
    "neighborhood_overall_scores.csv": FileRule(key=("score_id",)),
    "neighborhood_score_inputs.csv": FileRule(key=("id",)),
    "mileage.csv": FileRule(key=("feature_type",)),
    "residential_speed_limit.csv": FileRule(key=("state_fips_code", "city_fips_code")),
}


def rule_for(name: str) -> FileRule:
    """
    Return the rule of a file, or the default rule (no key, no set-like column).

    Parameters:
        name: the file name, e.g. ``neighborhood_ways.geojson``.

    Returns:
        The file's rule.

    Examples:
        >>> rule_for("mileage.csv").key
        ('feature_type',)
        >>> rule_for("unknown.csv")
        FileRule(key=(), set_columns=frozenset())
    """
    return FILE_RULES.get(name, FileRule())
