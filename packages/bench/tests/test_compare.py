"""Test the comparator."""

from __future__ import annotations

import csv
import json
from typing import TYPE_CHECKING

import pytest

from bna.bench import (
    compare,
    rules,
)
from bna.bench.report import Verdict

if TYPE_CHECKING:
    import pathlib
    from collections.abc import (
        Mapping,
        Sequence,
    )

WAYS = "neighborhood_ways.geojson"
BLOCKS = "neighborhood_census_blocks.geojson"
PAIRS = "neighborhood_connected_census_blocks.csv"
SCORES = "neighborhood_overall_scores.csv"
MILEAGE = "mileage.csv"


def way(road_id: int, stress: int = 1, x: float = 0.0, **extra: object) -> dict:
    """Build a way feature."""
    return {
        "type": "Feature",
        "properties": {"road_id": road_id, "ft_seg_stress": stress, **extra},
        "geometry": {"type": "LineString", "coordinates": [[x, 0.0], [x + 1, 1.0]]},
    }


def block(geoid: str, road_ids: list[int], score: float = 10.0) -> dict:
    """Build a census block feature."""
    return {
        "type": "Feature",
        "properties": {"geoid20": geoid, "road_ids": road_ids, "overall_score": score},
        "geometry": {"type": "Point", "coordinates": [1.0, 2.0]},
    }


def write_geojson(path: pathlib.Path, features: Sequence[Mapping]) -> None:
    """Write a GeoJSON feature collection."""
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))


def write_csv(path: pathlib.Path, rows: Sequence[Mapping[str, object]]) -> None:
    """Write a CSV file with a header."""
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def scores(overall: str = "18.51") -> list[dict[str, object]]:
    """Build the rows of a scores file."""
    return [
        {"id": 1, "score_id": "people", "score_normalized": "20.1"},
        {"id": 2, "score_id": "overall_score", "score_normalized": overall},
    ]


def permute(items: list, seed: int) -> None:
    """Reorder a list in place, deterministically: rotate, then reverse if odd."""
    items[:] = items[seed % len(items) :] + items[: seed % len(items)]
    if seed % 2:
        items.reverse()


def export_folder(
    path: pathlib.Path,
    *,
    ways: Sequence[Mapping] | None = None,
    blocks: Sequence[Mapping] | None = None,
    overall: str = "18.51",
    shuffle: int | None = None,
) -> pathlib.Path:
    """Write a small export folder; ``shuffle`` permutes rows and arrays."""
    path.mkdir(parents=True)
    ways = list(ways if ways is not None else [way(1), way(2, stress=3, x=1)])
    blocks = list(
        blocks if blocks is not None else [block("1", [1, 2]), block("2", [2, 3])]
    )
    pairs = [
        {"source_blockid20": "1", "target_blockid20": "2", "low_stress": "t"},
        {"source_blockid20": "2", "target_blockid20": "1", "low_stress": "f"},
    ]
    score_rows = scores(overall)
    if shuffle is not None:
        for rows in (ways, blocks, pairs, score_rows):
            permute(rows, shuffle)
        for feature in blocks:
            permute(feature["properties"]["road_ids"], shuffle)
    write_geojson(path / WAYS, ways)
    write_geojson(path / BLOCKS, blocks)
    write_csv(path / PAIRS, pairs)
    write_csv(path / SCORES, score_rows)
    write_csv(
        path / MILEAGE,
        [{"feature_type": "lane", "total_mileage": "0.12203984838758929"}],
    )
    (path / "neighborhood_ways.dbf").write_bytes(b"\x03_\x07\x1a")
    return path


def by_name(result: compare.FolderComparison) -> dict[str, compare.FileComparison]:
    """Index file comparisons by name."""
    return {f.name: f for f in result.files}


# --- loading and normalising ------------------------------------------------


