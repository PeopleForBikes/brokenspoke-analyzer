"""Tests for the datastore module."""

from __future__ import annotations

import os
import stat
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
async def test_fetch_to_a_read_only_cache_fails_before_downloading(
    tmp_path: pathlib.Path, read_only_cache: pathlib.Path, path: str
) -> None:
    """Ensure a file missing from a read-only cache fails before its download."""
    bna_store = datastore.BNADataStore(
        tmp_path / "data", datastore.CacheType.CUSTOM, custom_dir=read_only_cache
    )
    session = RecordingSession()

    with pytest.raises(datastore.ReadOnlyCacheError, match=f"`{path}` is missing"):
        await bna_store.fetch_to_cache(
            cast("aiohttp.ClientSession", session),
            "https://example.com/missing.txt",
            path,
        )

    assert session.urls == []
    assert cache_files(read_only_cache) == ["census/cached.txt"]


@pytest.mark.asyncio
async def test_fetch_to_a_writable_cache_leaves_only_the_file(
    tmp_path: pathlib.Path,
) -> None:
    """Ensure the write check leaves nothing behind in a writable cache."""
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
    assert cache_files(cache_dir) == ["census/new.txt"]
    assert (cache_dir / "census" / "new.txt").read_bytes() == b"downloaded"
