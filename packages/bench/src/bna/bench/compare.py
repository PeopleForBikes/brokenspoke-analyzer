"""
Compare two export folders, file by file.

The comparison is semantic: rows are matched by their natural key, set-like
arrays are compared regardless of the order of their elements, ignored columns
are skipped, and non-integer numbers are equal within a tolerance (see
``bna.bench.rules``). Integers, geometries and other arrays are compared
exactly. Only the standard library is used, so the comparison needs no database,
no git and no network.
"""

import csv
import json
import math
import re
from collections import Counter
from collections.abc import (
    Hashable,
    Iterable,
    Mapping,
    Sequence,
)
lazy import pathlib

from bna.bench import rules
from bna.bench.report import (
    CellExample,
    FileComparison,
    FolderComparison,
    ScoreChange,
    Verdict,
)

type Row = Mapping[str, object]

# Name of the pseudo-column holding a GeoJSON feature's geometry.
GEOMETRY_COLUMN = "__geometry__"

# The scores file, compared on its own as well.
SCORES_FILE = "neighborhood_overall_scores.csv"
SCORE_KEY = "score_id"
SCORE_VALUE = "score_normalized"

# A plain decimal number. `float()` also accepts "nan", "inf" or "1_000", which
# would turn identifiers and text into numbers, and NaN never equals itself.
NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")

# An integer without leading zeros. Integers are identifiers or counts, compared
# exactly: a relative tolerance would let large identifiers that differ (OSM
# ids, block ids) pass as equal. A digit string with a leading zero is a code
# (such as a FIPS code), and stays a string, so that "06" never equals "6".
INTEGER = re.compile(r"[+-]?(?:0|[1-9]\d*)")
LEADING_ZERO = re.compile(r"[+-]?0\d+")


class ParseError(ValueError):
    """An exported file cannot be read as CSV or GeoJSON."""


def load_rows(path: pathlib.Path) -> list[dict[str, object]]:
    """
    Read the rows of a CSV or GeoJSON file.

    A CSV row maps its header to its values, as strings. A GeoJSON feature
    becomes its properties, plus its geometry under ``__geometry__``.

    Parameters:
        path: the file to read.

    Returns:
        The rows, in the order of the file.

    Raises:
        ParseError: the file cannot be read or parsed, or a CSV row does not
            have as many fields as the header.
    """
    try:
        if path.suffix == ".csv":
            return load_csv(path)
        return load_geojson(path)
    except (OSError, UnicodeDecodeError, csv.Error, json.JSONDecodeError) as e:
        raise ParseError(f"{path.name}: {e}") from e


def load_csv(path: pathlib.Path) -> list[dict[str, object]]:
    """
    Read the rows of a CSV file with a header.

    Parameters:
        path: the file to read.

    Returns:
        The rows.

    Raises:
        ParseError: a row does not have as many fields as the header.
    """
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows: list[dict[str, object]] = []
        for row in reader:
            if None in row or None in row.values():
                raise ParseError(
                    f"{path.name}: line {reader.line_num} does not have as many "
                    "fields as the header"
                )
            rows.append(dict(row))
    return rows