def test_load_csv_and_geojson(tmp_path: pathlib.Path) -> None:
    """Ensure CSV rows and GeoJSON features become rows."""
    folder = export_folder(tmp_path / "a")
    pairs = compare.load_rows(folder / PAIRS)
    assert pairs[0] == {
        "source_blockid20": "1",
        "target_blockid20": "2",
        "low_stress": "t",
    }
    ways = compare.load_rows(folder / WAYS)
    assert ways[0]["road_id"] == 1
    geometry = ways[0][compare.GEOMETRY_COLUMN]
    assert isinstance(geometry, dict)
    assert geometry["type"] == "LineString"


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("broken.geojson", "{not json"),
        ("list.geojson", "[1, 2]"),
        (
            "properties.geojson",
            '{"features": [{"properties": [1, 2], "geometry": null}]}',
        ),
        ("short.csv", "a,b\n1\n"),
        ("long.csv", "a,b\n1,2,3\n"),
        ("latin1.csv", b"a\n\xe9\n"),
    ],
)
def test_unparsable_files_raise(
    tmp_path: pathlib.Path, name: str, content: str | bytes
) -> None:
    """Ensure malformed files raise a ParseError naming the file."""
    path = tmp_path / name
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content)
    with pytest.raises(compare.ParseError, match=name):
        compare.load_rows(path)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("", None),
        ("12", 12),
        ("-7", -7),
        ("0", 0),
        ("12.0", 12.0),
        ("-1.5e3", -1500.0),
        ("nan", "nan"),
        ("inf", "inf"),
        ("t", "t"),
        ("0818310", "0818310"),
        ("06", "06"),
        (None, None),
        (True, True),
        (3, 3),
    ],
)
def test_normalise_scalars(value: object, expected: object) -> None:
    """Ensure scalars normalise as documented."""
    result = compare.normalise(value)
    assert result == expected
    assert type(result) is type(expected)


def test_normalise_set_like_and_ordered_arrays() -> None:
    """Ensure only set-like arrays are sorted."""
    assert compare.normalise([3, 1, 2], set_like=True) == (1, 2, 3)
    assert compare.normalise([3, 1, 2]) == (3, 1, 2)


def test_geometries_compare_exactly() -> None:
    """Ensure geometries ignore the tolerance."""
    a = compare.normalise({"type": "Point", "coordinates": [1.0, 2.0]})
    b = compare.normalise({"type": "Point", "coordinates": [1.0, 2.0 + 1e-12]})
    assert not compare.values_equal(a, b, 1e-3)


@pytest.mark.parametrize(
    ("a", "b", "tolerance", "equal"),
    [
        (0.12203984838758929, 0.1220398483875893, 1e-9, True),
        (1.0, 1.0 + 1e-6, 1e-9, False),
        (1.0, 1.0 + 1e-12, 0.0, False),
        (1.0, 1.0, 0.0, True),
        (0.0, 1e-10, 1e-9, True),
        (1, 1.0, 0.0, True),
        (1234567890, 1234567891, 1e-9, False),
        (360610001001000, 360610001001001, 1e-9, False),
        (100, 100.0 - 1e-12, 1e-9, True),
        (True, 1.0, 1e-9, False),
        ("a", "a", 0.0, True),
    ],
)
def test_values_equal(a: object, b: object, tolerance: float, *, equal: bool) -> None:
    """Ensure the tolerance applies to numbers only."""
    assert compare.values_equal(a, b, tolerance) is equal


# --- one file -------------------------------------------------------------------


def test_compare_file_reports_changed_cells_with_an_example() -> None:
    """Ensure changed cells are counted per column, with one example."""
    rule = rules.rule_for(WAYS)
    baseline = [{"road_id": 1, "ft_seg_stress": 3}, {"road_id": 2, "ft_seg_stress": 3}]
    candidate = [{"road_id": 1, "ft_seg_stress": 1}, {"road_id": 2, "ft_seg_stress": 1}]
    result = compare.compare_file(WAYS, baseline, candidate, rule, 1e-9)
    assert result.verdict == Verdict.DIFFERS
    assert result.changed_cells == {"ft_seg_stress": 2}
    example = result.examples["ft_seg_stress"]
    assert (example.key, example.baseline, example.candidate) == (("road_id=1",), 3, 1)


def test_compare_file_counts_rows_and_columns_on_one_side() -> None:
    """Ensure rows and columns found on one side only are reported."""
    rule = rules.rule_for(WAYS)
    baseline = [{"road_id": 1, "a": 1}, {"road_id": 2, "a": 1}]
    candidate = [{"road_id": 1, "a": 1, "b": 2}, {"road_id": 3, "a": 1, "b": 2}]
    result = compare.compare_file(WAYS, baseline, candidate, rule, 1e-9)
    assert result.verdict == Verdict.DIFFERS
    assert (result.only_baseline, result.only_candidate) == (1, 1)
    assert result.columns_only_candidate == ("b",)
    assert result.rows == (2, 2)


def test_ignored_column_alone_is_same() -> None:
    """Ensure a changed tdg_id gives SAME (Correctness Property 5)."""
    rule = rules.rule_for(WAYS)
    baseline = [{"road_id": 1, "tdg_id": "aaa"}]
    candidate = [{"road_id": 1, "tdg_id": "bbb"}]
    assert compare.compare_file(WAYS, baseline, candidate, rule, 1e-9).verdict == (
        Verdict.SAME
    )


