"""Test reading the cities."""

import pathlib

import pytest

from bna.bench import cities

INTEGRATION = pathlib.Path(__file__).resolve().parents[3] / "integration"
CITY_FILES = sorted(INTEGRATION.glob("e2e-cities*.csv"))


def test_the_integration_files_exist() -> None:
    """Ensure the parametrised tests below have files to read."""
    assert len(CITY_FILES) >= 6


@pytest.mark.parametrize("csv_file", CITY_FILES, ids=lambda p: p.name)
def test_every_integration_file_reads(csv_file: pathlib.Path) -> None:
    """Ensure the integration files read as they are, extra columns ignored."""
    corpus = cities.read_cities(csv_file)
    assert corpus
    for city in corpus:
        assert city.country
        assert city.city
        assert city.region
        assert city.fips_code
        assert city.slug


def test_names_with_spaces_accents_and_apostrophes() -> None:
    """Ensure special characters survive, and slugs are plain."""
    corpus = cities.read_cities(INTEGRATION / "e2e-cities.csv")
    by_name = {c.city: c for c in corpus}
    assert by_name["cañon city"].fips_code == "0811810"
    assert by_name["chambéry"].slug == "chambery-rhone-alpes-france"
    assert by_name["ancienne-lorette"].region == "québec"


def test_empty_region_falls_back_to_the_country(tmp_path: pathlib.Path) -> None:
    """Ensure an empty region becomes the country, as in bna-batch."""
    csv_file = tmp_path / "cities.csv"
    csv_file.write_text("country,region,city,fips_code\nspain,,valencia,\n")
    [city] = cities.read_cities(csv_file)
    assert city == cities.City("spain", "valencia", "spain", "0000000")


def test_missing_file(tmp_path: pathlib.Path) -> None:
    """Ensure a missing file is an error naming it."""
    with pytest.raises(cities.CitiesError, match=r"nowhere\.csv"):
        cities.read_cities(tmp_path / "nowhere.csv")


def test_missing_column(tmp_path: pathlib.Path) -> None:
    """Ensure a missing column is an error naming the file and the column."""
    csv_file = tmp_path / "cities.csv"
    csv_file.write_text("country,city,region\nspain,valencia,valencia\n")
    with pytest.raises(cities.CitiesError, match=r"cities\.csv.*fips_code"):
        cities.read_cities(csv_file)


def test_no_city(tmp_path: pathlib.Path) -> None:
    """Ensure a file with a header only is an error."""
    csv_file = tmp_path / "cities.csv"
    csv_file.write_text("country,region,city,fips_code\n")
    with pytest.raises(cities.CitiesError, match="no city"):
        cities.read_cities(csv_file)


def test_single_city_from_command_line_values() -> None:
    """Ensure one city given as for ``bna run`` builds like a CSV row."""
    city = cities.make_city("united states", "santa rosa", "new mexico", "3570670")
    assert city.arguments() == ["united states", "santa rosa", "new mexico", "3570670"]
    assert city.slug == "santa-rosa-new-mexico-united-states"
    assert cities.make_city("spain", "valencia").arguments() == [
        "spain",
        "valencia",
        "spain",
        "0000000",
    ]
