"""Tests for the datastore module."""

from __future__ import annotations

import hashlib
import io
import os
import pathlib
import re
import stat
from typing import (
    TYPE_CHECKING,
    cast,
)

import geopandas
import pytest
from loguru import logger
from obstore import exceptions as obstore_exceptions
from obstore.store import MemoryStore
from rich.console import Console
from shapely.geometry import box

from bna.lib import (
    datastore,
)

if TYPE_CHECKING:
    from collections.abc import (
        AsyncIterator,
        Iterator,
    )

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


class FailingWriteStore:
    """A cache store refusing every write with a given error, without delete."""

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


class FailingStore(FailingWriteStore):
    """A cache store refusing writes, whose asynchronous delete succeeds."""

    async def delete_async(self, path: str) -> None:
        self.deleted.append(path)


class FailingDeleteStore(FailingWriteStore):
    """A cache store whose asynchronous delete fails with a given error."""

    def __init__(self, error: Exception, delete_error: Exception) -> None:
        super().__init__(error)
        self.delete_error = delete_error

    async def delete_async(self, path: str) -> None:
        self.deleted.append(path)
        raise self.delete_error


class SyncDeleteStore(FailingWriteStore):
    """A cache store whose only delete method is synchronous and fails."""

    def __init__(self, error: Exception, delete_error: Exception) -> None:
        super().__init__(error)
        self.delete_error = delete_error

    def delete(self, path: str) -> None:
        self.deleted.append(path)
        raise self.delete_error


@pytest.fixture
def warning_messages() -> Iterator[list[str]]:
    """Capture warnings logged through loguru."""
    messages: list[str] = []
    handler_id = logger.add(messages.append, format="{message}", level="WARNING")
    yield messages
    logger.remove(handler_id)


def render_markup(message: str) -> str:
    """Render a log message the way the CLI's RichHandler does."""
    output = io.StringIO()
    Console(file=output, width=200, force_terminal=False).print(
        message, markup=True, highlight=False
    )
    return output.getvalue()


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


@pytest.mark.asyncio
async def test_failed_async_delete_warns_with_markup_escaped(
    tmp_path: pathlib.Path, warning_messages: list[str]
) -> None:
    """Ensure a failed asynchronous delete logs its path and error literally."""
    delete_error = OSError("[green]disk full[/green]")
    store = FailingDeleteStore(
        obstore_exceptions.GenericError("write failed"), delete_error
    )
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.USER_CACHE)
    bna_store.cache = store
    path = "census/[red]missing.txt"

    with pytest.raises(obstore_exceptions.GenericError, match="write failed"):
        await bna_store.fetch_to_cache(
            cast("aiohttp.ClientSession", RecordingSession()),
            "https://example.com/missing.txt",
            path,
        )

    assert store.deleted == [path]
    (message,) = warning_messages
    rendered = render_markup(message)
    assert "failed to delete partial cache object" in rendered
    assert path in rendered
    assert str(delete_error) in rendered


@pytest.mark.asyncio
async def test_failed_sync_delete_warns_with_markup_escaped(
    tmp_path: pathlib.Path, warning_messages: list[str]
) -> None:
    """Ensure a failed synchronous delete logs its path and error literally."""
    delete_error = OSError("[green]disk full[/green]")
    store = SyncDeleteStore(
        obstore_exceptions.GenericError("write failed"), delete_error
    )
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.USER_CACHE)
    bna_store.cache = store
    path = "census/[red]missing.txt"

    with pytest.raises(obstore_exceptions.GenericError, match="write failed"):
        await bna_store.fetch_to_cache(
            cast("aiohttp.ClientSession", RecordingSession()),
            "https://example.com/missing.txt",
            path,
        )

    assert store.deleted == [path]
    (message,) = warning_messages
    rendered = render_markup(message)
    assert "failed to delete partial cache object" in rendered
    assert path in rendered
    assert str(delete_error) in rendered


@pytest.mark.asyncio
async def test_missing_delete_warns_with_markup_escaped(
    tmp_path: pathlib.Path, warning_messages: list[str]
) -> None:
    """Ensure a store without delete warns with its path literally."""
    store = FailingWriteStore(obstore_exceptions.GenericError("write failed"))
    bna_store = datastore.BNADataStore(tmp_path, datastore.CacheType.USER_CACHE)
    bna_store.cache = store
    path = "census/[red]missing.txt"

    with pytest.raises(obstore_exceptions.GenericError, match="write failed"):
        await bna_store.fetch_to_cache(
            cast("aiohttp.ClientSession", RecordingSession()),
            "https://example.com/missing.txt",
            path,
        )

    (message,) = warning_messages
    rendered = render_markup(message)
    assert "cache store does not support delete" in rendered
    assert "partial artifact may remain" in rendered
    assert path in rendered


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
