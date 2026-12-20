"""Define the Datastores."""

from __future__ import annotations

import asyncio
import enum
import errno
import pathlib
import re
import tempfile
from typing import TYPE_CHECKING

import aiohttp
import geopandas
from loguru import logger
from obstore import exceptions as obstore_exceptions
from obstore.store import (
    LocalStore,
    from_url,
)
from osmnx import (
    geocoder,
    settings,
)
from osmnx._errors import InsufficientResponseError

from bna.lib import (
    constant,
    file_utils,
)
from bna.lib.core import (
    analysis,
    datasource,
    downloader,
)
from bna.lib.core.datasource import (
    CountySubdivisionAdapter,
    PlaceAdapter,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterable

    from obstore.store import ObjectStore

    # What the analyzer writes into the cache: obstore accepts more.
    PutInput = bytes | pathlib.Path | AsyncIterable[bytes]


CHUNK_SIZE = 5 * 1024 * 1024  # 5MB

# HTTP statuses worth retrying: the server is overloaded, rate limiting, or timed
# out. Any other error status (e.g. 403 when being blocked, 404) fails right away.
RETRYABLE_HTTP_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})


def is_retryable(exc: BaseException) -> bool:
    """
    Check whether a download error is transient and worth retrying.

    Parameters:
        exc: the exception raised while downloading.

    Returns:
        ``True`` for timeouts, connection failures, truncated payloads and
        retryable HTTP statuses, ``False`` otherwise.

    Example:
        >>> import aiohttp
        >>> is_retryable(TimeoutError())
        True
        >>> is_retryable(aiohttp.ServerDisconnectedError())
        True
        >>> def http_error(status):
        ...     return aiohttp.ClientResponseError(None, (), status=status)
        >>> is_retryable(http_error(503))
        True
        >>> is_retryable(http_error(403))
        False
        >>> is_retryable(ValueError())
        False
    """
    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status in RETRYABLE_HTTP_STATUSES
    return isinstance(
        exc,
        TimeoutError | aiohttp.ClientConnectionError | aiohttp.ClientPayloadError,
    )


def exists(store: ObjectStore, path: str) -> bool:
    """
    Check whether a file already exists in a store.

    Example:
        >>> import obstore
        >>> from obstore.store import MemoryStore
        >>> store = MemoryStore()
        >>> exists(store, "does_not_exist.txt")
        False

        >>> with obstore.open_writer(store, "new_file.csv") as writer:
        >>>      writer.write(b"col1,col2,col3")
        >>> exists(store, "new_file.csv")
        True
    """
    try:
        store.head(path)
    except FileNotFoundError:
        return False
    else:
        return True


class ReadOnlyCacheError(Exception):
    """Raised when a file is missing from a cache that cannot be written."""


# The OS error codes meaning that the file system refuses the write.
PERMISSION_ERRNOS = frozenset({errno.EPERM, errno.EACCES, errno.EROFS})

# How Rust formats an OS error, which obstore's local store only reports as text.
RUST_OS_ERROR = re.compile(r"\(os error (\d+)\)")


def is_permission_error(exc: BaseException) -> bool:
    """
    Tell whether a failed write was refused for lack of permission.

    A full disk, a missing directory or a network error is not one: only a
    store denying the write, or a read-only file system, are.

    obstore's local store raises a `GenericError` carrying the OS error code in
    its message only, formatted by Rust as `(os error 13)`.

    Parameters:
        exc: the exception raised by the write.

    Returns:
        `True` if the write was refused for lack of permission.

    Example:
        >>> import errno
        >>> from obstore.exceptions import GenericError
        >>> is_permission_error(PermissionError(errno.EACCES, "Permission denied"))
        True
        >>> is_permission_error(OSError(errno.ENOSPC, "No space left on device"))
        False
        >>> is_permission_error(GenericError("x: Read-only file system (os error 30)"))
        True
        >>> is_permission_error(GenericError("x: No space left (os error 28)"))
        False
    """
    if isinstance(exc, obstore_exceptions.PermissionDeniedError):
        return True
    if isinstance(exc, OSError):
        return exc.errno in PERMISSION_ERRNOS
    if isinstance(exc, obstore_exceptions.GenericError):
        return any(
            int(code) in PERMISSION_ERRNOS for code in RUST_OS_ERROR.findall(str(exc))
        )
    return False


