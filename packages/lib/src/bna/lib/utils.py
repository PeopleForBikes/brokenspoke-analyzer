"""Define utility functions."""

import gzip
import hashlib
import pathlib
import typing
import zipfile
from enum import Enum

import geopandas as gpd
import pycountry
from loguru import logger
from slugify import slugify

from bna.lib import constant

# WGS 84 / Pseudo-Mercator -- Spherical Mercator.
# https://epsg.io/3857
PSEUDO_MERCATOR_CRS = "EPSG:3857"


class PolygonFormat(Enum):
    """Represent the available polygon formats from polygons.openstreetmap.fr."""

    WKT = "get_wkt.py"
    GEOJSON = "get_geojson.py"
    POLY = "get_poly.py"


def unzip(
    zip_file: pathlib.Path,
    output_dir: pathlib.Path,
    *,
    delete_after: bool | None = True,
) -> None:
    """
    Unzip an archive into a specific directory.

    Parameters
    ----------
    zip_file : pathlib.Path
        The archive to extract. It may be a symlink: the archive is read through
        it.
    output_dir : pathlib.Path
        The existing directory to extract the archive into.
    delete_after : bool | None
        Whether to delete ``zip_file`` once extracted. A symlink is removed
        itself and its target is left untouched.

    Raises
    ------
    FileNotFoundError
        If ``zip_file`` or ``output_dir`` does not exist.
    zipfile.BadZipFile
        If ``zip_file`` is not a valid or complete zip archive. It is left in
        place, whatever ``delete_after`` says.

    Examples
    --------
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     root = pathlib.Path(tmp)
    ...     archive = root / "archive.zip"
    ...     with zipfile.ZipFile(archive, "w") as z:
    ...         z.writestr("hello.txt", "hello")
    ...     link = root / "link.zip"
    ...     link.symlink_to(archive)
    ...     unzip(link, root)
    ...     print((root / "hello.txt").read_text(), archive.exists(), link.exists())
    hello True False
    """
    # Decompress it. Only read through the resolved path: deleting it would
    # delete the target of a symlink.
    with zipfile.ZipFile(zip_file.resolve(strict=True)) as zipped:
        zipped.extractall(output_dir.resolve(strict=True))

    # Delete the archive, never what it links to.
    if delete_after:
        zip_file.unlink()


def gunzip(
    gzip_file: pathlib.Path,
    target: pathlib.Path,
    *,
    delete_after: bool | None = True,
) -> None:
    """
    Gunzip a file into a specific target.

    Parameters
    ----------
    gzip_file : pathlib.Path
        The file to decompress. It may be a symlink: the file is read through
        it.
    target : pathlib.Path
        The file to write the decompressed content to.
    delete_after : bool | None
        Whether to delete ``gzip_file`` once decompressed. A symlink is removed
        itself and its target is left untouched. ``gzip_file`` is kept when the
        decompressed content cannot be written, and always deleted when it is
        not a valid gzip file.

    Raises
    ------
    FileNotFoundError
        If ``gzip_file`` does not exist.
    RuntimeError
        If ``gzip_file`` is not a valid or complete gzip file. When it is a
        symlink, the message names the corrupt target, which must be deleted
        before downloading it again.
    OSError
        If the decompressed content cannot be written to ``target``.

    Examples
    --------
    >>> import tempfile
    >>> with tempfile.TemporaryDirectory() as tmp:
    ...     root = pathlib.Path(tmp)
    ...     archive = root / "hello.txt.gz"
    ...     _ = archive.write_bytes(gzip.compress(b"hello"))
    ...     link = root / "link.txt.gz"
    ...     link.symlink_to(archive)
    ...     gunzip(link, root / "hello.txt")
    ...     print((root / "hello.txt").read_text(), archive.exists(), link.exists())
    hello True False
    """
    # Decompress it. Only read through the resolved path: deleting it would
    # delete the target of a symlink.
    source = gzip_file.resolve(strict=True)
    logger.debug(f"Decompressing {gzip_file} to {target}")
    try:
        with gzip.open(source, "rb") as f:
            content = f.read()
    except (gzip.BadGzipFile, EOFError) as e:
        error = (
            "Bad Gzip file" if isinstance(e, gzip.BadGzipFile) else "End of file error"
        )
        # A corrupt file is useless: delete it so that the next run downloads it
        # again. A link is deleted, but never its target, which may live in a
        # shared or read-only cache: the user must delete it. Otherwise the next
        # run would find it in the cache and link it again.
        if gzip_file.is_symlink():
            hint = "Delete it, then download it again."
        else:
            hint = "Try downloading it again."
        gzip_file.unlink()
        raise RuntimeError(f"{error}: {source}. {hint}") from e

    # Write the content before deleting the archive: if writing fails, the
    # archive is still there to try again.
    target.resolve().write_bytes(content)

    # Delete the archive, never what it links to.
    if delete_after:
        gzip_file.unlink()