def test_ignored_column_on_one_side_only_is_same() -> None:
    """Ensure an export without tdg_id matches one made before #1328."""
    rule = rules.rule_for(WAYS)
    baseline = [{"road_id": 1, "tdg_id": "aaa", "a": 1}]
    candidate = [{"road_id": 1, "a": 1}]
    assert compare.compare_file(WAYS, baseline, candidate, rule, 1e-9).verdict == (
        Verdict.SAME
    )


def test_file_without_rule_compares_as_multiset_with_tolerance() -> None:
    """Ensure keyless files match rows in any order, within the tolerance."""
    rule = rules.rule_for("unknown.csv")
    baseline = [{"a": "x", "v": "1.0"}, {"a": "y", "v": "0.12203984838758929"}]
    candidate = [{"a": "y", "v": "0.1220398483875893"}, {"a": "x", "v": "1.0"}]
    result = compare.compare_file("unknown.csv", baseline, candidate, rule, 1e-9)
    assert result.verdict == Verdict.SAME
    candidate[0]["v"] = "0.2"
    result = compare.compare_file("unknown.csv", baseline, candidate, rule, 1e-9)
    assert (result.verdict, result.only_baseline, result.only_candidate) == (
        Verdict.DIFFERS,
        1,
        1,
    )
    assert result.unkeyed == "the file has no natural key"
    assert result.changed_cells == {}


def test_large_identifiers_compare_exactly() -> None:
    """Ensure identifiers that differ never pass within the tolerance."""
    rule = rules.rule_for(WAYS)
    baseline = [{"road_id": "1", "osm_id": "1234567890"}]
    candidate = [{"road_id": "1", "osm_id": "1234567891"}]
    result = compare.compare_file(WAYS, baseline, candidate, rule, 1e-9)
    assert result.changed_cells == {"osm_id": 1}
    rule = rules.rule_for("unknown.csv")
    baseline = [{"blockid": "360610001001000"}, {"fips": "06"}]
    candidate = [{"blockid": "360610001001001"}, {"fips": "6"}]
    result = compare.compare_file("unknown.csv", baseline, candidate, rule, 1e-9)
    assert (result.verdict, result.only_baseline, result.only_candidate) == (
        Verdict.DIFFERS,
        2,
        2,
    )


def test_duplicate_keys_fall_back_to_multiset() -> None:
    """Ensure rows sharing a key are not silently overwritten."""
    rule = rules.rule_for(WAYS)
    baseline = [{"road_id": 1, "a": 1}, {"road_id": 1, "a": 2}]
    candidate = [{"road_id": 1, "a": 2}, {"road_id": 1, "a": 1}]
    assert compare.compare_file(WAYS, baseline, candidate, rule, 1e-9).verdict == (
        Verdict.SAME
    )
    candidate[0]["a"] = 3
    result = compare.compare_file(WAYS, baseline, candidate, rule, 1e-9)
    assert result.verdict == Verdict.DIFFERS
    assert result.unkeyed == "the key road_id is not unique"


def test_missing_key_column_falls_back_to_multiset() -> None:
    """Ensure a file whose key column is absent is still compared."""
    rule = rules.rule_for(WAYS)
    rows = [{"name": "a"}, {"name": "b"}]
    result = compare.compare_file(WAYS, rows, list(reversed(rows)), rule, 1e-9)
    assert result.verdict == Verdict.SAME
    assert result.unkeyed == "the key column road_id is not on both sides"


def test_keyed_file_is_not_unkeyed() -> None:
    """Ensure a file matched by its key records no multiset reason."""
    rule = rules.rule_for(WAYS)
    rows = [{"road_id": 1, "a": 1}]
    assert compare.compare_file(WAYS, rows, rows, rule, 1e-9).unkeyed is None


# --- folders: correctness properties ------------------------------------------


