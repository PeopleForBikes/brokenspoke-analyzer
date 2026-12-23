"""Test the values shared amongst the CLI modules."""

from unittest.mock import MagicMock

import click
import pytest
import typer
from typer.testing import CliRunner

from bna.cli import common


@pytest.fixture
def ctx() -> typer.Context:
    ctx = MagicMock(spec=typer.Context)
    ctx.params = {}
    return ctx


@pytest.fixture
def mock_logger(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    logger = MagicMock()
    monkeypatch.setattr(common, "logger", logger)
    return logger


# Direct region validation.


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param("region name", id="region"),
    ],
)
def test_validate_region_is_optional_for_non_us_cities(
    value: str | None,
) -> None:
    """Ensure a non-US city keeps its region, or lack thereof, untouched."""
    assert common.validate_region("france", value) == value


@pytest.mark.parametrize(
    "country",
    [
        pytest.param("usa", id="usa"),
        pytest.param("US", id="US"),
        pytest.param("United States of America", id="country alias"),
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
    ],
)
def test_validate_region_requires_a_state_for_us_cities(
    country: str, value: str | None
) -> None:
    """Ensure a US city without a state is refused."""
    with pytest.raises(
        ValueError,
        match=r"^the state is required for US cities$",
    ):
        common.validate_region(country, value)


@pytest.mark.parametrize(
    ("country", "value"),
    [
        pytest.param("usa", "texas", id="usa"),
        pytest.param("US", "New Mexico", id="US"),
        pytest.param(
            "united states",
            "district of columbia",
            id="district of columbia",
        ),
        pytest.param("United States of America", "Arizona", id="country alias"),
    ],
)
def test_validate_region_accepts_valid_us_states(country: str, value: str) -> None:
    """Ensure a US city keeps a valid state name as given."""
    assert common.validate_region(country, value) == value


def test_validate_region_rejects_unknown_us_states() -> None:
    """Ensure a US city with an unknown state is refused."""
    with pytest.raises(
        ValueError,
        match=r"^cannot find state: atlantis$",
    ):
        common.validate_region("usa", "atlantis")


# Direct FIPS code resolution.


@pytest.mark.parametrize(
    ("country", "value"),
    [
        pytest.param("australia", "0", id="0"),
        pytest.param("australia", "0000000", id="default code"),
        pytest.param("france", "", id="empty"),
        pytest.param("france", "0000000", id="another default code"),
    ],
)
@pytest.mark.parametrize(
    "region",
    [
        pytest.param(None, id="no region"),
        pytest.param("region name", id="region"),
    ],
)
def test_resolve_fips_code_keeps_default_for_non_us_cities(
    mock_logger: MagicMock, country: str, region: str | None, value: str
) -> None:
    """Ensure a non-US city with a default-equivalent code is left alone silently."""
    assert (
        common.resolve_fips_code(country, region, value)
        == common.DEFAULT_CITY_FIPS_CODE
    )
    mock_logger.warning.assert_not_called()


@pytest.mark.parametrize(
    ("country", "fips_code"),
    [
        pytest.param("australia", "1", id="other code"),
        pytest.param("australia", "3570670", id="US-looking code"),
        pytest.param("france", "75056", id="another country"),
        pytest.param("france", "-1", id="negative"),
        pytest.param("france", "abcdefg", id="letters"),
    ],
)
@pytest.mark.parametrize(
    "region",
    [
        pytest.param(None, id="no region"),
        pytest.param("region name", id="region"),
    ],
)
def test_resolve_fips_code_resets_non_us_cities(
    mock_logger: MagicMock,
    country: str,
    region: str | None,
    fips_code: str,
) -> None:
    """Ensure a non-US city always gets the default FIPS code, with a warning."""
    resolved = common.resolve_fips_code(country, region, fips_code)
    assert resolved == common.DEFAULT_CITY_FIPS_CODE
    mock_logger.warning.assert_called_once()
    message = mock_logger.warning.call_args.args[0]
    assert "fips_code only applies to US cities" in message


