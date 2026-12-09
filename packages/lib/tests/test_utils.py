"""Tests for the utils module."""

from __future__ import annotations

import gzip
import zipfile
from typing import TYPE_CHECKING

import pytest

from bna.lib import utils

if TYPE_CHECKING:
    import pathlib

CONTENT = b"a,b\n1,2\n"


@pytest.fixture
def cache_and_data(tmp_path: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    """Create a cache directory and a data directory."""
    cache = tmp_path / "cache"
    data = tmp_path / "data"
    cache.mkdir()
    data.mkdir()
    return cache, data


def make_zip(path: pathlib.Path) -> pathlib.Path:
    """Write a zip archive holding a single ``blocks.csv`` file."""
    with zipfile.ZipFile(path, "w") as zipped:
        zipped.writestr("blocks.csv", CONTENT)
    return path


def make_gzip(path: pathlib.Path) -> pathlib.Path:
    """Write a gzip file holding ``CONTENT``."""
    path.write_bytes(gzip.compress(CONTENT))
    return path


def test_unzip_deletes_regular_file(tmp_path: pathlib.Path) -> None:
    archive = make_zip(tmp_path / "blocks.zip")

    utils.unzip(archive, tmp_path)

    assert (tmp_path / "blocks.csv").read_bytes() == CONTENT
    assert not archive.exists()


def test_unzip_keeps_regular_file(tmp_path: pathlib.Path) -> None:
    archive = make_zip(tmp_path / "blocks.zip")

    utils.unzip(archive, tmp_path, delete_after=False)

    assert (tmp_path / "blocks.csv").read_bytes() == CONTENT
    assert archive.exists()


def test_unzip_deletes_symlink_not_target(
    cache_and_data: tuple[pathlib.Path, pathlib.Path],
) -> None:
    cache, data = cache_and_data
    archive = make_zip(cache / "blocks.zip")
    link = data / "blocks.zip"
    link.symlink_to(archive)

    utils.unzip(link, data)

    assert (data / "blocks.csv").read_bytes() == CONTENT
    assert not link.is_symlink()
    assert archive.is_file()


def test_unzip_keeps_symlink(
    cache_and_data: tuple[pathlib.Path, pathlib.Path],
) -> None:
    cache, data = cache_and_data
    archive = make_zip(cache / "blocks.zip")
    link = data / "blocks.zip"
    link.symlink_to(archive)

    utils.unzip(link, data, delete_after=False)

    assert (data / "blocks.csv").read_bytes() == CONTENT
    assert link.is_symlink()
    assert archive.is_file()


def test_gunzip_deletes_regular_file(tmp_path: pathlib.Path) -> None:
    archive = make_gzip(tmp_path / "jobs.csv.gz")
    target = tmp_path / "jobs.csv"

    utils.gunzip(archive, target)

    assert target.read_bytes() == CONTENT
    assert not archive.exists()


def test_gunzip_keeps_regular_file(tmp_path: pathlib.Path) -> None:
    archive = make_gzip(tmp_path / "jobs.csv.gz")
    target = tmp_path / "jobs.csv"

    utils.gunzip(archive, target, delete_after=False)

    assert target.read_bytes() == CONTENT
    assert archive.exists()


def test_gunzip_deletes_symlink_not_target(
    cache_and_data: tuple[pathlib.Path, pathlib.Path],
) -> None:
    cache, data = cache_and_data
    archive = make_gzip(cache / "jobs.csv.gz")
    link = data / "jobs.csv.gz"
    link.symlink_to(archive)
    target = data / "jobs.csv"

    utils.gunzip(link, target)

    assert target.read_bytes() == CONTENT
    assert not link.is_symlink()
    assert archive.is_file()


def test_gunzip_keeps_symlink(
    cache_and_data: tuple[pathlib.Path, pathlib.Path],
) -> None:
    cache, data = cache_and_data
    archive = make_gzip(cache / "jobs.csv.gz")
    link = data / "jobs.csv.gz"
    link.symlink_to(archive)
    target = data / "jobs.csv"

    utils.gunzip(link, target, delete_after=False)

    assert target.read_bytes() == CONTENT
    assert link.is_symlink()
    assert archive.is_file()


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        pytest.param(b"not a gzip file", "Bad Gzip file", id="bad"),
        pytest.param(gzip.compress(CONTENT)[:-8], "End of file error", id="truncated"),
    ],
)
def test_gunzip_corrupt_regular_file_is_deleted(
    tmp_path: pathlib.Path,
    payload: bytes,
    message: str,
) -> None:
    archive = tmp_path / "jobs.csv.gz"
    archive.write_bytes(payload)

    with pytest.raises(RuntimeError, match=message) as error:
        utils.gunzip(archive, tmp_path / "jobs.csv", delete_after=False)

    assert "Try downloading it again" in str(error.value)
    assert not archive.exists()


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        pytest.param(b"not a gzip file", "Bad Gzip file", id="bad"),
        pytest.param(gzip.compress(CONTENT)[:-8], "End of file error", id="truncated"),
    ],
)
def test_gunzip_corrupt_symlink_keeps_target(
    cache_and_data: tuple[pathlib.Path, pathlib.Path],
    payload: bytes,
    message: str,
) -> None:
    cache, data = cache_and_data
    archive = cache / "jobs.csv.gz"
    archive.write_bytes(payload)
    link = data / "jobs.csv.gz"
    link.symlink_to(archive)

    with pytest.raises(RuntimeError, match=message) as error:
        utils.gunzip(link, data / "jobs.csv", delete_after=False)

    # The message names the corrupt target, which must be deleted by hand: the
    # next run would otherwise link it again.
    assert f"{archive.resolve()}. Delete it" in str(error.value)
    assert not link.is_symlink()
    assert archive.is_file()


def test_gunzip_failed_write_keeps_archive(tmp_path: pathlib.Path) -> None:
    archive = make_gzip(tmp_path / "jobs.csv.gz")
    target = tmp_path / "missing" / "jobs.csv"

    with pytest.raises(FileNotFoundError):
        utils.gunzip(archive, target)

    assert archive.is_file()


def test_unzip_corrupt_archive_raises(tmp_path: pathlib.Path) -> None:
    archive = tmp_path / "blocks.zip"
    archive.write_bytes(b"not a zip file")

    with pytest.raises(zipfile.BadZipFile):
        utils.unzip(archive, tmp_path)

    assert archive.is_file()


def test_prepare_census_blocks_keeps_archive_and_target(
    cache_and_data: tuple[pathlib.Path, pathlib.Path],
) -> None:
    cache, data = cache_and_data
    archive = cache / "tl_2020_06_tabblock20.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for suffix in [".shp", ".dbf"]:
            zipped.writestr(f"tl_2020_06_tabblock20{suffix}", CONTENT)
    link = data / archive.name
    link.symlink_to(archive)

    utils.prepare_census_blocks(link, data)

    assert sorted(f.name for f in data.iterdir()) == [
        "population.dbf",
        "population.shp",
        "tl_2020_06_tabblock20.zip",
    ]
    assert link.is_symlink()
    assert archive.is_file()
