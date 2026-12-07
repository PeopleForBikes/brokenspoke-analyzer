"""Tests for the datastore module."""

from __future__ import annotations

import hashlib
import os
import pathlib
import re
from typing import (
    TYPE_CHECKING,
    cast,
)

import pytest
from obstore.store import MemoryStore

from bna.lib import (
    datastore,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    import aiohttp


class DummyContent:
    def __init__(self) -> None:
        self._chunks = [b"hello", RuntimeError("stream failed")]

    async def iter_chunked(self, _size: int):
        for chunk in self._chunks:
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


class DummyResponse:
    def __init__(self) -> None:
        self.content = DummyContent()

    async def __aenter__(self) -> DummyResponse:
        return self

    async def __aexit__(self, *_: object) -> bool:
        return False

    def raise_for_status(self) -> None:
        return None


class DummySession:
    def get(self, _url: str) -> DummyResponse:
        return DummyResponse()


@pytest.mark.asyncio
async def test_fetch_to_cache_removes_partial_object(tmp_path: pathlib.Path) -> None:
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.USER_CACHE)
    bna_store.cache = MemoryStore()
    session = cast("aiohttp.ClientSession", DummySession())

    with pytest.raises(RuntimeError, match="stream failed"):
        await bna_store.fetch_to_cache(
            session,
            "https://example.com/test.txt",
            "census/test.txt",
        )

    assert not bna_store.is_cached("census/test.txt")


# ------------------------------------------------------------------------------
# download_osm_data: read the region file in place.
# ------------------------------------------------------------------------------
REGION = "delaware"
REGION_FILE = "delaware-latest.osm.pbf"
CHECKSUM_FILE = f"{REGION_FILE}.md5"
OSM_BYTES = b"region file bytes"


def md5_line(content: bytes) -> str:
    """Return a checksum file's content for `content`, as Geofabrik writes it."""
    return f"{hashlib.md5(content, usedforsecurity=False).hexdigest()}  {REGION_FILE}"


def write_region_files(
    folder: pathlib.Path,
    content: bytes = OSM_BYTES,
    *,
    checksum: bool = True,
) -> None:
    """Write a region file and, unless told otherwise, its checksum file."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / REGION_FILE).write_bytes(content)
    if checksum:
        (folder / CHECKSUM_FILE).write_text(md5_line(OSM_BYTES))


def file_contents(folder: pathlib.Path) -> dict[str, bytes]:
    """Map every file under `folder` to its content."""
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


class NoDownloadSession:
    """A session that fails the test if anything is downloaded."""

    def get(self, url: str) -> DummyResponse:
        pytest.fail(f"unexpected download: {url}")


class ServedContent:
    def __init__(self, content: bytes) -> None:
        self._content = content

    async def iter_chunked(self, _size: int) -> AsyncIterator[bytes]:
        yield self._content


class ServedResponse(DummyResponse):
    def __init__(self, content: bytes) -> None:
        self.content = ServedContent(content)


class ServingSession:
    """A session serving the region file and its checksum file by name."""

    def __init__(self, checksum: str) -> None:
        self.files = {
            REGION_FILE: OSM_BYTES,
            CHECKSUM_FILE: checksum.encode(),
        }
        self.requested: list[str] = []

    def get(self, url: str) -> ServedResponse:
        name = url.rsplit("/", 1)[1]
        self.requested.append(name)
        return ServedResponse(self.files[name])


@pytest.fixture
def stores(tmp_path: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    """Create an empty data directory and an empty cache directory."""
    data_dir, cache_dir = tmp_path / "data", tmp_path / "cache"
    data_dir.mkdir()
    cache_dir.mkdir()
    return data_dir, cache_dir


def custom_store(
    data_dir: pathlib.Path, cache_dir: pathlib.Path
) -> datastore.BNADataStore:
    return datastore.BNADataStore(
        data_dir, datastore.CacheType.CUSTOM, custom_dir=cache_dir
    )


@pytest.mark.asyncio
async def test_download_osm_data_reads_the_region_file_from_the_cache(
    stores: tuple[pathlib.Path, pathlib.Path],
) -> None:
    """Ensure a cached region file is used in place and never copied."""
    data_dir, cache_dir = stores
    write_region_files(cache_dir / "osm")
    session = cast("aiohttp.ClientSession", NoDownloadSession())

    path = await custom_store(data_dir, cache_dir).download_osm_data(session, REGION)

    assert path == cache_dir / "osm" / REGION_FILE
    assert list(data_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_download_osm_data_prefers_the_region_file_of_the_data_store(
    stores: tuple[pathlib.Path, pathlib.Path],
) -> None:
    """Ensure a region file in the data store wins, without any download."""
    data_dir, cache_dir = stores
    write_region_files(data_dir)
    before = file_contents(data_dir)
    session = cast("aiohttp.ClientSession", NoDownloadSession())

    path = await custom_store(data_dir, cache_dir).download_osm_data(session, REGION)

    assert path == data_dir / REGION_FILE
    assert file_contents(data_dir) == before
    assert file_contents(cache_dir) == {}


@pytest.mark.asyncio
async def test_download_osm_data_reports_a_missing_checksum_in_the_data_store(
    stores: tuple[pathlib.Path, pathlib.Path],
) -> None:
    """Ensure a user-provided region file needs its own checksum file."""
    data_dir, cache_dir = stores
    write_region_files(data_dir, checksum=False)
    write_region_files(cache_dir / "osm")
    session = cast("aiohttp.ClientSession", NoDownloadSession())

    missing = data_dir / CHECKSUM_FILE
    with pytest.raises(
        ValueError, match=re.escape(f"missing checksum file: {missing}")
    ):
        await custom_store(data_dir, cache_dir).download_osm_data(session, REGION)
    assert not missing.exists()


@pytest.mark.asyncio
async def test_download_osm_data_rejects_a_corrupt_cached_region_file(
    stores: tuple[pathlib.Path, pathlib.Path],
) -> None:
    """Ensure a corrupt cached region file fails and the cache is left as is."""
    data_dir, cache_dir = stores
    write_region_files(cache_dir / "osm", b"corrupted")
    before = file_contents(cache_dir)
    session = cast("aiohttp.ClientSession", NoDownloadSession())

    region_file = cache_dir / "osm" / REGION_FILE
    with pytest.raises(
        ValueError, match=re.escape(f"invalid OSM region file: {region_file}")
    ):
        await custom_store(data_dir, cache_dir).download_osm_data(session, REGION)
    assert file_contents(cache_dir) == before
    assert list(data_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_download_osm_data_rejects_a_corrupt_user_provided_region_file(
    stores: tuple[pathlib.Path, pathlib.Path],
) -> None:
    """Ensure a corrupt region file in the data store fails and is left as is."""
    data_dir, cache_dir = stores
    write_region_files(data_dir, b"corrupted")
    write_region_files(cache_dir / "osm")
    before = file_contents(data_dir), file_contents(cache_dir)
    session = cast("aiohttp.ClientSession", NoDownloadSession())

    region_file = data_dir / REGION_FILE
    with pytest.raises(
        ValueError, match=re.escape(f"invalid OSM region file: {region_file}")
    ):
        await custom_store(data_dir, cache_dir).download_osm_data(session, REGION)
    assert (file_contents(data_dir), file_contents(cache_dir)) == before


@pytest.mark.asyncio
async def test_download_osm_data_without_cache_reads_from_the_data_dir(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure `--no-cache` downloads once into the data dir and reads it there."""
    session = ServingSession(md5_line(OSM_BYTES))
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.NONE)

    path = await bna_store.download_osm_data(
        cast("aiohttp.ClientSession", session), REGION
    )

    assert path == tmp_path / "osm" / REGION_FILE
    assert path.read_bytes() == OSM_BYTES
    assert not (tmp_path / REGION_FILE).exists()
    assert not (tmp_path / CHECKSUM_FILE).exists()
    assert session.requested == [REGION_FILE, CHECKSUM_FILE]