@pytest.mark.parametrize(
    ("country", "region", "value", "expected"),
    [
        pytest.param("usa", "new mexico", "3570670", "3570670", id="7 digits"),
        pytest.param("USA", "new mexico", "3570670", "3570670", id="USA"),
        pytest.param("US", "new mexico", "3570670", "3570670", id="US"),
        pytest.param(
            "united states", "arizona", "0423620", "0423620", id="leading zero"
        ),
        pytest.param("usa", "arizona", "423620", "0423620", id="6 digits"),
        pytest.param(
            "united states",
            "district of columbia",
            "1100001",
            "1100001",
            id="district of columbia",
        ),
    ],
)
def test_resolve_fips_code_pads_us_cities(
    mock_logger: MagicMock,
    country: str,
    region: str,
    value: str,
    expected: str,
) -> None:
    """Ensure a US city keeps its FIPS code, left-padded with zeros to 7 digits."""
    assert common.resolve_fips_code(country, region, value) == expected
    mock_logger.warning.assert_not_called()


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("0", id="0"),
        pytest.param("0000000", id="default code"),
        pytest.param("", id="empty"),
    ],
)
def test_resolve_fips_code_requires_the_code_of_us_cities(
    mock_logger: MagicMock, value: str
) -> None:
    """Ensure a US city with a default-equivalent FIPS code is refused."""
    with pytest.raises(
        ValueError,
        match=r"^a FIPS code is required for US cities$",
    ):
        common.resolve_fips_code("usa", "new mexico", value)
    mock_logger.warning.assert_not_called()


@pytest.mark.parametrize(
    "region",
    [
        pytest.param(None, id="no region"),
        pytest.param("", id="empty region"),
    ],
)
def test_resolve_fips_code_requires_a_region_for_us_cities(
    region: str | None,
) -> None:
    """Ensure a US city without a region is refused."""
    with pytest.raises(
        ValueError,
        match=r"^no 'state' was provided$",
    ):
        common.resolve_fips_code("usa", region, "3570670")


def test_resolve_fips_code_rejects_an_unknown_state() -> None:
    """Ensure a US city with an unknown state is refused."""
    with pytest.raises(
        ValueError,
        match=r"^cannot find state: atlantis$",
    ):
        common.resolve_fips_code("usa", "atlantis", "3570670")


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("-1", id="negative"),
        pytest.param("12a4", id="letters"),
        pytest.param(" 123", id="whitespace"),
        pytest.param("\u0661\u0662", id="non-ASCII digits"),
        pytest.param("12345678", id="8 digits"),
        pytest.param("35706700", id="8 digits matching state"),
        pytest.param("35abcde", id="letters matching state"),
        pytest.param("35-7067", id="punctuation"),
        pytest.param("3570 67", id="inner whitespace"),
    ],
)
def test_resolve_fips_code_rejects_invalid_us_codes(value: str) -> None:
    """Ensure a US FIPS code that is not 1 to 7 ASCII digits is refused."""
    with pytest.raises(
        ValueError,
        match=f"^FIPS code must be 1 to 7 digits, got {value!r}$",
    ):
        common.resolve_fips_code("usa", "new mexico", value)


@pytest.mark.parametrize(
    ("region", "value", "prefix", "state_fips", "state_abbrev"),
    [
        pytest.param(
            "arizona", "3570670", "35", "04", "AZ", id="New Mexico code in Arizona"
        ),
        pytest.param(
            "new mexico", "0423620", "04", "35", "NM", id="Arizona code in New Mexico"
        ),
        pytest.param("new mexico", "3", "00", "35", "NM", id="padded 1 digit"),
        pytest.param("new mexico", "35", "00", "35", "NM", id="padded state code only"),
        pytest.param("new mexico", "350000", "03", "35", "NM", id="padded 6 digits"),
    ],
)
def test_resolve_fips_code_rejects_a_code_from_another_state(
    region: str, value: str, prefix: str, state_fips: str, state_abbrev: str
) -> None:
    """Ensure a US city's FIPS code must start with its state's FIPS code."""
    padded = value.zfill(7)
    with pytest.raises(
        ValueError,
        match=(
            f"^{padded!r} has state FIPS prefix {prefix!r}, "
            f"which does not match the {state_abbrev} prefix {state_fips!r}$"
        ),
    ):
        common.resolve_fips_code("usa", region, value)