def test_folder_compared_with_itself_is_same(tmp_path: pathlib.Path) -> None:
    """Ensure reflexivity (Correctness Property 1)."""
    folder = export_folder(tmp_path / "a")
    result = compare.compare_folders(folder, folder)
    assert {f.verdict for f in result.files} == {Verdict.SAME}
    assert result.scores == ()


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_permuted_rows_and_arrays_are_same(tmp_path: pathlib.Path, seed: int) -> None:
    """Ensure order independence (Correctness Property 3)."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b", shuffle=seed)
    result = compare.compare_folders(a, b)
    assert {f.verdict for f in result.files} == {Verdict.SAME}


def test_comparison_is_symmetric(tmp_path: pathlib.Path) -> None:
    """Ensure swapping the folders swaps the sides (Correctness Property 2)."""
    a = export_folder(tmp_path / "a")
    b = export_folder(
        tmp_path / "b", ways=[way(1, stress=3), way(3, x=2)], overall="36.81"
    )
    forward = by_name(compare.compare_folders(a, b))
    backward = by_name(compare.compare_folders(b, a))
    assert forward.keys() == backward.keys()
    for name, f in forward.items():
        r = backward[name]
        assert f.verdict == r.verdict
        assert (f.only_baseline, f.only_candidate) == (
            r.only_candidate,
            r.only_baseline,
        )
        assert f.changed_cells == r.changed_cells
        for column, example in f.examples.items():
            assert r.examples[column].baseline == example.candidate


def test_tolerance_controls_float_noise(tmp_path: pathlib.Path) -> None:
    """Ensure float noise is SAME within the tolerance only (Property 4)."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b")
    write_csv(
        b / MILEAGE, [{"feature_type": "lane", "total_mileage": "0.1220398483875893"}]
    )
    assert by_name(compare.compare_folders(a, b))[MILEAGE].verdict == Verdict.SAME
    assert by_name(compare.compare_folders(a, b, 0.0))[MILEAGE].verdict == (
        Verdict.DIFFERS
    )


def test_changed_scores_are_listed(tmp_path: pathlib.Path) -> None:
    """Ensure a changed overall score is reported with both values."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b", overall="36.81")
    result = compare.compare_folders(a, b)
    assert result.scores is not None
    [change] = result.scores
    assert (change.score_id, change.baseline, change.candidate) == (
        "overall_score",
        18.51,
        36.81,
    )


def test_missing_file_names_the_side_that_has_it(tmp_path: pathlib.Path) -> None:
    """Ensure a file present on one side only is MISSING."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b")
    (b / PAIRS).unlink()
    (a / "extra.csv").write_text("x\n1\n")
    result = by_name(compare.compare_folders(a, b))
    assert (result[PAIRS].verdict, result[PAIRS].only_in) == (
        Verdict.MISSING,
        "baseline",
    )
    assert result[PAIRS].rows == (len(compare.load_rows(a / PAIRS)), 0)
    assert (result["extra.csv"].only_in, result["extra.csv"].rows) == (
        "baseline",
        (1, 0),
    )
    (a / "extra.csv").unlink()
    (b / "extra.csv").write_text("x\n1\n2\n")
    result = by_name(compare.compare_folders(a, b))
    assert (result["extra.csv"].only_in, result["extra.csv"].rows) == (
        "candidate",
        (0, 2),
    )


def test_unreadable_missing_file_is_an_error(tmp_path: pathlib.Path) -> None:
    """Ensure a file on one side only that cannot be read is an ERROR."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b")
    (a / "broken.geojson").write_text("{not json")
    result = by_name(compare.compare_folders(a, b))
    assert result["broken.geojson"].verdict == Verdict.ERROR
    assert "broken.geojson" in (result["broken.geojson"].error or "")


def test_unparsable_file_is_an_error_and_others_are_compared(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure one bad file does not stop the comparison."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b")
    (b / WAYS).write_text("{broken")
    result = by_name(compare.compare_folders(a, b))
    assert result[WAYS].verdict == Verdict.ERROR
    assert WAYS in (result[WAYS].error or "")
    assert result[BLOCKS].verdict == Verdict.SAME


def test_missing_scores_file_gives_no_scores(tmp_path: pathlib.Path) -> None:
    """Ensure scores are not compared when a side has no scores file."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b")
    (b / SCORES).unlink()
    assert compare.compare_folders(a, b).scores is None


def test_shapefile_parts_are_listed_not_compared(tmp_path: pathlib.Path) -> None:
    """Ensure Shapefile parts of both folders are listed as not compared."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b")
    (b / "neighborhood_ways.shp").write_bytes(b"x")
    result = compare.compare_folders(a, b)
    assert result.not_compared == ("neighborhood_ways.dbf", "neighborhood_ways.shp")
    assert all(not f.name.endswith((".dbf", ".shp")) for f in result.files)


def test_set_like_arrays_changed_are_reported(tmp_path: pathlib.Path) -> None:
    """Ensure a different set of road ids is a change, not an order difference."""
    a = export_folder(tmp_path / "a")
    b = export_folder(tmp_path / "b", blocks=[block("1", [1, 2]), block("2", [2, 4])])
    result = by_name(compare.compare_folders(a, b))
    assert result[BLOCKS].changed_cells == {"road_ids": 1}
