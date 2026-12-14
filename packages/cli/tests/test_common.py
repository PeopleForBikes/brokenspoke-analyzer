"""Test the values shared amongst the CLI modules."""

import pytest
import typer

from bna.cli import common


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("0", "0000000", id="non-US city"),
        pytest.param("123456", "0123456", id="6 digits"),
        pytest.param("3570670", "3570670", id="7 digits"),
    ],
)
def test_normalize_fips_code_pads_to_7_digits(value: str, expected: str) -> None:
    """Ensure a FIPS code is left-padded with zeros to 7 digits."""
    assert common.normalize_fips_code(value) == expected


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("", id="empty"),
        pytest.param("12a4", id="letter"),
        pytest.param("-1", id="negative"),
        pytest.param(" 123", id="whitespace"),
        pytest.param("١٢", id="non-ASCII digits"),
        pytest.param("12345678", id="8 digits"),
    ],
)
def test_normalize_fips_code_rejects_invalid_codes(value: str) -> None:
    """Ensure a FIPS code that is not 1 to 7 ASCII digits is refused."""
    with pytest.raises(
        typer.BadParameter,
        match=f"^FIPS code must be at most 7 digits, got {value!r}$",
    ):
        common.normalize_fips_code(value)


@pytest.mark.parametrize(
    ("country", "fips_code"),
    [
        pytest.param("australia", "0", id="0"),
        pytest.param("australia", "0000000", id="default code"),
        pytest.param("australia", "1", id="other code"),
        pytest.param("france", "75056", id="another country"),
    ],
)
def test_resolve_fips_code_resets_non_us_cities(country: str, fips_code: str) -> None:
    """Ensure a non-US city always gets the default FIPS code."""
    resolved = common.resolve_fips_code(country, "region", fips_code)
    assert resolved == common.DEFAULT_CITY_FIPS_CODE


@pytest.mark.parametrize(
    ("country", "fips_code", "expected"),
    [
        pytest.param("usa", "423620", "0423620", id="6 digits"),
        pytest.param("US", "3570670", "3570670", id="7 digits"),
        pytest.param("united states", "0423620", "0423620", id="leading zero"),
    ],
)
def test_resolve_fips_code_pads_us_cities(
    country: str, fips_code: str, expected: str
) -> None:
    """Ensure a US city keeps its FIPS code, left-padded with zeros to 7 digits."""
    assert common.resolve_fips_code(country, "arizona", fips_code) == expected


@pytest.mark.parametrize(
    ("region", "fips_code"),
    [
        pytest.param("new mexico", "0", id="0"),
        pytest.param("new mexico", common.DEFAULT_CITY_FIPS_CODE, id="default code"),
        pytest.param(None, "3570670", id="no region"),
        pytest.param("", "3570670", id="empty region"),
    ],
)
def test_resolve_fips_code_requires_the_code_of_us_cities(
    region: str | None, fips_code: str
) -> None:
    """Ensure a US city without a region or a FIPS code of its own is refused."""
    with pytest.raises(
        ValueError,
        match=r"^`state` and `fips_code` are required for US cities$",
    ):
        common.resolve_fips_code("usa", region, fips_code)


def test_resolve_fips_code_rejects_an_invalid_us_code() -> None:
    """Ensure a US city's FIPS code that is not 1 to 7 digits is refused."""
    with pytest.raises(typer.BadParameter):
        common.resolve_fips_code("usa", "new mexico", "12a4")