# Typer CLI callbacks.


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param("region name", id="region"),
    ],
)
def test_region_is_optional_for_non_us_cities(
    ctx: typer.Context, value: str | None
) -> None:
    """Ensure a non-US city keeps its region, or lack thereof, untouched."""
    ctx.params = {"country": "france"}
    assert common._validate_region_from_cli(ctx, value) == value


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
    ],
)
def test_region_requires_a_state_for_us_cities(
    ctx: typer.Context, value: str | None
) -> None:
    """Ensure a US city without a state is refused."""
    ctx.params = {"country": "usa"}
    with pytest.raises(
        typer.BadParameter,
        match=r"^the state is required for US cities$",
    ):
        common._validate_region_from_cli(ctx, value)


@pytest.mark.parametrize(
    ("country", "value"),
    [
        pytest.param("usa", "texas", id="usa"),
        pytest.param("US", "New Mexico", id="US"),
        pytest.param(
            "united states",
            "district of columbia",
            id="district of columbia",
        ),
        pytest.param("United States of America", "Arizona", id="country alias"),
    ],
)
def test_region_accepts_valid_us_states(
    ctx: typer.Context, country: str, value: str
) -> None:
    """Ensure a US city keeps a valid state name as given."""
    ctx.params = {"country": country}
    assert common._validate_region_from_cli(ctx, value) == value


def test_region_rejects_unknown_us_states(ctx: typer.Context) -> None:
    """Ensure a US city with an unknown state is refused."""
    ctx.params = {"country": "usa"}
    with pytest.raises(
        typer.BadParameter,
        match=r"^cannot find state: atlantis$",
    ):
        common._validate_region_from_cli(ctx, "atlantis")


def test_region_needs_the_country_to_be_parsed_first(ctx: typer.Context) -> None:
    """Ensure the callback fails if `country` has not been processed yet."""
    ctx.params = {}
    with pytest.raises(KeyError, match="country"):
        common._validate_region_from_cli(ctx, "texas")


@pytest.mark.parametrize(
    ("country", "value"),
    [
        pytest.param("australia", "0000000", id="default code"),
        pytest.param("australia", "0", id="0"),
        pytest.param("france", "", id="empty"),
    ],
)
def test_fips_code_keeps_default_for_non_us_cities(
    ctx: typer.Context,
    mock_logger: MagicMock,
    country: str,
    value: str,
) -> None:
    """Ensure a non-US city with the default FIPS code is left alone silently."""
    ctx.params = {"country": country}
    assert (
        common._resolve_fips_code_from_cli(ctx, value) == common.DEFAULT_CITY_FIPS_CODE
    )
    mock_logger.warning.assert_not_called()


@pytest.mark.parametrize(
    ("country", "value"),
    [
        pytest.param("australia", "1", id="other code"),
        pytest.param("australia", "3570670", id="US-looking code"),
        pytest.param("france", "75056", id="another country"),
    ],
)
def test_fips_code_resets_non_us_cities(
    ctx: typer.Context,
    mock_logger: MagicMock,
    country: str,
    value: str,
) -> None:
    """Ensure a non-US city always gets the default FIPS code, with a warning."""
    ctx.params = {"country": country}
    assert (
        common._resolve_fips_code_from_cli(ctx, value) == common.DEFAULT_CITY_FIPS_CODE
    )
    mock_logger.warning.assert_called_once()
    message = mock_logger.warning.call_args.args[0]
    assert "fips_code only applies to US cities" in message


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("-1", id="negative"),
        pytest.param("abcdefg", id="letters"),
    ],
)
def test_fips_code_ignores_invalid_codes_for_non_us_cities(
    ctx: typer.Context,
    mock_logger: MagicMock,
    value: str,
) -> None:
    """Ensure a non-US city's invalid code is reset before it is validated."""
    ctx.params = {"country": "france"}
    assert (
        common._resolve_fips_code_from_cli(ctx, value) == common.DEFAULT_CITY_FIPS_CODE
    )
    mock_logger.warning.assert_called_once()


