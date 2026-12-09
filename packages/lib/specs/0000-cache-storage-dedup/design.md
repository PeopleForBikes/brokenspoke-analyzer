# Design Document: Read the OSM region file from the cache

## Overview

`BNADataStore.download_osm_data` stops copying the region file and its checksum
file into the data directory. It returns the full path of the region file to use
instead: the data directory's, when the data directory already holds one (custom
input, or a copy left by an earlier run), otherwise the cache's. The checksum is
verified in that same directory. `prepare` hands that path to `osmium extract`,
which writes the city extract into the data directory as today. Nothing
downstream changes: `import`, `compute` and `export` never read the region file
(spike §2).

The choice of directory depends only on which files exist, never on permissions,
the platform or the cache type. The same code then runs on macOS, Linux, Windows
and in the cloud, whose cache is a read-only volume on another disk
(requirements 1.5; spike §5.7, §5.10). No new abstraction is introduced: the
change stays inside the OSM download path, which v5 keeps (spike §5.11). The
census and LODES sources keep the existing `fetch_from_source` flow.

A regression test then runs the real `prepare_` against a warm cache built in a
temporary directory, for a US city, a WorldPop city and a synthetic-population
city. It compares cache snapshots before and after, refuses any network access,
and stubs `osmium` (requirement 4).

## Architecture

```text
prepare_ (packages/cli/src/bna/cli/prepare.py)
  ├─ download_city_boundaries ──── copy to the data dir (unchanged)
  ├─ download_osm_data ─────────── NEW: no copy, returns the region file path
  │     ├─ data dir holds <region file>? ─ yes ─► validate in the data dir
  │     │                                        └► return <data dir>/<region file>
  │     └─ no ─► fetch_to_cache (pbf, md5) ──► validate in <cache>/osm/
  │                                            └► return <cache>/osm/<region file>
  ├─ analysis.prepare_city_file(data_dir, region_file_path, …)
  │     └─ osmium extract <region_file_path> → <data dir>/<slug>.osm (unchanged)
  └─ census, LODES, speed limits, WorldPop ── fetch_from_source + copy (unchanged)
```

| Setup                    | Cache directory      | Region file read from          |
| ------------------------ | -------------------- | ------------------------------ |
| Default (user cache)     | user cache directory | `<cache>/osm/<region file>`    |
| `--cache-dir <dir>`      | `<dir>`              | `<dir>/osm/<region file>`      |
| Cloud (read-only volume) | the mounted volume   | `<volume>/osm/<region file>`   |
| `--no-cache`             | the data directory   | `<data dir>/osm/<region file>` |
| Region file in data dir  | any                  | `<data dir>/<region file>`     |

With `--no-cache` the cache store is the data directory itself
(`CacheType.NONE`, `datastore.py:170-171`). Today the region file is downloaded
to `<data dir>/osm/` and then copied to `<data dir>/`, so it is held twice.
After the change, it is downloaded once to `<data dir>/osm/` and read from
there.

## Components and Interfaces

### `BNADataStore.download_osm_data` (`packages/lib/src/bna/lib/datastore.py`)

```python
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
    store. A region file already in the data store takes precedence over the
    cached one.

    Returns:
        The full path of the region file to use.

    Raises:
        ValueError: if the region file is read from the cache but the cache is
            not a local directory, if the checksum file is missing, or if the
            region file does not match it.
    """
```

Behaviour:

1. Build `OSMAdapter(region, self.mirror)` as today. Its two URLs give the
   region file name and the checksum file name.
2. **`cache_only=True`** (`bna-cache-warmer`): `fetch_to_cache` both files,
   exactly as `fetch_from_source(…, cache_only=True)` does today, and return the
   region file's cache key as a relative path. Requirement 5.2; the warmer
   ignores the return value.
3. **The data store holds the region file** (`self.is_stored(<region file>)`):
   do not fetch anything. Validate in the data store directory
   (`self.store.prefix`) and return `self.store.prefix / <region file>`.
   Requirements 2.1 and 2.3. Skipping the fetch also means a custom region file
   never triggers a download, so it works with a cold read-only cache.
4. **Otherwise**: `fetch_to_cache` both files (a cache hit is a no-op), then
   resolve the cache directory with `local_cache_dir()`. Validate in
   `<cache dir>/osm` and return `<cache dir>/osm/<region file>`. Requirements
   1.1, 1.2 and 3.1.

The test in step 3 uses existence only. It never calls `os.access` or inspects
permissions (requirement 1.5).

### `BNADataStore.local_cache_dir` (new, same file)

```python
def local_cache_dir(self) -> pathlib.Path:
    """
    Return the local directory of the cache store.

    Raises:
        ValueError: if the cache store is not a local directory.
    """
```

It returns `self.cache.prefix` when `self.cache` is an
`obstore.store.LocalStore` (whose `prefix` is a `pathlib.Path`), and raises
otherwise. `prepare` always builds a local cache (`file://` URLs,
`datastore.py:169-178`). Only `bna-cache-warmer s3` replaces it with an S3
store, and it uses `cache_only=True`, which never reaches this method. The guard
turns a misconfiguration into a clear error instead of an `AttributeError`. Its
name has no leading underscore (team convention).