def file_checksum_ok(osm_file: pathlib.Path, osm_file_md5: pathlib.Path) -> bool:
    """Validate a file checksum."""
    buf_size = 65536
    hash_size = 32  # 128 bit MD5 hash
    md5 = hashlib.md5(usedforsecurity=False)

    with osm_file.open("rb") as f:
        while data := f.read(buf_size):
            md5.update(data)

    checksum = osm_file_md5.read_text()[:hash_size]

    return md5.hexdigest() == checksum


def prepare_census_blocks(tabblk_file: pathlib.Path, output_dir: pathlib.Path) -> None:
    """Prepare the census block files to match our naming convention."""
    # Unzip it.
    output_dir = output_dir.resolve()
    unzip(tabblk_file, output_dir, delete_after=False)

    # Rename the tabulation block files to "population".
    # But keep the original archive.
    for file in output_dir.glob(f"{tabblk_file.stem}.*"):
        if file.name != tabblk_file.name:
            file.rename(output_dir / f"population{file.suffix}")


def normalize_unicode_name(value: str, separator: str = " ") -> str:
    """
    Normalize unicode names.

    Examples:
        >>> normalize_unicode_name("Québec")
        quebec

        >>> normalize_unicode_name("Cañon City")
        canon city
    """
    return slugify(value, save_order=True, separator=separator)


def prepare_environment(
    city: str,
    state: str,
    country: str,
    city_fips: str,
    state_fips: str,
    state_abbrev: str,
    run_import_jobs: str,
) -> typing.Mapping[str, str]:
    """
    Prepare the environment variables required by the modular BNA.

    Example:
        >>> d = prepare_environment(
        >>>     "washington", "district of columbia", "usa", "1150000", "11", "DC", "1"
        >>> )
        >>> assert d == {
        >>>    "BNA_CITY_FIPS": "1150000",
        >>>    "BNA_CITY": "washington",
        >>>    "BNA_COUNTRY": "usa",
        >>>    "BNA_FULL_STATE": "district of columbia",
        >>>    "BNA_SHORT_STATE": "dc",
        >>>    "BNA_STATE_FIPS": "11",
        >>>    "CENSUS_YEAR": "2019",
        >>>    "NB_COUNTRY": "usa",
        >>>    "NB_INPUT_SRID": "4326",
        >>>    "PFB_CITY_FIPS": "1150000",
        >>>    "PFB_STATE_FIPS": "11",
        >>>    "PFB_STATE": "dc",
        >>>    "RUN_IMPORT_JOBS": "1",
        >>> }
    """
    normalized_city_fips = f"{city_fips:07}"
    normalized_state_abbrev = state_abbrev.lower()
    normalized_state_fips = str(state_fips)
    return {
        "BNA_CITY_FIPS": normalized_city_fips,
        "BNA_CITY": city,
        "BNA_COUNTRY": country,
        "BNA_FULL_STATE": state,
        "BNA_SHORT_STATE": normalized_state_abbrev,
        "BNA_STATE_FIPS": normalized_state_fips,
        "CENSUS_YEAR": "2019",
        "NB_COUNTRY": country,
        "NB_INPUT_SRID": "4326",
        "PFB_CITY_FIPS": normalized_city_fips,
        "PFB_STATE_FIPS": normalized_state_fips,
        "PFB_STATE": normalized_state_abbrev,
        "RUN_IMPORT_JOBS": run_import_jobs,
    }