@pytest.mark.parametrize(
    ("country", "region", "value"),
    [
        pytest.param("usa", "new mexico", "3570670", id="usa"),
        pytest.param("US", "new mexico", "3570670", id="US"),
        pytest.param("united states", "arizona", "0423620", id="leading zero"),
        pytest.param("usa", "arizona", "423620", id="padded"),
        pytest.param(
            "united states",
            "district of columbia",
            "1100001",
            id="district of columbia",
        ),
    ],
)
def test_fips_code_accepts_valid_us_codes(
    ctx: typer.Context,
    mock_logger: MagicMock,
    country: str,
    region: str,
    value: str,
) -> None:
    """Ensure a US city keeps a FIPS code that matches its state."""
    ctx.params = {"country": country, "region": region}
    assert common._resolve_fips_code_from_cli(ctx, value) == value.zfill(7)
    mock_logger.warning.assert_not_called()


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("0", id="0"),
        pytest.param("0000000", id="default code"),
        pytest.param("", id="empty"),
    ],
)
def test_fips_code_requires_the_code_of_us_cities(
    ctx: typer.Context, value: str
) -> None:
    """Ensure a US city with a default-equivalent FIPS code is refused."""
    ctx.params = {"country": "usa", "region": "new mexico"}
    with pytest.raises(
        typer.BadParameter,
        match=r"^a FIPS code is required for US cities$",
    ):
        common._resolve_fips_code_from_cli(ctx, value)


@pytest.mark.parametrize(
    ("region", "value", "prefix", "state_fips", "state_abbrev"),
    [
        pytest.param(
            "arizona", "3570670", "35", "04", "AZ", id="New Mexico in Arizona"
        ),
        pytest.param(
            "new mexico", "0423620", "04", "35", "NM", id="Arizona in New Mexico"
        ),
        pytest.param("new mexico", "3", "00", "35", "NM", id="padded 1 digit"),
        pytest.param("new mexico", "35", "00", "35", "NM", id="padded state code only"),
        pytest.param("new mexico", "350000", "03", "35", "NM", id="padded 6 digits"),
    ],
)
def test_fips_code_rejects_a_code_from_another_state(
    ctx: typer.Context,
    region: str,
    value: str,
    prefix: str,
    state_fips: str,
    state_abbrev: str,
) -> None:
    """Ensure a US city's FIPS code must start with its state's FIPS code."""
    ctx.params = {"country": "usa", "region": region}
    padded = value.zfill(7)
    with pytest.raises(
        typer.BadParameter,
        match=(
            f"^{padded!r} has state FIPS prefix {prefix!r}, "
            f"which does not match the {state_abbrev} prefix {state_fips!r}$"
        ),
    ):
        common._resolve_fips_code_from_cli(ctx, value)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("-1", id="negative"),
        pytest.param("12a4", id="letters"),
        pytest.param(" 123", id="whitespace"),
        pytest.param("12345678", id="8 digits"),
    ],
)
def test_fips_code_checks_the_format_before_the_state(
    ctx: typer.Context, value: str
) -> None:
    """Ensure a malformed code is refused for its format, not for its state."""
    ctx.params = {"country": "usa", "region": "new mexico"}
    with pytest.raises(
        typer.BadParameter,
        match=f"^FIPS code must be 1 to 7 digits, got {value!r}$",
    ):
        common._resolve_fips_code_from_cli(ctx, value)


