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