### `OSMAdapter.validate` (`packages/lib/src/bna/lib/core/datasource.py:432`)

Unchanged signature: `validate(self, datastore: pathlib.Path)`. The argument is
now the directory the region file is read from (cache `osm/` folder or data
directory), not necessarily the data store. Two changes. First, it takes both
file names from `self.files`, the URLs' file names, as `download_osm_data` does,
instead of pyrosm's dataset `name`: they differ for at least one region
(`newyorkcity`), and `validate` would look for a file never fetched. Second,
before comparing the checksum, raise
`ValueError(f"missing checksum file: {region_file_md5}")` when the checksum file
does not exist (requirement 2.2). Today `file_checksum_ok` would raise a bare
`FileNotFoundError` from `read_text`. The mismatch error already names the full
path (`invalid OSM region file: {region_file}`, requirement 3.2). `validate`
only reads, so a mismatch leaves the cache intact (requirement 3.3).

### `prepare_` (`packages/cli/src/bna/cli/prepare.py:144-156`)

```python
region_file_path = await bna_store.download_osm_data(session, osm_region)
...
analysis.prepare_city_file(data_dir, region_file_path, polygon_file, pfb_osm_file)
```

The `region_file_path = data_dir / region_file_name` line goes away.
`prepare_city_file` and `runner.run_osmium_extract` are unchanged: they already
take any path and `resolve(strict=True)` it, and they still write the city
extract into `data_dir` (requirement 1.3). `prepare_city_file` still skips
`osmium` when the city extract already exists.

### Callers

- `run` and `run-with` call `prepare_`, so they need no change.
- `bna-cache-warmer` (`packages/cache-warmer/src/bna/cache_warmer/main.py:200`)
  calls `download_osm_data(…, cache_only=True)` and ignores the result.
- No other code reads the region file from the data directory
  (`grep region_file`, spike §2).

## Data Models

No new data model. The cache layout is unchanged (`osm/<region file>`,
`osm/<region file>.md5`). The data directory loses the region file and its
checksum file when they come from the cache. Everything else in it is unchanged
(boundary files, `population.*`, LODES CSVs, speed limit CSVs, city extract).

## Correctness Properties

1. **No copy**: after `prepare`, a region file or checksum file present in the
   data directory was already there before the run. `prepare` never creates them
   (requirements 1.2, 2.3).
2. **Precedence**: if the data directory holds the region file, `osmium` reads
   that file; otherwise it reads the cache's (requirements 1.1, 2.1).
3. **Same directory for file and checksum**: the region file used and the
   checksum file it is verified against are always in the same directory
   (requirement 3.1).
4. **Permission-blind choice**: the choice of directory depends only on file
   existence, never on permissions, platform or cache type (requirement 1.5).
5. **Warm cache untouched**: with a warm cache, `prepare` creates, modifies or
   deletes nothing in the cache, and makes no network request when the LODES
   year is given (requirements 4.1, 4.2).
6. **Self-sufficient data directory**: everything `import`, `compute` and
   `export` read is in the data directory after `prepare` (requirement 5.1).

## Error Handling

| Condition                                                | Response                                                                                                                            |
| -------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Checksum file missing next to the region file used       | `ValueError: missing checksum file: <path>` (requirement 2.2)                                                                       |
| Region file does not match its checksum                  | `ValueError: invalid OSM region file: <full path>`. Nothing deleted, cache untouched (requirements 3.2, 3.3)                        |
| Region file must come from the cache, cache is not local | `ValueError` from `local_cache_dir()`, naming the store type                                                                        |
| Cache miss with a writable cache                         | Download into the cache as today, then read in place                                                                                |
| Cache miss with a read-only cache                        | Unchanged by this feature: the write fails. The clearer error is #1334's                                                            |
| Corrupt region file in the cache (local)                 | The mismatch error names the cache path; the user deletes that entry, as with any OSM cache entry (never overwritten automatically) |

## Integration

- **Custom input files**: still supported, and still taking precedence
  (requirement 2), as documented in `docs/source/how-to/custom-input-files.md`.
  Only the listing of an automatic run changes (requirement 6).
- **Existing data directories**: untouched. A copied region file left by an
  earlier run is used as a user-provided one (precedence rule), and its copied
  checksum file sits next to it, so re-running an old data directory behaves as
  today.
- **Docker**: `docs/source/about.md` mounts the cache only for `prepare` and
  `run`. `import` and `compute` mount only the data directory, which remains
  sufficient (requirement 5.1).
- **Cloud**: the volume holds `osm/` from `bna-cache-warmer`; `prepare` reads it
  in place and writes only to the data directory. A read-only `--cache-dir` on
  the CLI is #1334's change. The cloud already passes its check (spike §5.10).