def load_geojson(path: pathlib.Path) -> list[dict[str, object]]:
    """
    Read the features of a GeoJSON file.

    Parameters:
        path: the file to read.

    Returns:
        One row per feature.

    Raises:
        ParseError: the file is not a GeoJSON feature collection.
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    features = document.get("features") if isinstance(document, dict) else None
    if not isinstance(features, list):
        raise ParseError(f"{path.name}: not a GeoJSON feature collection")
    rows: list[dict[str, object]] = []
    for feature in features:
        if not isinstance(feature, dict):
            raise ParseError(f"{path.name}: a feature is not an object")
        properties = feature.get("properties") or {}
        if not isinstance(properties, dict):
            raise ParseError(f"{path.name}: a feature's properties are not an object")
        rows.append({**properties, GEOMETRY_COLUMN: feature.get("geometry")})
    return rows


def normalise(value: object, *, set_like: bool = False) -> Hashable:
    """
    Turn a value into a comparable, hashable form.

    An empty string becomes ``None``, an integer string an ``int``, any other
    decimal string a ``float``, an array a tuple (sorted when ``set_like``), an
    object a sorted tuple of its items. A digit string with a leading zero stays
    a string.

    Parameters:
        value: the value read from a file.
        set_like: whether the order of an array's elements carries no meaning.

    Returns:
        The normalised value.

    Examples:
        >>> normalise("")
        >>> normalise("0.1")
        0.1
        >>> normalise("1234567890")
        1234567890
        >>> normalise("06")
        '06'
        >>> normalise("nan")
        'nan'
        >>> normalise(["b", "a"], set_like=True)
        ('a', 'b')
        >>> normalise(["b", "a"])
        ('b', 'a')
        >>> normalise({"type": "Point", "coordinates": [1.0, 2.0]})
        (('coordinates', (1.0, 2.0)), ('type', 'Point'))
    """
    result: Hashable
    match value:
        case str() if not value:
            result = None
        case str() if INTEGER.fullmatch(value):
            result = int(value)
        case str() if LEADING_ZERO.fullmatch(value):
            result = value
        case str() if NUMBER.fullmatch(value):
            result = float(value)
        case None | bool() | str() | int() | float():
            result = value
        case list() | tuple():
            items = tuple(normalise(v) for v in value)
            result = tuple(sorted(items, key=repr)) if set_like else items
        case dict():
            result = tuple(sorted((str(k), normalise(v)) for k, v in value.items()))
        case _:
            result = repr(value)
    return result


def is_number(value: object) -> bool:
    """
    Tell whether a value is a number (booleans excluded).

    Parameters:
        value: the value.

    Returns:
        Whether it is an ``int`` or a ``float``.

    Examples:
        >>> is_number(1), is_number(1.5), is_number(True), is_number("1")
        (True, True, False, False)
    """
    return isinstance(value, int | float) and not isinstance(value, bool)


def values_equal(a: object, b: object, tolerance: float) -> bool:
    """
    Compare two normalised values.

    Two integers must be exactly equal. Two other numbers are equal when they
    differ by no more than the tolerance, relatively or absolutely, so that an
    integer and a float (``100`` and ``99.99999999999999``) can still be equal.
    A boolean only equals a boolean (in Python, ``True == 1``). Anything else,
    arrays and geometries included, must be exactly equal.

    Parameters:
        a: a normalised value.
        b: another normalised value.
        tolerance: the relative and absolute tolerance.

    Returns:
        Whether the values are equal.

    Examples:
        >>> values_equal(0.12203984838758929, 0.1220398483875893, 1e-9)
        True
        >>> values_equal(0.1, 0.2, 1e-9)
        False
        >>> values_equal(1.0, 1.0 + 1e-12, 0)
        False
        >>> values_equal(True, 1.0, 1e-9)
        False
        >>> values_equal(1234567890, 1234567891, 1e-9)
        False
    """
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, int) and isinstance(b, int):
        return a == b
    if is_number(a) and is_number(b):
        return math.isclose(
            float(a),  # ty: ignore[invalid-argument-type]
            float(b),  # ty: ignore[invalid-argument-type]
            rel_tol=tolerance,
            abs_tol=tolerance,
        )
    return a == b


def columns_of(rows: Iterable[Row]) -> list[str]:
    """
    List the columns of some rows, in the order they first appear.

    Ignored columns are left out.

    Parameters:
        rows: the rows.

    Returns:
        The columns.

    Examples:
        >>> columns_of([{"a": 1, "tdg_id": "x"}, {"a": 2, "b": 3}])
        ['a', 'b']
    """
    seen: dict[str, None] = {}
    for row in rows:
        for column in row:
            if column not in rules.IGNORED_COLUMNS:
                seen.setdefault(column, None)
    return list(seen)


def key_of(row: Row, key: tuple[str, ...]) -> tuple[str, ...]:
    """
    Return a row's key, as ``column=value`` strings.

    Parameters:
        row: the row.
        key: the key columns.

    Returns:
        The key.

    Examples:
        >>> key_of({"road_id": 365, "name": "Main"}, ("road_id",))
        ('road_id=365',)
    """
    return tuple(f"{column}={row.get(column)}" for column in key)


def index_by_key(
    rows: Sequence[Row], key: tuple[str, ...]
) -> dict[tuple[str, ...], Row] | None:
    """
    Index rows by their key.

    Parameters:
        rows: the rows.
        key: the key columns.

    Returns:
        The rows by key, or ``None`` if two rows share a key.
    """
    index: dict[tuple[str, ...], Row] = {}
    for row in rows:
        k = key_of(row, key)
        if k in index:
            return None
        index[k] = row
    return index


def compare_file(
    name: str,
    baseline: Sequence[Row],
    candidate: Sequence[Row],
    rule: rules.FileRule,
    tolerance: float,
) -> FileComparison:
    """
    Compare the rows of one file.

    Rows are matched by the rule's key. Without a key, when a key column is
    missing, or when a key is not unique, the rows are compared as multisets.

    Parameters:
        name: the file name.
        baseline: the baseline's rows.
        candidate: the candidate's rows.
        rule: the file's rule.
        tolerance: the numeric tolerance.

    Returns:
        The comparison.
    """
    columns_baseline = columns_of(baseline)
    columns_candidate = columns_of(candidate)
    common = [c for c in columns_baseline if c in columns_candidate]
    only_columns_baseline = tuple(
        c for c in columns_baseline if c not in columns_candidate
    )
    only_columns_candidate = tuple(
        c for c in columns_candidate if c not in columns_baseline
    )

    missing_keys = [k for k in rule.key if k not in common]
    has_key = bool(rule.key) and not missing_keys
    index_baseline = index_by_key(baseline, rule.key) if has_key else None
    index_candidate = index_by_key(candidate, rule.key) if has_key else None
    changed: Counter[str] = Counter()
    examples: dict[str, CellExample] = {}
    unkeyed = None
    if index_baseline is not None and index_candidate is not None:
        keys_baseline = set(index_baseline)
        keys_candidate = set(index_candidate)
        only_baseline = len(keys_baseline - keys_candidate)
        only_candidate = len(keys_candidate - keys_baseline)
        for k in sorted(keys_baseline & keys_candidate):
            row_baseline, row_candidate = index_baseline[k], index_candidate[k]
            for column in common:
                set_like = column in rule.set_columns
                a = normalise(row_baseline.get(column), set_like=set_like)
                b = normalise(row_candidate.get(column), set_like=set_like)
                if not values_equal(a, b, tolerance):
                    changed[column] += 1
                    examples.setdefault(
                        column,
                        CellExample(
                            key=k,
                            baseline=row_baseline.get(column),
                            candidate=row_candidate.get(column),
                        ),
                    )
    else:
        if not rule.key:
            unkeyed = "the file has no natural key"
        elif missing_keys:
            unkeyed = f"the key column {', '.join(missing_keys)} is not on both sides"
        else:
            unkeyed = f"the key {', '.join(rule.key)} is not unique"
        only_baseline, only_candidate = compare_multisets(
            baseline, candidate, common, rule, tolerance
        )

    differs = (
        only_baseline
        or only_candidate
        or only_columns_baseline
        or only_columns_candidate
        or changed
        or len(baseline) != len(candidate)
    )
    return FileComparison(
        name=name,
        verdict=Verdict.DIFFERS if differs else Verdict.SAME,
        rows=(len(baseline), len(candidate)),
        only_baseline=only_baseline,
        only_candidate=only_candidate,
        columns_only_baseline=only_columns_baseline,
        columns_only_candidate=only_columns_candidate,
        changed_cells=dict(changed),
        examples=examples,
        unkeyed=unkeyed,
    )


def compare_multisets(
    baseline: Sequence[Row],
    candidate: Sequence[Row],
    columns: list[str],
    rule: rules.FileRule,
    tolerance: float,
) -> tuple[int, int]:
    """
    Compare rows as multisets, regardless of their order.

    Rows that are exactly equal once normalised are paired first; the rest are
    then paired when every value is equal within the tolerance.

    Parameters:
        baseline: the baseline's rows.
        candidate: the candidate's rows.
        columns: the columns to compare.
        rule: the file's rule, for its set-like columns.
        tolerance: the numeric tolerance.

    Returns:
        The number of rows found only in the baseline, and only in the
        candidate.
    """

    def normalised(row: Row) -> tuple[Hashable, ...]:
        return tuple(
            normalise(row.get(c), set_like=c in rule.set_columns) for c in columns
        )

    counts_baseline = Counter(normalised(row) for row in baseline)
    counts_candidate = Counter(normalised(row) for row in candidate)
    left = list((counts_baseline - counts_candidate).elements())
    right = list((counts_candidate - counts_baseline).elements())
    unmatched: list[tuple[Hashable, ...]] = []
    for row in left:
        match = next(
            (
                i
                for i, other in enumerate(right)
                if all(
                    values_equal(a, b, tolerance)
                    for a, b in zip(row, other, strict=True)
                )
            ),
            None,
        )
        if match is None:
            unmatched.append(row)
        else:
            del right[match]
    return len(unmatched), len(right)


def compare_scores(
    baseline: Sequence[Row], candidate: Sequence[Row], tolerance: float
) -> tuple[ScoreChange, ...]:
    """
    List the scores whose normalized value changed.

    Parameters:
        baseline: the baseline's ``neighborhood_overall_scores.csv`` rows.
        candidate: the candidate's rows.
        tolerance: the numeric tolerance.

    Returns:
        The changed scores, by score identifier; empty if none changed.
    """
    scores_baseline = {str(r.get(SCORE_KEY)): r.get(SCORE_VALUE) for r in baseline}
    scores_candidate = {str(r.get(SCORE_KEY)): r.get(SCORE_VALUE) for r in candidate}
    changes = []
    for score_id in sorted(scores_baseline.keys() | scores_candidate.keys()):
        a = normalise(scores_baseline.get(score_id))
        b = normalise(scores_candidate.get(score_id))
        if not values_equal(a, b, tolerance):
            changes.append(ScoreChange(score_id=score_id, baseline=a, candidate=b))
    return tuple(changes)


def missing_file(
    name: str,
    baseline: pathlib.Path,
    candidate: pathlib.Path,
    names_baseline: set[str],
) -> FileComparison:
    """
    Report a file found in one folder only, with its rows on that side.

    Parameters:
        name: the file name.
        baseline: the baseline export folder.
        candidate: the candidate export folder.
        names_baseline: the files of the baseline folder.

    Returns:
        A ``MISSING`` comparison, or ``ERROR`` if the file cannot be read.
    """
    side = "baseline" if name in names_baseline else "candidate"
    try:
        count = len(load_rows((baseline if side == "baseline" else candidate) / name))
    except ParseError as e:
        return FileComparison(name=name, verdict=Verdict.ERROR, error=str(e))
    return FileComparison(
        name=name,
        verdict=Verdict.MISSING,
        rows=(count, 0) if side == "baseline" else (0, count),
        only_in=side,
    )


def compare_folders(
    baseline: pathlib.Path,
    candidate: pathlib.Path,
    tolerance: float = rules.DEFAULT_TOLERANCE,
) -> FolderComparison:
    """
    Compare every CSV and GeoJSON file of two export folders.

    Parameters:
        baseline: the baseline export folder.
        candidate: the candidate export folder.
        tolerance: the numeric tolerance.

    Returns:
        The comparison of every file found in either folder; other files (such
        as Shapefile parts) are listed as not compared.
    """
    names_baseline = {p.name for p in baseline.iterdir() if p.is_file()}
    names_candidate = {p.name for p in candidate.iterdir() if p.is_file()}
    names = sorted(names_baseline | names_candidate)
    compared = [n for n in names if pathlib.Path(n).suffix in rules.COMPARED_SUFFIXES]
    not_compared = tuple(n for n in names if n not in compared)

    files: list[FileComparison] = []
    loaded: dict[str, tuple[Sequence[Row], Sequence[Row]]] = {}
    for name in compared:
        if name not in names_candidate or name not in names_baseline:
            files.append(missing_file(name, baseline, candidate, names_baseline))
            continue
        try:
            rows_baseline = load_rows(baseline / name)
            rows_candidate = load_rows(candidate / name)
        except ParseError as e:
            files.append(FileComparison(name=name, verdict=Verdict.ERROR, error=str(e)))
            continue
        loaded[name] = (rows_baseline, rows_candidate)
        files.append(
            compare_file(
                name, rows_baseline, rows_candidate, rules.rule_for(name), tolerance
            )
        )

    scores = (
        compare_scores(*loaded[SCORES_FILE], tolerance)
        if SCORES_FILE in loaded
        else None
    )
    return FolderComparison(
        files=tuple(files), not_compared=not_compared, scores=scores
    )
