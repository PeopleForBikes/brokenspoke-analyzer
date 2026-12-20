"""Test the datasource module."""

from __future__ import annotations

import hashlib
import re
import zipfile
from typing import TYPE_CHECKING

import pytest

from bna.lib.core import datasource

if TYPE_CHECKING:
    import pathlib

GEOFABRIK = "https://download.geofabrik.de"


@pytest.mark.parametrize(
    ("region", "expected_path"),
    [
        # From pyrosm.
        ("new mexico", "north-america/us/new-mexico/new-mexico-latest.osm.pbf"),
        (
            "district of columbia",
            "north-america/us/district-of-columbia/district-of-columbia-latest.osm.pbf",
        ),
        (
            "southern california",
            "north-america/us/california/socal/socal-latest.osm.pbf",
        ),
        ("usa", "north-america/us/us-latest.osm.pbf"),
        ("france", "europe/france/france-latest.osm.pbf"),
        ("ontario", "north-america/canada/ontario/ontario-latest.osm.pbf"),
        ("aragón", "europe/spain/aragon/aragon-latest.osm.pbf"),
        (
            "castilla y león",
            "europe/spain/castilla-y-leon/castilla-y-leon-latest.osm.pbf",
        ),
        ("act", "australia-oceania/australia/act/act-latest.osm.pbf"),
        (
            "cocos islands",
            "australia-oceania/australia/cocos-islands/cocos-islands-latest.osm.pbf",
        ),
        # From the custom region name mapping.
        (
            "australian capital territory",
            "australia-oceania/australia/act/act-latest.osm.pbf",
        ),
        ("beijing", "asia/china/beijing/beijing-latest.osm.pbf"),
        ("berlin", "europe/germany/berlin/berlin-latest.osm.pbf"),
        ("bremen", "europe/germany/bremen/bremen-latest.osm.pbf"),
        (
            "bristol",
            "europe/united-kingdom/england/bristol/bristol-latest.osm.pbf",
        ),
        (
            "brunei",
            "asia/malaysia-singapore-brunei/malaysia-singapore-brunei-latest.osm.pbf",
        ),
        ("czechia", "europe/czech-republic/czech-republic-latest.osm.pbf"),
        ("georgia", "north-america/us/georgia/georgia-latest.osm.pbf"),
        ("groningen", "europe/netherlands/groningen/groningen-latest.osm.pbf"),
        ("hamburg", "europe/germany/hamburg/hamburg-latest.osm.pbf"),
        (
            "ireland",
            "europe/ireland-and-northern-ireland/ireland-and-northern-ireland-latest.osm.pbf",
        ),
        ("madrid", "europe/spain/madrid/madrid-latest.osm.pbf"),
        (
            "malaysia",
            "asia/malaysia-singapore-brunei/malaysia-singapore-brunei-latest.osm.pbf",
        ),
        (
            "northern ireland",
            "europe/ireland-and-northern-ireland/ireland-and-northern-ireland-latest.osm.pbf",
        ),
        (
            "singapore",
            "asia/malaysia-singapore-brunei/malaysia-singapore-brunei-latest.osm.pbf",
        ),
        ("utrecht", "europe/netherlands/utrecht/utrecht-latest.osm.pbf"),
        (
            "victoria",
            "australia-oceania/australia/victoria/victoria-latest.osm.pbf",
        ),
    ],
)
def test_osm_adapter_urls(region: str, expected_path: str) -> None:
    """Ensure the OSM adapter points to the current Geofabrik URLs."""
    expected_url = f"{GEOFABRIK}/{expected_path}"
    adapter = datasource.OSMAdapter(region)
    assert str(adapter.urls[0]) == expected_url
    assert str(adapter.urls[1]) == f"{expected_url}.md5"
    assert adapter.files[0].name == expected_path.rsplit("/", 1)[1]


def test_census_adapter_prepare_keeps_archive_and_target(
    tmp_path: pathlib.Path,
) -> None:
    cache = tmp_path / "cache"
    data = tmp_path / "data"
    cache.mkdir()
    data.mkdir()
    adapter = datasource.CensusAdapter("06")
    archive = cache / adapter.files[0].name
    with zipfile.ZipFile(archive, "w") as zipped:
        for suffix in [".shp", ".dbf"]:
            zipped.writestr(f"{archive.stem}{suffix}", b"blocks")
    link = data / archive.name
    link.symlink_to(archive)

    adapter.prepare(data)

    assert sorted(f.name for f in data.iterdir()) == [
        "population.dbf",
        "population.shp",
        archive.name,
    ]
    assert link.is_symlink()
    assert archive.is_file()


def write_region_files(
    folder: pathlib.Path,
    adapter: datasource.OSMAdapter,
    content: bytes = b"osm",
    *,
    checksum: bytes | None = b"osm",
) -> pathlib.Path:
    """Write a region file and, unless `checksum` is None, its checksum file."""
    region_file = folder / adapter.files[0].name
    region_file.write_bytes(content)
    if checksum is not None:
        md5 = hashlib.md5(checksum, usedforsecurity=False).hexdigest()
        folder.joinpath(adapter.files[1].name).write_text(f"{md5}  {region_file.name}")
    return region_file


def test_osm_adapter_validate_accepts_a_matching_region_file(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a region file matching its checksum file passes."""
    adapter = datasource.OSMAdapter("delaware")
    write_region_files(tmp_path, adapter)
    adapter.validate(tmp_path)


def test_osm_adapter_validate_reports_a_missing_checksum_file(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a missing checksum file is reported by name."""
    adapter = datasource.OSMAdapter("delaware")
    write_region_files(tmp_path, adapter, checksum=None)
    md5_file = tmp_path / adapter.files[1].name
    with pytest.raises(
        ValueError, match=re.escape(f"missing checksum file: {md5_file}")
    ):
        adapter.validate(tmp_path)


def test_osm_adapter_validate_rejects_a_mismatching_region_file(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a mismatch names the region file's full path and deletes nothing."""
    adapter = datasource.OSMAdapter("delaware")
    region_file = write_region_files(tmp_path, adapter, b"corrupted")
    with pytest.raises(
        ValueError, match=re.escape(f"invalid OSM region file: {region_file}")
    ):
        adapter.validate(tmp_path)
    assert region_file.read_bytes() == b"corrupted"
    assert (tmp_path / adapter.files[1].name).exists()


def test_osm_adapter_validate_uses_the_downloaded_file_names(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure validation reads the files named after the URLs, not pyrosm's name."""
    # pyrosm names this dataset "newyorkcity.osm.pbf", but serves NewYork.osm.pbf.
    adapter = datasource.OSMAdapter("newyorkcity")
    assert [f.name for f in adapter.files] == ["NewYork.osm.pbf", "NewYork.osm.pbf.md5"]
    write_region_files(tmp_path, adapter)
    adapter.validate(tmp_path)