- **#1333 and #1334**: independent pull requests to `main`. This feature calls
  neither `gunzip`/`unzip` on the region file nor the CLI option check, so it
  needs neither.
- **v5**: the download layer is out of v5's scope and keeps `osmium`/`pyosmium`
  reading the region file, so this change carries over (spike §5.11).

## Testing Strategy

The quality command is `just ci` (lint, docs, test, check-wheels). Unit tests
run on Linux CI without `osmium`, PostgreSQL or network.

### Library: `packages/lib/tests/test_datastore.py`

Real temporary directories (so the stores are `LocalStore`s), a region pyrosm
knows offline (for example `delaware`), and fixture files: a few bytes for the
region file, and its real MD5 in the checksum file. A session double whose `get`
fails the test proves that no download happens on cache hits.

- reads from the cache: returns `<cache>/osm/<region file>`, and the data store
  holds neither file afterwards (1.1, 1.2).
- user-provided precedence: with the region and checksum files in the data
  store, returns the data store path, makes no request, and leaves both files
  byte-identical (2.1, 2.3).
- user-provided without a checksum: `ValueError` naming the missing checksum
  file (2.2).
- checksum mismatch in the cache: `ValueError` naming the full cache path, and
  the cache files byte-identical (3.2, 3.3).
- `--no-cache` (`CacheType.NONE`): the download goes to `<data dir>/osm/` (a
  session double serving the bytes), the returned path is there, and the data
  directory root holds no region file (1.4).
- `cache_only=True`: both files are stored in the cache (session double), and
  nothing is validated or located (5.2).
- non-local cache (`bna_store.cache = MemoryStore()`): `local_cache_dir()`
  raises `ValueError`.

### Library: `packages/lib/tests/core/test_datasource.py`

- `OSMAdapter.validate` raises `ValueError("missing checksum file: …")` when the
  checksum file is absent (2.2).

### CLI: `packages/cli/tests/test_prepare.py`

- Update `FakeStore.download_osm_data` to return a path, and the existing tests
  to the new call.
- `test_prepare_uses_the_returned_region_file`: with the fakes, the path given
  to `prepare_city_file` is the one `download_osm_data` returned (1.3). Joining
  `data_dir` with an absolute path gives that absolute path back, so this test
  checks the contract, not the removal of the join: the warm-cache tests below,
  which run the real `download_osm_data`, are the ones that catch a copy.
- **Warm-cache tests** (requirement 4), one per path: US (Santa Rosa, NM,
  `3570670`, `--lodes-year` given), WorldPop (Paris, France, Île-de-France),
  synthetic population (a country `pycountry` does not know, such as `atlantis`,
  with a region pyrosm knows, such as `valencia`, so the OSM lookup resolves).
  Each test:
  1. builds a warm cache in `tmp_path / "cache"` with a fixture helper:
     - boundary files written with geopandas;
     - region file bytes and their real MD5;
     - for US: a census zip holding small `tl_2020_<fips>_tabblock20.*` files,
       gzipped LODES CSVs for both parts, and both speed limit CSVs;
     - for WorldPop: a small GeoTIFF written with `rasterio`, covering the
       boundary.
  2. replaces `prepare.downloader.create_session` with a session double whose
     `get` fails the test (4.2);
  3. replaces `runner.run_osmium_extract` with a stub that records the region
     path and writes a small city extract;
  4. takes a cache snapshot, runs
     `prepare.prepare_(…, cache_dir=<cache>, no_cache=False)`, takes another,
     and asserts they are equal (4.1);
  5. asserts that the stub received the cache's region file path and that the
     data directory holds neither the region file nor its checksum file (1.1,
     1.2).
- The snapshot helper walks the cache with `pathlib.Path.rglob("*")`. It records
  directories by relative path, and files by relative path, size, `st_mtime_ns`
  and SHA-256. It uses no permission tricks, so it behaves the same on every OS.

### End to end

- `.github/workflows/e2e.yaml` runs real `osmium`, `import`, `compute` and
  `export` (`bna-batch`, `integration/`), which covers requirement 5.1 with the
  region file read from the cache.
- Manual check before merging:
  `bna prepare usa northfield minnesota 2746924 --lodes-year 2023` into a fresh
  data directory. The directory holds no `minnesota-latest.osm.pbf` or `.md5`,
  and is about 280 MB smaller than in the spike's baseline (956 956 KiB, spike
  §2).

## Deployment Considerations

- No new option, environment variable or configuration.
- No cache migration: the cache layout is unchanged.
- Existing data directories keep working (precedence rule). Their old copies can
  be deleted by hand to reclaim space; nothing deletes them automatically.
- The cache must now be present for `prepare` (and `run`), as it already is.
  `import`, `compute` and `export` still need only the data directory.
- CHANGELOG: an entry under `[Unreleased]`, `### Changed`.

## Dependencies

None new. `obstore` (`LocalStore`), `pyrosm`, `geopandas` and `rasterio` are
already dependencies of `bna-lib`. The tests use `pytest`, `pytest-asyncio`,
`geopandas` and `rasterio`, all already available.
