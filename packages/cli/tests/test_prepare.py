"""Test the prepare sub-command."""

from __future__ import annotations

import contextlib
import gzip
import hashlib
import math
import os
import zipfile
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
)

import geopandas
import numpy
import pytest
import rasterio
import shapely
from rasterio.transform import from_origin
from typer.testing import CliRunner

from bna.cli import (
    common,
    prepare,
    root,
)
from bna.lib import datastore
from bna.lib.core import (
    datasource,
    downloader,
)
from bna.lib.core import runner as core_runner

if TYPE_CHECKING:
    import pathlib
    from collections.abc import AsyncGenerator

runner = CliRunner()


class FakeStore:
    """Record the downloads instead of performing them."""

    instances: ClassVar[list[FakeStore]] = []

    def __init__(self, data_dir: pathlib.Path, *_: Any, **__: Any) -> None:
        self.data_dir = data_dir
        self.calls: list[str] = []
        FakeStore.instances.append(self)

    async def download_city_boundaries(self, **_: Any) -> None:
        self.calls.append("city_boundaries")

    def region_file(self) -> pathlib.Path:
        """Return the region file path this store hands out, as a cache would."""
        return self.data_dir.parent / "cache" / "osm" / "region.osm.pbf"

    async def download_osm_data(self, _session: Any, region: str) -> pathlib.Path:
        self.calls.append(f"osm_data:{region}")
        return self.region_file()

    async def download_worldpop(self, _session: Any, iso: str, year: int, *_: Any):
        self.calls.append(f"worldpop:{iso}:{year}")

    async def download_state_speed_limits(self, _session: Any) -> None:
        self.calls.append("state_speed_limits")

    async def download_city_speed_limits(self, _session: Any) -> None:
        self.calls.append("city_speed_limits")

    async def download_lodes_data(self, _session: Any, state: str, year: int):
        self.calls.append(f"lodes:{state}:{year}")

    async def download_2020_census_blocks(self, _session: Any, state_fips: str):
        self.calls.append(f"census_blocks:{state_fips}")


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    """Replace the data store and the GIS operations with recorders."""
    FakeStore.instances = []
    monkeypatch.setattr(prepare.datastore, "BNADataStore", FakeStore)
    calls: dict[str, list[Any]] = {"speed_limit": [], "synthetic": []}
    monkeypatch.setattr(prepare.analysis, "prepare_city_file", lambda *_: None)
    monkeypatch.setattr(
        prepare.analysis,
        "change_speed_limit",
        lambda _dir, city, state, speed: calls["speed_limit"].append(
            (city, state, speed)
        ),
    )
    monkeypatch.setattr(
        prepare.analysis,
        "create_synthetic_population_from_file",
        lambda path, size, population: (path.name, size, population),
    )
    monkeypatch.setattr(
        prepare.analysis,
        "simulate_census_blocks",
        lambda _dir, population: calls["synthetic"].append(population),
    )
    return calls


def fake_lodes_autodetection(
    monkeypatch: pytest.MonkeyPatch, year: int | None
) -> list[str]:
    """Fake the LODES year autodetection, and record the states it is asked."""
    autodetected: list[str] = []

    async def autodetect(_session: Any, state: str) -> int:
        autodetected.append(state)
        if year is None:
            raise ValueError("no LODES data")
        return year

    monkeypatch.setattr(downloader, "autodetect_latest_lodes_year", autodetect)
    return autodetected


def prepare_kwargs(tmp_path: pathlib.Path, **overrides: Any) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "block_population": 100,
        "block_size": 500,
        "cache_dir": None,
        "city_speed_limit": None,
        "city": "santa rosa",
        "country": "united states",
        "data_dir": tmp_path,
        "fips_code": "3570670",
        "no_cache": True,
        "lodes_year": None,
        "mirror": None,
        "region": "new mexico",
        "retries": 0,
        "worldpop_year": 2026,
    }
    kwargs.update(overrides)
    return kwargs


