"""Tests for the datastore module."""

from __future__ import annotations

import os
import stat
from typing import (
    TYPE_CHECKING,
    cast,
)

import geopandas
import pytest
from obstore import exceptions as obstore_exceptions
from obstore.store import MemoryStore
from shapely.geometry import box

from bna.lib import (
    datastore,
)

if TYPE_CHECKING:
    import pathlib
    from collections.abc import Iterator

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


class ChunkedContent:
    def __init__(self, body: bytes) -> None:
        self.body = body

    async def iter_chunked(self, _size: int):
        yield self.body


class RecordingResponse(DummyResponse):
    def __init__(self, body: bytes) -> None:
        self.content = ChunkedContent(body)


class RecordingSession:
    """Serve a fixed body, and record the requested URLs."""

    def __init__(self, body: bytes = b"downloaded") -> None:
        self.body = body
        self.urls: list[str] = []

    def get(self, url: str) -> RecordingResponse:
        self.urls.append(url)
        return RecordingResponse(self.body)


def cache_files(cache_dir: pathlib.Path) -> list[str]:
    return sorted(
        str(f.relative_to(cache_dir)) for f in cache_dir.rglob("*") if f.is_file()
    )


def cache_entries(cache_dir: pathlib.Path) -> list[str]:
    """List the files and the directories of the cache."""
    return sorted(str(f.relative_to(cache_dir)) for f in cache_dir.rglob("*"))


def set_read_only(root: pathlib.Path, *, read_only: bool) -> None:
    write = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
    for d in [root, *root.rglob("*")]:
        mode = d.stat().st_mode
        d.chmod(mode & ~write if read_only else mode | stat.S_IWUSR)


@pytest.fixture
def read_only_cache(tmp_path: pathlib.Path) -> Iterator[pathlib.Path]:
    """Yield a cache directory holding one file, made read-only."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root ignores the permission bits")
    cache_dir = tmp_path / "cache"
    (cache_dir / "census").mkdir(parents=True)
    (cache_dir / "census" / "cached.txt").write_bytes(b"cached")
    set_read_only(cache_dir, read_only=True)
    yield cache_dir
    set_read_only(cache_dir, read_only=False)


@pytest.mark.asyncio
async def test_fetch_from_a_read_only_cache(
    tmp_path: pathlib.Path, read_only_cache: pathlib.Path
) -> None:
    """Ensure a cached file is used from a read-only cache, with no download."""
    bna_store = datastore.BNADataStore(
        tmp_path / "data", datastore.CacheType.CUSTOM, custom_dir=read_only_cache
    )
    session = RecordingSession()

    await bna_store.fetch(
        cast("aiohttp.ClientSession", session),
        "https://example.com/cached.txt",
        "census/cached.txt",
    )

    assert session.urls == []
    assert (tmp_path / "data" / "census" / "cached.txt").read_bytes() == b"cached"
    assert cache_files(read_only_cache) == ["census/cached.txt"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["census/missing.txt", "lodes/missing.txt"])
async def test_fetch_to_a_read_only_cache_fails_without_retrying(
    tmp_path: pathlib.Path, read_only_cache: pathlib.Path, path: str
) -> None:
    """
    Ensure a file missing from a read-only cache fails at once, naming the file.

    This also guards the parsing of obstore's local store errors: should their
    wording change, the error would no longer be recognized here.
    """
    bna_store = datastore.BNADataStore(
        tmp_path / "data", datastore.CacheType.CUSTOM, custom_dir=read_only_cache
    )
    session = RecordingSession()

    with pytest.raises(
        datastore.ReadOnlyCacheError, match=f"`{path}` is missing"
    ) as exc_info:
        await bna_store.fetch_to_cache(
            cast("aiohttp.ClientSession", session),
            "https://example.com/missing.txt",
            path,
        )

    assert isinstance(exc_info.value.__cause__, obstore_exceptions.GenericError)
    assert session.urls == ["https://example.com/missing.txt"]
    assert cache_entries(read_only_cache) == ["census", "census/cached.txt"]


@pytest.mark.asyncio
async def test_fetch_to_a_writable_cache_leaves_only_the_file(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure fetching into a writable cache leaves only the file behind."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    bna_store = datastore.BNADataStore(
        tmp_path / "data", datastore.CacheType.CUSTOM, custom_dir=cache_dir
    )
    session = RecordingSession()

    await bna_store.fetch_to_cache(
        cast("aiohttp.ClientSession", session),
        "https://example.com/new.txt",
        "census/new.txt",
    )

    assert session.urls == ["https://example.com/new.txt"]
    assert cache_entries(cache_dir) == ["census", "census/new.txt"]
    assert (cache_dir / "census" / "new.txt").read_bytes() == b"downloaded"


class FailingStore:
    """A cache store refusing every write with a given error."""

    def __init__(self, error: Exception) -> None:
        self.error = error
        self.deleted: list[str] = []

    def head(self, path: str) -> None:
        raise FileNotFoundError(path)

    async def put_async(self, _path: str, data: object) -> None:
        # Consume the first chunk, as a store does before failing.
        if hasattr(data, "__anext__"):
            await anext(data)  # ty:ignore[invalid-argument-type]
        raise self.error

    async def delete_async(self, path: str) -> None:
        self.deleted.append(path)


@pytest.mark.asyncio
async def test_fetch_to_a_store_denying_the_write_fails(tmp_path: pathlib.Path) -> None:
    """Ensure a remote store denying the write is reported as read-only."""
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.USER_CACHE)
    store = FailingStore(obstore_exceptions.PermissionDeniedError("403 Forbidden"))
    bna_store.cache = store

    with pytest.raises(datastore.ReadOnlyCacheError, match="403 Forbidden"):
        await bna_store.fetch_to_cache(
            cast("aiohttp.ClientSession", RecordingSession()),
            "https://example.com/missing.txt",
            "census/missing.txt",
        )

    assert store.deleted == []


@pytest.mark.asyncio
async def test_fetch_to_a_full_cache_is_not_reported_as_read_only(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure a write failing for another reason keeps its own error."""
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.USER_CACHE)
    store = FailingStore(
        obstore_exceptions.GenericError("x: No space left on device (os error 28)")
    )
    bna_store.cache = store

    with pytest.raises(obstore_exceptions.GenericError, match="No space left"):
        await bna_store.fetch_to_cache(
            cast("aiohttp.ClientSession", RecordingSession()),
            "https://example.com/missing.txt",
            "census/missing.txt",
        )

    assert store.deleted == ["census/missing.txt"]