def test_fips_code_rejects_non_ascii_digits(ctx: typer.Context) -> None:
    """Ensure a FIPS code that matches its state only accepts ASCII digits."""
    ctx.params = {"country": "usa", "region": "new mexico"}
    # Arabic-Indic digits, which a plain \d would accept.
    value = "35\u0661\u0662\u0664\u0665\u0666"
    with pytest.raises(
        typer.BadParameter,
        match=f"^FIPS code must be 1 to 7 digits, got {value!r}$",
    ):
        common._resolve_fips_code_from_cli(ctx, value)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("35706700", id="8 digits"),
        pytest.param("35abcde", id="letters"),
        pytest.param("35-7067", id="punctuation"),
        pytest.param("3570 67", id="whitespace"),
    ],
)
def test_fips_code_rejects_invalid_us_codes(ctx: typer.Context, value: str) -> None:
    """Ensure a malformed code is refused."""
    ctx.params = {"country": "usa", "region": "new mexico"}
    with pytest.raises(
        typer.BadParameter,
        match=f"^FIPS code must be 1 to 7 digits, got {value!r}$",
    ):
        common._resolve_fips_code_from_cli(ctx, value)


def test_fips_code_converts_value_errors_to_bad_parameter(ctx: typer.Context) -> None:
    """Ensure a `ValueError` is reported as a CLI `BadParameter`."""
    ctx.params = {"country": "usa", "region": "new mexico"}
    with pytest.raises(typer.BadParameter) as exc_info:
        common._resolve_fips_code_from_cli(ctx, "12a4")
    assert isinstance(exc_info.value.__cause__, ValueError)


def test_fips_code_needs_the_country_to_be_parsed_first(ctx: typer.Context) -> None:
    """Ensure the callback fails if `country` has not been processed yet."""
    ctx.params = {}
    with pytest.raises(KeyError, match="country"):
        common._resolve_fips_code_from_cli(ctx, "3570670")


def test_fips_code_requires_the_region_for_us_cities(ctx: typer.Context) -> None:
    """Ensure the callback refuses a US city without a region."""
    ctx.params = {"country": "usa"}
    with pytest.raises(
        typer.BadParameter,
        match=r"^no 'state' was provided$",
    ):
        common._resolve_fips_code_from_cli(ctx, "3570670")


# Typer wiring and callback ordering.


app = typer.Typer()


@app.command()
def command(
    country: common.Country,
    region: common.Region = None,
    fips_code: common.FIPSCode = common.DEFAULT_CITY_FIPS_CODE,
) -> None:
    """Echo the country, region, and FIPS code after Typer callbacks."""
    typer.echo(f"{country}|{region}|{fips_code}")


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        pytest.param(
            ["US", "new mexico", "3570670"],
            "united states|new mexico|3570670",
            id="country alias",
        ),
        pytest.param(
            ["USA", "arizona", "423620"],
            "united states|arizona|0423620",
            id="padded code",
        ),
        pytest.param(
            ["france", "region name", "75056"],
            "france|region name|0000000",
            id="non-US city",
        ),
        pytest.param(
            ["france"],
            "france|None|0000000",
            id="non-US city without region",
        ),
    ],
)
def test_cli_callbacks_run_in_order(
    runner: CliRunner, args: list[str], expected: str
) -> None:
    """Ensure country parsing runs before region and FIPS validation."""
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert result.output == f"{expected}\n"


@pytest.mark.parametrize(
    ("args", "message"),
    [
        pytest.param(
            ["usa"],
            "the state is required for US cities",
            id="US city without region",
        ),
        pytest.param(
            ["usa", "atlantis", "3570670"],
            "cannot find state: atlantis",
            id="unknown state",
        ),
        pytest.param(
            ["usa", "new mexico", "0423620"],
            "does not match the NM prefix '35'",
            id="code from another state",
        ),
        pytest.param(
            ["usa", "new mexico", "3"],
            "'0000003' has state FIPS prefix '00'",
            id="padded code from another state",
        ),
        pytest.param(
            ["usa", "new mexico", "12a4"],
            "FIPS code must be 1 to 7 digits, got '12a4'",
            id="malformed code",
        ),
        pytest.param(
            ["usa", "new mexico", "0000000"],
            "a FIPS code is required for US cities",
            id="missing code",
        ),
    ],
)
def test_cli_callbacks_report_invalid_input(
    runner: CliRunner, args: list[str], message: str
) -> None:
    """Ensure invalid region and FIPS code inputs fail with a clear message."""
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert message in " ".join(click.unstyle(result.output).replace("│", " ").split())