@pytest.mark.asyncio
async def test_prepare_uses_the_returned_region_file(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure osmium reads the region file where the data store located it."""
    extracted: list[pathlib.Path] = []
    monkeypatch.setattr(
        prepare.analysis,
        "prepare_city_file",
        lambda _dir, region_file, *_: extracted.append(region_file),
    )
    await prepare.prepare_(**prepare_kwargs(tmp_path, lodes_year=2021))

    (store,) = FakeStore.instances
    assert extracted == [store.region_file()]


@pytest.mark.asyncio
async def test_prepare_downloads_the_given_lodes_year(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure an explicit LODES year is downloaded, without autodetection."""
    autodetected = fake_lodes_autodetection(monkeypatch, 2023)
    await prepare.prepare_(**prepare_kwargs(tmp_path, lodes_year=2021))

    (store,) = FakeStore.instances
    assert "lodes:NM:2021" in store.calls
    assert autodetected == []


@pytest.mark.asyncio
async def test_prepare_downloads_the_autodetected_lodes_year(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure the latest LODES year is detected and downloaded by default."""
    autodetected = fake_lodes_autodetection(monkeypatch, 2023)
    await prepare.prepare_(**prepare_kwargs(tmp_path))

    (store,) = FakeStore.instances
    assert store.data_dir == tmp_path / "santa-rosa-new-mexico-united-states"
    assert store.calls == [
        "city_boundaries",
        "osm_data:new mexico",
        "state_speed_limits",
        "city_speed_limits",
        "lodes:NM:2023",
        "census_blocks:35",
    ]
    assert autodetected == ["NM"]
    assert fakes["speed_limit"] == []


@pytest.mark.asyncio
async def test_prepare_applies_the_city_speed_limit_to_us_cities(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure --city-speed-limit is written to the data directory for US cities."""
    fake_lodes_autodetection(monkeypatch, 2023)
    data_dir = tmp_path / "santa-rosa-new-mexico-united-states"

    async def download_city_speed_limits(self: FakeStore, _session: Any) -> None:
        self.calls.append("city_speed_limits")
        (self.data_dir / "city_fips_speed.csv").write_text(
            "city,state,fips_code_city,speed\n"
            "santa rosa,nm,3570670,25\n"
            "albuquerque,nm,3502000,30\n"
        )

    monkeypatch.setattr(
        FakeStore, "download_city_speed_limits", download_city_speed_limits
    )
    data_dir.mkdir()
    await prepare.prepare_(**prepare_kwargs(tmp_path, city_speed_limit=60))

    assert (data_dir / "city_fips_speed.csv").read_text() == (
        "city,state,fips_code_city,speed\n"
        "santa rosa,nm,3570670,60\n"
        "albuquerque,nm,3502000,30\n"
    )
    assert fakes["speed_limit"] == []


@pytest.mark.asyncio
async def test_prepare_adds_the_city_speed_limit_when_the_city_has_no_row(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure a city missing from the downloaded file still gets its speed limit."""
    fake_lodes_autodetection(monkeypatch, 2023)
    data_dir = tmp_path / "santa-rosa-new-mexico-united-states"

    async def download_city_speed_limits(self: FakeStore, _session: Any) -> None:
        self.calls.append("city_speed_limits")
        (self.data_dir / "city_fips_speed.csv").write_text(
            "city,state,fips_code_city,speed\nalbuquerque,nm,3502000,30\n"
        )

    monkeypatch.setattr(
        FakeStore, "download_city_speed_limits", download_city_speed_limits
    )
    data_dir.mkdir()
    await prepare.prepare_(**prepare_kwargs(tmp_path, city_speed_limit=60))

    assert (data_dir / "city_fips_speed.csv").read_text() == (
        "city,state,fips_code_city,speed\n"
        "albuquerque,nm,3502000,30\n"
        "santa rosa,nm,3570670,60\n"
    )


@pytest.mark.asyncio
async def test_prepare_replaces_every_row_of_a_duplicated_city(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure no stale duplicate row survives next to the new speed limit."""
    fake_lodes_autodetection(monkeypatch, 2023)
    data_dir = tmp_path / "santa-rosa-new-mexico-united-states"

    async def download_city_speed_limits(self: FakeStore, _session: Any) -> None:
        self.calls.append("city_speed_limits")
        (self.data_dir / "city_fips_speed.csv").write_text(
            "city,state,fips_code_city,speed\n"
            "santa rosa,nm,3570670,25\n"
            "albuquerque,nm,3502000,30\n"
            "santa rosa,nm,3570670,20\n"
        )

    monkeypatch.setattr(
        FakeStore, "download_city_speed_limits", download_city_speed_limits
    )
    data_dir.mkdir()
    await prepare.prepare_(**prepare_kwargs(tmp_path, city_speed_limit=60))

    assert (data_dir / "city_fips_speed.csv").read_text() == (
        "city,state,fips_code_city,speed\n"
        "santa rosa,nm,3570670,60\n"
        "albuquerque,nm,3502000,30\n"
    )


@pytest.mark.asyncio
async def test_prepare_keeps_the_downloaded_speed_limit_of_us_cities_by_default(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure the downloaded city speed limits are untouched without the option."""
    fake_lodes_autodetection(monkeypatch, 2023)
    data_dir = tmp_path / "santa-rosa-new-mexico-united-states"
    original = "city,state,fips_code_city,speed\nsanta rosa,nm,3570670,25\n"

    async def download_city_speed_limits(self: FakeStore, _session: Any) -> None:
        self.calls.append("city_speed_limits")
        (self.data_dir / "city_fips_speed.csv").write_text(original)

    monkeypatch.setattr(
        FakeStore, "download_city_speed_limits", download_city_speed_limits
    )
    data_dir.mkdir()
    await prepare.prepare_(**prepare_kwargs(tmp_path))

    assert (data_dir / "city_fips_speed.csv").read_text() == original


@pytest.mark.asyncio
async def test_prepare_reports_failed_lodes_autodetection(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ensure a failed LODES year autodetection is reported, then raised."""
    fake_lodes_autodetection(monkeypatch, None)
    with pytest.raises(ValueError, match="no LODES data"):
        await prepare.prepare_(**prepare_kwargs(tmp_path))

    assert "Autodetection failed: no LODES data." in capsys.readouterr().out
    (store,) = FakeStore.instances
    assert "census_blocks:35" not in store.calls


@pytest.mark.asyncio
async def test_prepare_skips_lodes_for_puerto_rico(
    tmp_path: pathlib.Path,
    fakes: dict[str, list[Any]],  # noqa: ARG001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure no LODES data is fetched for Puerto Rico."""
    autodetected = fake_lodes_autodetection(monkeypatch, 2023)
    await prepare.prepare_(
        **prepare_kwargs(
            tmp_path, city="san juan", region="puerto rico", fips_code="7276770"
        )
    )

    (store,) = FakeStore.instances
    assert store.calls == [
        "city_boundaries",
        "osm_data:puerto rico",
        "state_speed_limits",
        "city_speed_limits",
        "census_blocks:72",
    ]
    assert autodetected == []


@pytest.mark.asyncio
async def test_prepare_non_us_city_with_worldpop(
    tmp_path: pathlib.Path, fakes: dict[str, list[Any]]
) -> None:
    """Ensure a known country gets the WorldPop data and the default speed."""
    await prepare.prepare_(
        **prepare_kwargs(
            tmp_path,
            city="paris",
            country="france",
            region="ile-de-france",
            fips_code=common.DEFAULT_CITY_FIPS_CODE,
        )
    )

    (store,) = FakeStore.instances
    assert store.calls == [
        "city_boundaries",
        "osm_data:ile-de-france",
        "worldpop:FRA:2026",
    ]
    assert fakes["synthetic"] == []
    assert fakes["speed_limit"] == [
        ("paris", "ZZ", common.DEFAULT_CITY_SPEED_LIMIT),
    ]


@pytest.mark.asyncio
async def test_prepare_non_us_city_with_synthetic_population(
    tmp_path: pathlib.Path, fakes: dict[str, list[Any]]
) -> None:
    """Ensure an unknown country gets a synthetic population."""
    await prepare.prepare_(
        **prepare_kwargs(
            tmp_path,
            city="springfield",
            country="atlantis",
            region=None,
            fips_code=common.DEFAULT_CITY_FIPS_CODE,
            city_speed_limit=25,
            block_size=250,
            block_population=50,
        )
    )

    (store,) = FakeStore.instances
    assert store.calls == ["city_boundaries", "osm_data:atlantis"]
    assert fakes["synthetic"] == [("springfield-atlantis.geojson", 250, 50)]
    assert fakes["speed_limit"] == [("springfield", "ZZ", 25)]


def record_prepare(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Replace the prepare coroutine with a recorder."""
    calls: list[dict[str, Any]] = []

    async def fake_prepare(**kwargs: Any) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(prepare, "prepare_", fake_prepare)
    return calls


def test_prepare_cmd_normalizes_its_options(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure the command normalizes its options before preparing."""
    calls = record_prepare(monkeypatch)
    result = runner.invoke(
        root.app,
        [
            "prepare",
            "usa",
            "santa rosa",
            "new mexico",
            "3570670",
            "--data-dir",
            str(tmp_path),
            "--no-cache",
        ],
    )

    assert result.exit_code == 0, result.output
    (kwargs,) = calls
    assert kwargs["country"] == "united states"
    assert kwargs["fips_code"] == "3570670"
    assert kwargs["data_dir"] == tmp_path
    assert kwargs["no_cache"] is True


def test_prepare_cmd_resets_the_fips_code_of_non_us_cities(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure a non-US city is prepared with the default FIPS code."""
    calls = record_prepare(monkeypatch)
    result = runner.invoke(
        root.app,
        [
            "prepare",
            "france",
            "paris",
            "ile-de-france",
            "75056",
            "--data-dir",
            str(tmp_path),
        ],
    )

    assert result.exit_code == 0, result.output
    (kwargs,) = calls
    assert kwargs["fips_code"] == common.DEFAULT_CITY_FIPS_CODE


def test_prepare_cmd_requires_the_fips_code_of_us_cities(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure a US city cannot be prepared without its FIPS code."""
    calls = record_prepare(monkeypatch)
    result = runner.invoke(
        root.app,
        ["prepare", "usa", "santa rosa", "new mexico", "--data-dir", str(tmp_path)],
    )

    assert result.exit_code != 0
    assert isinstance(result.exception, ValueError)
    assert calls == []


# ------------------------------------------------------------------------------
# A warm cache is never modified.
#
# These tests run the real data store against a cache built in a temporary
# directory, with every network access failing the test and osmium stubbed.
# ------------------------------------------------------------------------------
def cache_snapshot(root: pathlib.Path) -> dict[str, tuple[int, int, str] | None]:
    """
    Describe every directory and file under `root`.

    Directories map to `None`, files to their size, modification time (in
    nanoseconds) and SHA-256, so creating, deleting, rewriting or touching
    anything changes the snapshot.
    """
    snapshot: dict[str, tuple[int, int, str] | None] = {}
    for path in sorted(root.rglob("*")):
        key = path.relative_to(root).as_posix()
        if path.is_dir():
            snapshot[key] = None
        else:
            stat = path.stat()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            snapshot[key] = (stat.st_size, stat.st_mtime_ns, digest)
    return snapshot


def write_boundary(
    cache: pathlib.Path, slug: str, bounds: tuple[float, float, float, float]
) -> None:
    """Cache the city boundary files, as `download_city_boundaries` writes them."""
    folder = cache / "boundary"
    folder.mkdir(parents=True)
    gdf = geopandas.GeoDataFrame(
        {"name": [slug], "geometry": [shapely.box(*bounds)]}, crs="EPSG:4326"
    )  # ty:ignore[no-matching-overload]
    gdf.to_file(folder / f"{slug}.shp", encoding="utf-8")
    gdf.to_file(folder / f"{slug}.geojson")


def write_region(cache: pathlib.Path, region: str) -> str:
    """Cache a region file and its matching checksum file; return its name."""
    region_file, checksum_file = datasource.OSMAdapter(region).files
    folder = cache / "osm"
    folder.mkdir(parents=True)
    content = f"{region} region file".encode()
    folder.joinpath(region_file.name).write_bytes(content)
    md5 = hashlib.md5(content, usedforsecurity=False).hexdigest()
    folder.joinpath(checksum_file.name).write_text(f"{md5}  {region_file.name}\n")
    return region_file.name


def write_us_sources(
    cache: pathlib.Path,
    work_dir: pathlib.Path,
    state_fips: str,
    state_abbrev: str,
    lodes_year: int,
    bounds: tuple[float, float, float, float],
) -> None:
    """Cache the census blocks, the LODES files and the speed limits of a state."""
    # The census blocks: a shapefile zipped at the root of the archive.
    stem = f"tl_2020_{state_fips}_tabblock20"
    work_dir.mkdir(parents=True)
    blocks = geopandas.GeoDataFrame(
        {
            "GEOID20": [f"{state_fips}0010001001000"],
            "POP20": [42],
            "geometry": [shapely.box(*bounds)],
        },
        crs="EPSG:4269",
    )  # ty:ignore[no-matching-overload]
    blocks.to_file(work_dir / f"{stem}.shp", encoding="utf-8")
    census = cache / "census"
    census.mkdir(parents=True)
    with zipfile.ZipFile(census / f"{stem}.zip", "w") as archive:
        for part in sorted(work_dir.glob(f"{stem}.*")):
            archive.write(part, arcname=part.name)

    # The LODES origin-destination files.
    lodes = cache / "lodes"
    lodes.mkdir(parents=True)
    for part in ("main", "aux"):
        name = f"{state_abbrev.lower()}_od_{part}_JT00_{lodes_year}.csv.gz"
        lodes.joinpath(name).write_bytes(
            gzip.compress(b"w_geocode,h_geocode,S000\n1,2,3\n")
        )

    # The speed limits.
    for key, name, content in (
        (
            "state_speed_limits",
            "state_fips_speed.csv",
            f"state,fips_code_state,speed\n{state_abbrev},{state_fips},30\n",
        ),
        (
            "city_speed_limits",
            "city_fips_speed.csv",
            "city,state,fips_code_city,speed\nsanta rosa,nm,3570670,25\n",
        ),
    ):
        cache.joinpath(key).mkdir(parents=True)
        cache.joinpath(key, name).write_text(content)


def write_worldpop(
    cache: pathlib.Path,
    country_iso: str,
    year: int,
    bounds: tuple[float, float, float, float],
) -> None:
    """Cache a small WorldPop GeoTIFF covering the boundary, with margins."""
    folder = cache / "worldpop"
    folder.mkdir(parents=True)
    margin, resolution = 0.1, 0.01
    minx, miny, maxx, maxy = bounds
    width = math.ceil((maxx - minx + 2 * margin) / resolution)
    height = math.ceil((maxy - miny + 2 * margin) / resolution)
    name = f"{country_iso.lower()}_pop_{year}_CN_1km_R2025A_UA_v1.tif"
    with rasterio.open(
        folder / name,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(minx - margin, maxy + margin, resolution, resolution),
        nodata=-99999.0,
    ) as raster:
        raster.write(numpy.full((height, width), 10.0, dtype="float32"), 1)


class OfflineSession:
    """A session that fails the test if anything is downloaded."""

    def get(self, url: object, *_: Any, **__: Any) -> Any:
        pytest.fail(f"unexpected download: {url}")


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> list[pathlib.Path]:
    """
    Forbid any download and stub osmium.

    Returns the region files osmium was asked to extract from.
    """

    @contextlib.asynccontextmanager
    async def offline_session() -> AsyncGenerator[OfflineSession]:
        yield OfflineSession()

    def no_geocoding(*args: Any, **_: Any) -> Any:
        pytest.fail(f"unexpected geocoding: {args}")

    monkeypatch.setattr(prepare.downloader, "create_session", offline_session)
    monkeypatch.setattr(datastore.geocoder, "geocode_to_gdf", no_geocoding)

    extracted: list[pathlib.Path] = []

    def osmium_extract(
        _polygon: pathlib.Path, region_file: pathlib.Path, output: pathlib.Path
    ) -> None:
        extracted.append(region_file)
        output.write_text("<osm/>\n")

    monkeypatch.setattr(core_runner, "run_osmium_extract", osmium_extract)
    return extracted


async def assert_prepare_leaves_the_cache_untouched(
    tmp_path: pathlib.Path,
    extracted: list[pathlib.Path],
    region_file: str,
    **overrides: Any,
) -> None:
    """Run `prepare` against the warm cache, and check it was only read."""
    cache = tmp_path / "cache"
    data_dir = tmp_path / "data"
    before = cache_snapshot(cache)

    await prepare.prepare_(
        **prepare_kwargs(data_dir, cache_dir=cache, no_cache=False, **overrides)
    )

    assert cache_snapshot(cache) == before
    assert extracted == [(cache / "osm" / region_file).resolve()]
    (city_dir,) = data_dir.iterdir()
    assert not (city_dir / region_file).exists()
    assert not (city_dir / f"{region_file}.md5").exists()
    assert (city_dir / f"{city_dir.name}.osm").exists()


@pytest.mark.asyncio
async def test_prepare_leaves_a_warm_cache_untouched_us(
    tmp_path: pathlib.Path, offline: list[pathlib.Path]
) -> None:
    """Ensure a US city is prepared from a warm cache without modifying it."""
    _, _, slug = prepare.analysis.osmnx_query(
        "united states", "santa rosa", "new mexico"
    )
    bounds = (-104.70, 34.92, -104.67, 34.95)
    cache = tmp_path / "cache"
    write_boundary(cache, slug, bounds)
    region_file = write_region(cache, "new mexico")
    write_us_sources(cache, tmp_path / "census-src", "35", "NM", 2021, bounds)

    await assert_prepare_leaves_the_cache_untouched(
        tmp_path, offline, region_file, lodes_year=2021
    )


@pytest.mark.asyncio
async def test_prepare_leaves_a_warm_cache_untouched_worldpop(
    tmp_path: pathlib.Path, offline: list[pathlib.Path]
) -> None:
    """Ensure a WorldPop city is prepared from a warm cache without modifying it."""
    _, _, slug = prepare.analysis.osmnx_query("france", "paris", "ile-de-france")
    bounds = (2.33, 48.85, 2.36, 48.87)
    cache = tmp_path / "cache"
    write_boundary(cache, slug, bounds)
    region_file = write_region(cache, "ile-de-france")
    write_worldpop(cache, "fra", 2026, bounds)

    await assert_prepare_leaves_the_cache_untouched(
        tmp_path,
        offline,
        region_file,
        city="paris",
        country="france",
        region="ile-de-france",
        fips_code=common.DEFAULT_CITY_FIPS_CODE,
        worldpop_year=2026,
    )


@pytest.mark.asyncio
async def test_prepare_leaves_a_warm_cache_untouched_synthetic(
    tmp_path: pathlib.Path, offline: list[pathlib.Path]
) -> None:
    """Ensure a synthetic population city is prepared without modifying the cache."""
    _, _, slug = prepare.analysis.osmnx_query("atlantis", "springfield", "valencia")
    bounds = (-0.39, 39.46, -0.36, 39.48)
    cache = tmp_path / "cache"
    write_boundary(cache, slug, bounds)
    region_file = write_region(cache, "valencia")

    await assert_prepare_leaves_the_cache_untouched(
        tmp_path,
        offline,
        region_file,
        city="springfield",
        country="atlantis",
        region="valencia",
        fips_code=common.DEFAULT_CITY_FIPS_CODE,
    )


def test_prepare_cmd_accepts_a_read_only_cache_dir(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure a read-only cache directory is accepted, as the cloud uses one."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root ignores the permission bits")
    calls = record_prepare(monkeypatch)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    cache_dir.chmod(0o555)
    try:
        result = runner.invoke(
            root.app,
            [
                "prepare",
                "usa",
                "santa rosa",
                "new mexico",
                "3570670",
                "--data-dir",
                str(tmp_path / "data"),
                "--cache-dir",
                str(cache_dir),
            ],
        )
    finally:
        cache_dir.chmod(0o755)

    assert result.exit_code == 0, result.output
    (kwargs,) = calls
    assert kwargs["cache_dir"] == cache_dir
