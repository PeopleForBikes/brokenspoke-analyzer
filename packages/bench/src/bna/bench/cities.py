"""Read the cities a bench run compares."""

import csv
import dataclasses
lazy import pathlib

from bna.lib import constant
lazy from bna.lib import utils
lazy from bna.lib.core import analysis

REQUIRED_COLUMNS = ("country", "region", "city", "fips_code")


class CitiesError(ValueError):
    """The cities cannot be read."""


@dataclasses.dataclass(frozen=True)
class City:
    """
    A city to analyse, as ``bna run`` takes it.

    Parameters:
        country: the country.
        city: the city.
        region: the region (state, province, …); the country when empty.
        fips_code: the US city FIPS code; ``"0"`` for non-US cities.
    """

    country: str
    city: str
    region: str | None = None
    fips_code: str = constant.DEFAULT_CITY_FIPS_CODE

    @property
    def slug(self) -> str:
        """
        Return the city's slug, the name of its input folder.

        Returns:
            The slug ``bna`` uses for the city.

        Examples:
            >>> City("united states", "santa rosa", "new mexico", "3570670").slug
            'santa-rosa-new-mexico-united-states'
        """
        return analysis.osmnx_query(self.country, self.city, self.region)[2]

    @property
    def label(self) -> str:
        """
        Return a readable name of the city.

        Returns:
            The city, region and country, separated by commas.

        Examples:
            >>> City("spain", "valencia", "valencia").label
            'valencia, valencia, spain'
        """
        return ", ".join(filter(None, (self.city, self.region, self.country)))

    def arguments(self) -> list[str]:
        """
        Return the positional arguments of ``bna prepare`` and ``bna import all``.

        Returns:
            The country, the city, the region and the FIPS code.

        Examples:
            >>> City("united states", "santa rosa", "new mexico", "3570670").arguments()
            ['united states', 'santa rosa', 'new mexico', '3570670']
        """
        return [self.country, self.city, self.region or self.country, self.fips_code]


def make_city(
    country: str,
    city: str,
    region: str | None = None,
    fips_code: str | None = None,
) -> City:
    """
    Build a city from command line values.

    The country is normalised as ``bna prepare`` does (``usa`` and ``us`` become
    ``united states``), so that the city's slug matches the folder ``bna prepare``
    fills; an empty region falls back to the country, as in ``bna-batch``.

    Parameters:
        country: the country.
        city: the city.
        region: the region.
        fips_code: the US city FIPS code.

    Returns:
        The city.

    Examples:
        >>> make_city("spain", "valencia")
        City(country='spain', city='valencia', region='spain', fips_code='0000000')
        >>> make_city("usa", "santa rosa", "new mexico", "3570670").slug
        'santa-rosa-new-mexico-united-states'
    """
    country = utils.normalize_country_name(country)
    return City(
        country=country,
        city=city,
        region=region or country,
        fips_code=fips_code or constant.DEFAULT_CITY_FIPS_CODE,
    )


def read_cities(csv_file: pathlib.Path) -> list[City]:
    """
    Read the cities of a CSV file.

    The file needs the columns ``country``, ``region``, ``city`` and
    ``fips_code``; other columns are ignored, so the
    ``integration/e2e-cities-*.csv`` files can be used as they are.

    Parameters:
        csv_file: the CSV file.

    Returns:
        The cities, in the order of the file.

    Raises:
        CitiesError: the file cannot be read, lacks a required column, or holds
            no city.
    """
    try:
        with csv_file.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            missing = [
                c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])
            ]
            if missing:
                raise CitiesError(
                    f"{csv_file}: missing column(s) {', '.join(missing)}; "
                    f"required: {', '.join(REQUIRED_COLUMNS)}"
                )
            cities = [
                make_city(
                    country=row["country"],
                    city=row["city"],
                    region=row["region"],
                    fips_code=row["fips_code"],
                )
                for row in reader
            ]
    except OSError as e:
        raise CitiesError(f"{csv_file}: cannot be read: {e.strerror}") from e
    if not cities:
        raise CitiesError(f"{csv_file}: holds no city")
    return cities