class CacheType(enum.Enum):
    """Define the types of caching strategies available to retrieve store artifacts."""

    NONE = 0
    USER_CACHE = 1
    CUSTOM = 2


class BNADataStore:
    """Define the BNA data store."""

    def __init__(
        self,
        path: pathlib.Path,
        cache_type: CacheType,
        *,
        mirror: str | None = None,
        custom_dir: pathlib.Path | None = None,
        retries: int = constant.DEFAULT_RETRIES,
        retry_delay: float = constant.DEFAULT_RETRY_DELAY,
    ) -> None:
        """
        Initialize the BNA data store.

        This will create or load the data and the cache stores.

        The data store is ALWAYS a local directory.
        The cache store is the user cache directory, whose location varies
        depending on the OS. It however be overridden to be a custom location if
        needed.

        If a mirror is specified, it is used instead of the original URL.

        The cache may be read-only, as long as it already holds every file it
        is asked for: a missing file raises `ReadOnlyCacheError` as soon as its
        write is refused, before its content is downloaded.

        Downloads failing with a transient error (see `is_retryable`) are
        retried up to `retries` times, waiting `retry_delay` seconds before the
        first retry and doubling the delay after each one.

        Raises:
            ValueError: if `path` is not absolute, if `retries` or
                `retry_delay` is negative, or if `cache_type` is `CUSTOM`
                without a `custom_dir`.
        """
        # `path` MUST start with '/'.
        if not str(path).startswith("/"):
            raise ValueError(f"path must start with '/': {path}")
        if retries < 0:
            raise ValueError(f"retries must be positive or zero: {retries}")
        if retry_delay < 0:
            raise ValueError(f"retry_delay must be positive or zero: {retry_delay}")
        self.retries = retries
        self.retry_delay = retry_delay

        # Define the common data store options.
        client_options = {"timeout": "1h"}

        # Create the data store.
        self.store = from_url(
            f"file://{path}",
            client_options=client_options,
            mkdir=True,
        )  # ty:ignore[no-matching-overload]

        # Create the cache store based on the selected strategy.
        match cache_type:
            case CacheType.NONE:
                url = f"file://{path}"
            case CacheType.USER_CACHE:
                url = f"file://{file_utils.get_user_cache_dir()}"
            case CacheType.CUSTOM:
                if not custom_dir:
                    raise ValueError("a custom directory must be specified")
                url = f"file://{custom_dir}"
        self.cache = from_url(url, client_options=client_options)  # ty:ignore[no-matching-overload]

        # Set the mirror if any was provided.
        self.mirror = mirror

    def is_cached(self, path: str) -> bool:
        """Check whether a file already exists in the cache store."""
        return exists(self.cache, path)

    def is_stored(self, path: str) -> bool:
        """Check whether a file already exists in the data store."""
        return exists(self.store, path)

    def local_cache_dir(self) -> pathlib.Path:
        """
        Return the local directory of the cache store.

        Returns:
            The directory the cache store reads from and writes to.

        Raises:
            ValueError: if the cache store is not a local directory, such as the
                S3 store `bna-cache-warmer s3` uses.

        Example:
            >>> import tempfile
            >>> with tempfile.TemporaryDirectory() as tmpdir:
            >>>     store = BNADataStore(pathlib.Path(tmpdir), CacheType.NONE)
            >>>     print(store.local_cache_dir().samefile(tmpdir))
            True
        """
        # Every obstore store has a `prefix`, but only a local store's is a
        # directory: the S3, GCS and Azure ones are object key prefixes.
        prefix = self.cache.prefix if isinstance(self.cache, LocalStore) else None
        if prefix is None:
            kind = type(self.cache).__name__
            raise ValueError(f"the cache must be a local directory, not a {kind}")
        return prefix

    async def put_to_cache(self, path: str, data: PutInput) -> None:
        """
        Write a missing file into the cache.

        Parameters:
            path: the cache path of the missing file.
            data: the content of the file.

        Raises:
            ReadOnlyCacheError: if the cache refuses the write for lack of
                permission (see `is_permission_error`).

        Example:
            >>> import asyncio, pathlib, tempfile
            >>> from obstore.store import MemoryStore
            >>> data_dir = pathlib.Path(tempfile.mkdtemp())
            >>> store = BNADataStore(data_dir, CacheType.NONE)
            >>> store.cache = MemoryStore()
            >>> asyncio.run(store.put_to_cache("census/file.zip", b"zip"))
            >>> store.is_cached("census/file.zip")
            True
        """
        try:
            await self.cache.put_async(path, data)
        except (obstore_exceptions.BaseError, OSError) as exc:
            if is_permission_error(exc):
                raise ReadOnlyCacheError(
                    f"`{path}` is missing from the cache {self.cache!r}, "
                    f"which cannot be written: {exc}"
                ) from exc
            raise

    async def copy_to_store(
        self,
        path: str,
        destination: str | None = None,
    ) -> None:
        """Copy a file from the cache to the store."""
        if not self.is_cached(path):
            raise FileNotFoundError(f"{path} was not found in the cache")

        # Change the destination path if we do not want it to match the source path.
        destination_path = destination or path

        # Copy the file if it does not already exist in the store.
        if self.is_stored(destination_path):
            return
        res = await self.cache.get_async(path)
        await self.store.put_async(destination_path, res)

    async def _cleanup_partial_cache(self, path: str) -> None:
        """Delete a partially written cache artifact if the cache store supports it."""
        delete_async = getattr(self.cache, "delete_async", None)
        if callable(delete_async):
            try:
                await delete_async(path)
            except FileNotFoundError:
                return
            except (obstore_exceptions.BaseError, OSError) as exc:
                logger.warning(
                    "failed to delete partial cache object %s: %s",
                    path,
                    exc,
                )
            return

        delete_sync = getattr(self.cache, "delete", None)
        if callable(delete_sync):
            try:
                delete_sync(path)
            except FileNotFoundError:
                return
            except (obstore_exceptions.BaseError, OSError) as exc:
                logger.warning(
                    "failed to delete partial cache object %s: %s",
                    path,
                    exc,
                )
            return

        logger.warning(
            "cache store does not support delete; partial artifact may remain: %s",
            path,
        )

    async def fetch_to_cache(
        self,
        session: aiohttp.ClientSession,
        url: str,
        path: str,
    ) -> None:
        """
        Fetch a file into the cache, retrying on transient errors.

        Nothing is written to the cache when the file is already there.

        Raises:
            ReadOnlyCacheError: if the file is missing and the cache refuses
                its write, which is not retried.
            aiohttp.ClientError: if the download fails with a non-retryable
                error, or if it still fails after all the retries.
            TimeoutError: if the download still times out after all the
                retries.
        """
        logger.debug(f"fetching {url}")
        # Check whether the file already exists in the cache.
        if self.is_cached(path):
            logger.debug(f"{path} was cached")
            return

        # If not, download it from the url and store it into the cache data store.
        attempt = 0
        while True:
            try:
                await self.download_to_cache(session, url, path)
            except (aiohttp.ClientError, TimeoutError) as exc:
                if attempt >= self.retries or not is_retryable(exc):
                    raise
                delay = self.retry_delay * 2**attempt
                attempt += 1
                logger.warning(
                    f"failed to fetch {url} ({exc!r}), "
                    f"retry {attempt}/{self.retries} in {delay:g}s"
                )
                await asyncio.sleep(delay)
            else:
                return

    async def download_to_cache(
        self,
        session: aiohttp.ClientSession,
        url: str,
        path: str,
    ) -> None:
        """
        Download a file into the cache, removing any partial artifact on error.

        A cache refusing the write fails on the first chunk: nothing more is
        downloaded, and nothing is left to remove.

        Raises:
            ReadOnlyCacheError: if the cache refuses the write.
        """
        async with session.get(url) as resp:
            resp.raise_for_status()
            try:
                await self.put_to_cache(path, resp.content.iter_chunked(CHUNK_SIZE))
            except ReadOnlyCacheError:
                raise
            except (
                aiohttp.ClientError,
                obstore_exceptions.BaseError,
                OSError,
                RuntimeError,
            ):
                await self._cleanup_partial_cache(path)
                raise

    async def fetch(
        self,
        session: aiohttp.ClientSession,
        url: str,
        path: str,
        *,
        cache_only: bool = False,
    ) -> None:
        """Fetch a file from a URL."""
        await self.fetch_to_cache(session, url, path)
        if not cache_only:
            await self.copy_to_store(path)

    async def fetch_from_source(
        self,
        session: aiohttp.ClientSession,
        source: datasource.SourceAdapter,
        *,
        cache_only: bool = False,
    ) -> None:
        """Fetch file(s) from a SourceAdapter."""
        for url in source.urls:
            path = str(source.subpath / url.name)
            await self.fetch_to_cache(session, str(url), path)
            if not cache_only:
                await self.copy_to_store(path, url.name)
        if not cache_only:
            datastore = self.store.prefix
            source.prepare(datastore)
            source.validate(datastore)

    async def clear_source(
        self,
        source: datasource.SourceAdapter,
        *,
        cache_only: bool = False,
    ) -> None:
        """
        Delete every object stored under the sub-directory of a source.

        Parameters:
            source: the source to clear.
            cache_only: leave the data store as it is.

        Example:
            >>> import asyncio, pathlib, tempfile
            >>> from obstore.store import MemoryStore
            >>> data_dir = pathlib.Path(tempfile.mkdtemp())
            >>> store = BNADataStore(data_dir, CacheType.NONE)
            >>> store.cache = MemoryStore()
            >>> asyncio.run(store.put_to_cache("osm/region.osm.pbf", b"pbf"))
            >>> source = datasource.OSMAdapter("all")
            >>> asyncio.run(store.clear_source(source, cache_only=True))
            >>> store.is_cached("osm/region.osm.pbf")
            False
        """
        stores = [self.cache] if cache_only else [self.cache, self.store]
        for store in stores:
            # A sub-directory is a prefix, not an object: deleting it directly
            # does nothing or fails, depending on the store.
            objects = await store.list(prefix=str(source.subpath)).collect_async()
            await store.delete_async([meta["path"] for meta in objects])

    async def put(
        self,
        path: str,
        file: pathlib.Path,
        *,
        cache_only: bool = False,
    ) -> None:
        """Put a file into the data store."""
        logger.debug(f"Putting file {path} into the store from {file}")

        # Check whether the file already exists in the cache.
        if not self.is_cached(path):
            logger.debug(f"Putting file {file} into the cache at {path}")
            await self.put_to_cache(path, file)
        else:
            logger.debug(f"{path} was cached")

        # Put the file in the store if needed.
        if not cache_only:
            logger.debug(f"Putting file {file} into the store at {path}")
            await self.copy_to_store(path)

    # --------------------------------------------------------------------------
    # Download helpers
    # --------------------------------------------------------------------------
    async def download_state_speed_limits(
        self,
        session: aiohttp.ClientSession,
        *,
        cache_only: bool = False,
    ) -> None:
        """Download the state speed limits."""
        s = datasource.StateSpeedLimitAdapter()
        await self.fetch_from_source(session, s, cache_only=cache_only)

    async def download_city_speed_limits(
        self,
        session: aiohttp.ClientSession,
        *,
        cache_only: bool = False,
    ) -> None:
        """Download the city speed limits."""
        s = datasource.CitySpeedLimitAdapter()
        await self.fetch_from_source(session, s, cache_only=cache_only)

    async def download_lodes_data(
        self,
        session: aiohttp.ClientSession,
        state_abbrev: str,
        lodes_year: int | None = None,
        *,
        cache_only: bool = False,
    ) -> None:
        """Download employment data from the US census website."""
        state_abbrev = state_abbrev.lower()

        # Puerto Rico is part of the US but the US Census Bureau never collected
        # employment data. As a result we are just skipping it.
        if state_abbrev == "pr":
            logger.warning(f"There is no LODES data for the state of '{state_abbrev}'")
            return

        # Autodetect latest LODES year if not specified.
        if not lodes_year:
            lodes_year = await downloader.autodetect_latest_lodes_year(
                session,
                state_abbrev,
            )
        s = datasource.LodesAdapter(state_abbrev, lodes_year, self.mirror)
        await self.fetch_from_source(session, s, cache_only=cache_only)

    async def download_2020_census_blocks(
        self,
        session: aiohttp.ClientSession,
        state_fips: str,
        *,
        cache_only: bool = False,
    ) -> None:
        """Download a 2020 census tabulation block code for a specific state."""
        s = datasource.CensusAdapter(state_fips, self.mirror)
        await self.fetch_from_source(session, s, cache_only=cache_only)

    async def download_worldpop(
        self,
        session: aiohttp.ClientSession,
        country_iso_3166: str,
        year: int,
        boundary_file: pathlib.Path,
        *,
        cache_only: bool = False,
    ) -> None:
        """
        Download a WorldPop 1km resolution geoTIFF for a specific country.

        Default year to current year
        """
        s = datasource.WorldPopAdapter(
            country_iso_3166, year, boundary_file, self.mirror
        )
        await self.fetch_from_source(session, s, cache_only=cache_only)

    async def download_osm_data(
        self,
        session: aiohttp.ClientSession,
        region: str,
        *,
        cache_only: bool = False,
    ) -> pathlib.Path:
        """
        Retrieve the region file from Geofabrik or BBBike, and locate it.

        The region file and its checksum file are never copied into the data
        store: they are read where they are. A region file already in the data
        store, put there by a user or copied by an earlier run, takes precedence
        over the cached one and is used without any download. Otherwise both
        files are fetched into the cache, if needed, and read from there.

        The choice only depends on which files exist, never on permissions, so
        it is the same with a writable local cache and a read-only volume.

        Parameters:
            session: the HTTP session used for downloads.
            region: the region to retrieve, as given to the analyzer.
            cache_only: only fill the cache, for the cache warmer: no validation.

        Returns:
            The full path of the region file to use, or with `cache_only`, its
            key in the cache.

        Raises:
            ValueError: if the region file must be read from the cache but the
                cache is not a local directory, if its checksum file is missing,
                or if the region file does not match it.
        """
        source = datasource.OSMAdapter(region, self.mirror)
        region_file = source.files[0].name
        cache_keys = [(str(url), str(source.subpath / url.name)) for url in source.urls]

        # The cache warmer only fills the cache.
        if cache_only:
            for url, key in cache_keys:
                await self.fetch_to_cache(session, url, key)
            return pathlib.Path(cache_keys[0][1])

        # A region file in the data store takes precedence over the cache.
        if self.is_stored(region_file):
            location = pathlib.Path(self.store.prefix)
        else:
            for url, key in cache_keys:
                await self.fetch_to_cache(session, url, key)
            location = self.local_cache_dir() / source.subpath

        source.validate(location)
        return location / region_file

    async def cache_city_boundary(
        self,
        boundary_gdf: geopandas.GeoDataFrame,
        cached_boundary_files: list[pathlib.Path],
    ) -> None:
        """
        Export a city boundary into the cache, as a shapefile and as GeoJSON.

        The files are exported to a temporary directory first, so that the
        cache is only written through `put_to_cache`, which reports a read-only
        cache.

        The boundary files all share the same directory and the same stem.

        Parameters:
            boundary_gdf: the city boundary.
            cached_boundary_files: the cache paths of the boundary files.

        Raises:
            ReadOnlyCacheError: if one of the files is missing from the cache
                and the cache refuses its write.
        """
        with tempfile.TemporaryDirectory() as tmp:
            export_dir = pathlib.Path(tmp)
            boundary_file = export_dir / cached_boundary_files[0].stem
            boundary_shapefile = boundary_file.with_suffix(".shp")
            logger.debug(f"Exporting boundary shapefile to {boundary_shapefile}")
            boundary_gdf.to_file(boundary_shapefile, encoding="utf-8")
            boundary_geojson_file = boundary_file.with_suffix(".geojson")
            logger.debug(f"Exporting boundary geojson file to {boundary_geojson_file}")
            boundary_gdf.to_file(boundary_geojson_file)

            for f in cached_boundary_files:
                if not self.is_cached(str(f)):
                    await self.put_to_cache(str(f), export_dir / f.name)

    async def download_city_boundaries(
        self,
        session: aiohttp.ClientSession,
        structured_query: dict[str, str],
        text_query: str,
        slug: str,
        year: int = 2025,
        fips_code: str | None = None,
        *,
        cache_only: bool = False,
    ) -> None:
        """Retrieve the city boundaries file."""
        cache_key = "boundary"
        cache_path = pathlib.Path(cache_key)
        extensions = {".geojson", ".cpg", ".dbf", ".prj", ".shp", ".shx"}
        boundary_file_name_stem = pathlib.Path(slug)
        cached_boundary_files = [
            cache_path / boundary_file_name_stem.with_suffix(ext) for ext in extensions
        ]

        prefix = self.cache.prefix / cache_path
        logger.debug(f"{prefix=}")

        # Check if the boundary file was already cached.
        if all(self.is_cached(str(f)) for f in cached_boundary_files):
            if cache_only:
                return

            # Copy the boundary files to the store if needed.
            logger.debug(
                f"Boundary files `{prefix / boundary_file_name_stem}.*` are cached. "
                "Copying them to the store..."
            )
            for f in cached_boundary_files:
                await self.copy_to_store(str(f), f.name)
            return

        # Check if the city is outside of the US.
        if fips_code is None or fips_code == constant.DEFAULT_CITY_FIPS_CODE:
            # Use OSMNX to fetch the boundaries
            settings.use_cache = False
            logger.debug(f"Query used to retrieve the boundaries: {structured_query}")
            try:
                boundary_gdf = geocoder.geocode_to_gdf(structured_query)
                analysis.ensure_gdf_class_boundary(boundary_gdf)
            except TypeError, InsufficientResponseError:
                boundary_gdf = geocoder.geocode_to_gdf(text_query)
                analysis.ensure_gdf_class_boundary(boundary_gdf)

            # Remove the display_name series to ensure there are no international
            # characters in the dataframe. The import will fail if the analyzer finds
            # non US characters.
            # https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/24
            boundary_gdf.drop("display_name", axis=1, inplace=True)

        else:
            state_fips = fips_code[:2]
            city_fips = fips_code[2:]

            # Fetch the Place dataset.
            source = PlaceAdapter(year=year, state_fips=state_fips, mirror=self.mirror)
            await self.fetch_from_source(session, source, cache_only=cache_only)
            dataset = self.cache.prefix / source.keyed_files[0]
            places = geopandas.read_file(dataset)
            boundary_gdf = places[places["PLACEFP"] == city_fips]

            # Fetch the County Subdivision dataset if nothing was found in the
            # place dataset.
            if boundary_gdf.empty:
                logger.debug(
                    f"Cannot find Place with FIPS code: {state_fips}, "
                    f"trying the County Subdivisions table...",
                )
                source = CountySubdivisionAdapter(
                    year=year, state_fips=state_fips, mirror=self.mirror
                )
                await self.fetch_from_source(session, source, cache_only=cache_only)
                dataset = self.cache.prefix / source.keyed_files[0]
                county_subdivisions = geopandas.read_file(dataset)
                boundary_gdf = county_subdivisions[
                    county_subdivisions["COUSUBFP"] == city_fips
                ]
                if boundary_gdf.empty:
                    raise ValueError(
                        "cannot extract the city boundaries from the Place and County "
                        f"Subdivision datasets with state FIPS code: {state_fips}"
                    )

        await self.cache_city_boundary(boundary_gdf, cached_boundary_files)

        # Copy the boundary files to the store if needed.
        if not cache_only:
            for f in cached_boundary_files:
                await self.copy_to_store(str(f), f.name)