def geocode_somewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the geocoder return a square boundary, without any request."""
    boundary = geopandas.GeoDataFrame(
        {"class": ["boundary"], "display_name": ["Somewhere"]},
        geometry=[box(0, 0, 1, 1)],
        crs="EPSG:4326",
    )  # ty:ignore[no-matching-overload]
    monkeypatch.setattr(datastore.geocoder, "geocode_to_gdf", lambda _: boundary)


BOUNDARY_FILES = [
    f"somewhere.{ext}" for ext in ["cpg", "dbf", "geojson", "prj", "shp", "shx"]
]


@pytest.mark.asyncio
async def test_city_boundaries_in_a_writable_cache(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ensure the boundaries go under `boundary/` in the cache, at the store root."""
    geocode_somewhere(monkeypatch)
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    data_dir = tmp_path / "data"
    bna_store = datastore.BNADataStore(
        data_dir, datastore.CacheType.CUSTOM, custom_dir=cache_dir
    )

    await bna_store.download_city_boundaries(
        cast("aiohttp.ClientSession", RecordingSession()),
        {"city": "Somewhere"},
        "Somewhere",
        "somewhere",
    )

    assert cache_entries(cache_dir) == [
        "boundary",
        *(f"boundary/{f}" for f in BOUNDARY_FILES),
    ]
    assert cache_files(data_dir) == BOUNDARY_FILES


@pytest.mark.asyncio
async def test_city_boundaries_in_a_read_only_cache(
    tmp_path: pathlib.Path,
    read_only_cache: pathlib.Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure missing boundaries in a read-only cache fail, naming a missing file."""
    geocode_somewhere(monkeypatch)
    bna_store = datastore.BNADataStore(
        tmp_path / "data", datastore.CacheType.CUSTOM, custom_dir=read_only_cache
    )

    with pytest.raises(
        datastore.ReadOnlyCacheError, match=r"`boundary/somewhere\.\w+` is missing"
    ):
        await bna_store.download_city_boundaries(
            cast("aiohttp.ClientSession", RecordingSession()),
            {"city": "Somewhere"},
            "Somewhere",
            "somewhere",
        )

    assert cache_entries(read_only_cache) == ["census", "census/cached.txt"]