@pytest.mark.asyncio
async def test_download_osm_data_cache_only_fills_the_cache(
    stores: tuple[pathlib.Path, pathlib.Path],
) -> None:
    """Ensure the cache warmer stores both files, without validating them."""
    data_dir, cache_dir = stores
    # A checksum that does not match: only filling the cache must not check it.
    session = ServingSession(md5_line(b"something else"))

    key = await custom_store(data_dir, cache_dir).download_osm_data(
        cast("aiohttp.ClientSession", session), REGION, cache_only=True
    )

    assert key == pathlib.Path("osm") / REGION_FILE
    assert (cache_dir / "osm" / REGION_FILE).read_bytes() == OSM_BYTES
    assert (cache_dir / "osm" / CHECKSUM_FILE).exists()
    assert list(data_dir.iterdir()) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("in_data_store", [False, True])
async def test_download_osm_data_ignores_permissions(
    stores: tuple[pathlib.Path, pathlib.Path],
    monkeypatch: pytest.MonkeyPatch,
    *,
    in_data_store: bool,
) -> None:
    """Ensure the region file is located without checking any permission."""
    data_dir, cache_dir = stores
    write_region_files(data_dir if in_data_store else cache_dir / "osm")

    def forbidden(*_: object, **__: object) -> bool:
        pytest.fail("the region file must be located without os.access")

    monkeypatch.setattr(os, "access", forbidden)
    session = cast("aiohttp.ClientSession", NoDownloadSession())

    path = await custom_store(data_dir, cache_dir).download_osm_data(session, REGION)

    expected = data_dir if in_data_store else cache_dir / "osm"
    assert path == expected / REGION_FILE


def test_local_cache_dir_requires_a_local_cache(tmp_path: pathlib.Path) -> None:
    """Ensure a cache that is not a local directory is refused clearly."""
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.NONE)
    bna_store.cache = MemoryStore()
    with pytest.raises(ValueError, match="not a MemoryStore"):
        bna_store.local_cache_dir()