def prepare_city_inputs(
    country: str,
    city: str,
    state: str,
    root: pathlib.Path | None = None,
) -> tuple[pathlib.Path, pathlib.Path, pathlib.Path]:
    """
    Prepare the directories and files that will be used to perform the analysis.

    :returns: a tuple containing the input directory created for the city, the
        boundary file and the OSM file.
    """
    # Normalize the name.
    normalized_city_name = slugify(f"{city} {state} {country}")
    logger.debug(f"{normalized_city_name=}")

    # Prepare the directory structure.
    if not root:
        root = pathlib.Path("./data")
    city_dir = root.resolve(strict=True) / normalized_city_name
    city_data_file = city_dir / normalized_city_name
    city_osm_file = city_data_file.with_suffix(".osm")
    city_boundary_file = city_data_file.with_suffix(".shp")

    city_dir.mkdir(parents=True, exist_ok=True)

    return (city_dir, city_boundary_file, city_osm_file)


def get_srid(shapefile: pathlib.Path) -> int:
    """Get the SRID of a shapefile."""
    gdf = gpd.read_file(shapefile.resolve(strict=True))
    utm = gdf.estimate_utm_crs()
    return int(str(utm.to_string()[5:]))


def normalize_country_name(country: str) -> str:
    """
    Normalize the country name.

    The main goal of this function is to normalize the name of the United States
    of America. Since the country can have 3 names, it can be confusing. As per
    the BNA guidelines, the name of this country must be "united states".

    Examples:
        >>> normalize_country_name("US")
        united states

        >>> normalize_country_name("USA")
        united states

        >>> normalize_country_name("France")
        France

    """
    if is_usa(country):
        return "united states"
    return country


def is_usa(country: str) -> bool:
    """
    Return True if the country name is an alias of the USA.

    Examples:
        >>> is_usa('US')
        True

        >>> is_usa('USA')
        True

        >>> is_usa('United States')
        True

        >>> is_usa('France')
        False

    """
    return country.upper() in ["US", "USA", "UNITED STATES"]


def city_speed_limit_override(
    country: str,
    city_speed_limit: int | None = None,
) -> str | None:
    """
    Return the city speed limit to store instead of the US speed limit data.

    US cities fall back on the city and state speed limit data, so they only
    get an override when one is given. Non-US cities have no such data: they
    default to ``DEFAULT_CITY_SPEED_LIMIT``.

    Parameters
    ----------
    country : str
        The country of the city.
    city_speed_limit : int | None
        The city speed limit (in mph) given by the user, if any.

    Returns
    -------
    str | None
        The speed limit to pass as ``city_speed_limit_override`` to the
        ingestor, or ``None`` to use the US speed limit data.

    Examples:
        >>> city_speed_limit_override("Australia")
        '30'

        >>> city_speed_limit_override("Australia", 25)
        '25'

        >>> city_speed_limit_override("USA") is None
        True

        >>> city_speed_limit_override("United States", 25)
        '25'

    """
    if city_speed_limit is None and not is_usa(country):
        city_speed_limit = constant.DEFAULT_CITY_SPEED_LIMIT
    return str(city_speed_limit) if city_speed_limit is not None else None


def country_iso_alpha3(country: str) -> str | None:
    """
    Return the ISO 3166-1 alpha-3 code of a country.

    The country name is matched loosely, so it does not need to be exact.

    Parameters:
        country: name of the country

    Returns:
        The alpha-3 code of the best match, or `None` if no country matches.

    Examples:
        >>> country_iso_alpha3("France")
        'FRA'

        >>> country_iso_alpha3("atlantis") is None
        True
    """
    try:
        return pycountry.countries.search_fuzzy(country)[0].alpha_3
    except LookupError:
        return None
