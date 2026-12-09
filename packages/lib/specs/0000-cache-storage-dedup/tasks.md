# Implementation Plan: Read the OSM region file from the cache

## Overview

The work goes bottom-up: first the library (checksum check, cache location,
`download_osm_data`), with its unit tests in the same tasks; then the CLI call
in `prepare_`. Then come the warm-cache regression tests, which need both, and
last the documentation and the changelog. Each stage ends with a checkpoint
running the project's quality command, `just ci` (lint, docs, test,
check-wheels).

Everything ships as one implementation pull request, stacked on the spike and
spec pull request (#1335). #1333 and #1334 are separate pull requests to `main`
and are not part of this plan.

## Tasks

- [x] 1. Report a missing checksum file in `OSMAdapter.validate`
  - [x] 1.1 In `packages/lib/src/bna/lib/core/datasource.py`, make
        `OSMAdapter.validate(datastore)` raise
        `ValueError(f"missing checksum file: {region_file_md5}")` when the
        checksum file does not exist, before comparing checksums. Keep the
        existing `invalid OSM region file: {region_file}` error for a mismatch.
        Update the docstring: the argument is the directory the region file is
        read from, cache or data directory.
    - _Requirements: 2.2, 3.1, 3.2_
  - [x] 1.2 In `packages/lib/tests/core/test_datasource.py`, add tests with
        `tmp_path` and a region pyrosm knows offline (for example `delaware`):
        missing checksum file raises the new error; mismatching checksum raises
        `invalid OSM region file` with the full path; matching checksum passes.
    - _Requirements: 2.2, 3.1, 3.2_

- [x] 2. Read the region file in place in `BNADataStore`
  - [x] 2.1 In `packages/lib/src/bna/lib/datastore.py`, add
        `BNADataStore.local_cache_dir() -> pathlib.Path`. It returns
        `self.cache.prefix` when `self.cache` is an `obstore.store.LocalStore`,
        and raises a `ValueError` naming the store type otherwise. Name it
        without a leading underscore. Use a pep257 docstring with
        **Returns**/**Raises** sections and an xdoctest for the happy path.
    - _Requirements: 1.1_
  - [x] 2.2 Rewrite `BNADataStore.download_osm_data` as described in `design.md`
        (Components and Interfaces):
    - with `cache_only=True`, `fetch_to_cache` the region and checksum files
      under `osm/` and return the region file's cache key as a relative path;
    - else, if `self.is_stored(<region file>)`, fetch nothing, validate in
      `self.store.prefix` and return `self.store.prefix / <region file>`;
    - else `fetch_to_cache` both files, validate in
      `self.local_cache_dir() / "osm"` and return the region file path there;
    - never call `copy_to_store` for these files, never call `os.access` or
      inspect permissions;
    - update the docstring (**Returns**, **Raises**).
    - _Requirements: 1.1, 1.2, 1.4, 1.5, 2.1, 2.3, 3.1, 3.3, 5.2_
  - [x] 2.3 In `packages/lib/tests/test_datastore.py`, add tests using real
        temporary directories (`LocalStore`), offline fixture files (region file
        bytes and their real MD5) and a session double. Its `get` fails the
        test, except in the cases that need a download, where it serves the
        fixture bytes:
    - cache hit: returns `<cache>/osm/<region file>`, no request, and the data
      store holds neither file afterwards;
    - user-provided region and checksum files in the data store: returns the
      data store path, no request, both files byte-identical afterwards;
    - user-provided region file without its checksum file: `ValueError` naming
      the missing checksum file;
    - checksum mismatch in the cache: `ValueError` naming the full cache path,
      and every cache file byte-identical afterwards;
    - `CacheType.NONE`: the files are downloaded to `<data dir>/osm/`, the
      returned path is there, and the data directory root holds no region file;
    - `cache_only=True`: both files are stored in the cache;
    - `os.access` replaced (monkeypatch) by a function that fails the test: the
      cache-hit and user-provided cases still pass;
    - `bna_store.cache = MemoryStore()`: `local_cache_dir()` raises
      `ValueError`.
    - _Requirements: 1.1, 1.2, 1.4, 1.5, 2.1, 2.2, 2.3, 3.2, 3.3, 5.2_

- [x] 3. Checkpoint - library
  - Run `just ci`; everything passes.
  - While iterating, run:

    ```sh
    uv run pytest -x packages/lib/tests/test_datastore.py \
      packages/lib/tests/core/test_datasource.py
    ```

- [x] 4. Use the returned region file path in `prepare_`
  - [x] 4.1 In `packages/cli/src/bna/cli/prepare.py`, store the path returned by
        `bna_store.download_osm_data(session, osm_region)` as
        `region_file_path`. Pass it to `analysis.prepare_city_file`, and remove
        the `region_file_path = data_dir / region_file_name` line.
    - _Requirements: 1.1, 1.3, 2.1_
  - [x] 4.2 In `packages/cli/tests/test_prepare.py`, make
        `FakeStore.download_osm_data` return a full path (for example
        `self.data_dir / "cache" / "osm" / "region.osm.pbf"`), and keep the
        existing tests passing.
    - _Requirements: 1.3_
  - [x] 4.3 In the same file, add `test_prepare_uses_the_returned_region_file`.
        With the fakes, and `prepare.analysis.prepare_city_file` replaced by a
        recorder, the region path it receives is exactly the one
        `download_osm_data` returned.
    - _Requirements: 1.3, 2.1_

- [x] 5. Guard that `prepare` never modifies a warm cache
  - [x] 5.1 In `packages/cli/tests/test_prepare.py`, add a
        `cache_snapshot(root)` helper. It walks `root.rglob("*")` and returns a
        dict: directories keyed by relative path, files by relative path,
        mapping to `(size, st_mtime_ns, sha256)`. No permission changes, so it
        behaves the same on every OS.
    - _Requirements: 4.1, 4.3_
  - [x] 5.2 In the same file, add fixture helpers that build a warm cache under
        `tmp_path / "cache"`, using the source keys of `datasource` and the file
        names its adapters expect:
    - boundary files under `boundary/<slug>.{geojson,shp,shx,dbf,prj,cpg}`,
      written with geopandas from a small polygon;
    - `osm/<region file>` (a few bytes) and `osm/<region file>.md5` (their real
      MD5);
    - US only: `census/tl_2020_<state fips>_tabblock20.zip` holding small
      `tl_2020_<state fips>_tabblock20.{shp,dbf,shx,prj,cpg}` files,
      `lodes/<st>_od_{main,aux}_JT00_<year>.csv.gz` (gzipped CSV with a header
      and a row), `state_speed_limits/state_fips_speed.csv` and
      `city_speed_limits/city_fips_speed.csv`;
    - WorldPop only: `worldpop/<iso>_pop_<year>_CN_1km_R2025A_UA_v1.tif`, a
      small GeoTIFF written with `rasterio` that covers the boundary polygon.
    - _Requirements: 4.3, 4.4, 4.5, 4.6_
  - [x] 5.3 Add a fixture that:
    - replaces `prepare.downloader.create_session` with an async context manager
      yielding a session whose `get` fails the test;
    - replaces `bna.lib.core.runner.run_osmium_extract` with a stub that records
      the region path and writes a small city extract to the output path.
    - _Requirements: 4.2, 4.6_
  - [x] 5.4 Add `test_prepare_leaves_a_warm_cache_untouched_us`: Santa Rosa, New
        Mexico, `3570670`, `lodes_year` given, `cache_dir=<cache>`,
        `no_cache=False`. Snapshot the cache, run `prepare.prepare_`, snapshot
        again. Assert that the snapshots are equal, that the stub received
        `<cache>/osm/<region file>`, and that the data directory holds neither
        the region file nor its checksum file.
    - _Requirements: 1.1, 1.2, 4.1, 4.2, 4.3, 4.6_
  - [x] 5.5 Add `test_prepare_leaves_a_warm_cache_untouched_worldpop`: Paris,
        France, Île-de-France, the WorldPop year of the fixture, same
        assertions.
    - _Requirements: 1.1, 1.2, 4.1, 4.2, 4.4, 4.6_
  - [x] 5.6 Add `test_prepare_leaves_a_warm_cache_untouched_synthetic`: a city
        in a country `pycountry` does not know (`atlantis`), with a region
        pyrosm knows offline (`valencia`) so the OSM lookup resolves, same
        assertions.
    - _Requirements: 1.1, 1.2, 4.1, 4.2, 4.5, 4.6_

- [x] 6. Checkpoint - CLI and regression guard
  - Run `just ci`; everything passes, including the three warm-cache tests,
    without `osmium`, a database or network access.
  - Temporarily restore the previous `download_osm_data` (task 2.2: through
    `fetch_from_source`, which copies both files and returns the bare file name)
    and check that the three warm-cache tests fail on the region path or the
    data directory content, then put task 2.2 back. This proves the tests guard
    the change. Reverting task 4.1 alone would prove nothing: joining `data_dir`
    with the absolute path that `download_osm_data` now returns gives that same
    path back (`findings.md` §1.1).

- [x] 7. Update the documentation and the changelog
  - [x] 7.1 In `docs/source/how-to/custom-input-files.md`:
    - remove `massachusetts-latest.osm.pbf` and its `.md5` from the tree of an
      automatic run;
    - rewrite the "OSM region file" section: `prepare` reads the region file and
      its checksum file from the cache (`<cache>/osm/`), and a region file
      placed in the city's data directory, with its `.md5` checksum file, takes
      precedence. The checksum file stays required.
    - _Requirements: 6.1, 6.2_
  - [x] 7.2 In `CHANGELOG.md`, add under `[Unreleased]` a `### Changed` entry:
        `prepare` reads the OSM region file from the cache instead of copying it
        into the data directory. Link it to the implementation pull request.
    - _Requirements: 6.1_
  - [x] 7.3 Format the Markdown:

    ```sh
    npx prettier --write --prose-wrap always \
      docs/source/how-to/custom-input-files.md CHANGELOG.md
    ```

    - _Requirements: 6.1, 6.2_

- [x] 8. Checkpoint - end to end
  - Run `just ci`; everything passes (the docs build included).
  - Manual check, recorded in the pull request:

    ```sh
    uv run bna prepare usa northfield minnesota 2746924 \
      --lodes-year 2023 --data-dir <scratch>
    ```

    The data directory holds no `minnesota-latest.osm.pbf` or `.md5`, holds
    `northfield-minnesota-united-states.osm`, and `du -sk` reports about 280 MB
    less than the spike's baseline (956 956 KiB, `spike.md` §2).

  - Manual check of later stages with a database (`just compose-up`): run
    `bna import all`, `bna compute` and `bna export local` on that data
    directory with the cache moved away or renamed, and confirm they succeed.
    The e2e workflow (`.github/workflows/e2e.yaml`) covers the same path with
    real `osmium` on the integration cities.
    - _Requirements: 1.2, 1.3, 5.1_

## Notes

- Keep `fetch_from_source` and `copy_to_store` unchanged: census, LODES, speed
  limits, WorldPop and boundary files still go through them (out of scope until
  v5, spike §6.3).
- Never decide where to read the region file from with `os.access` or by
  inspecting permissions. The cloud's cache passes `os.access` although it is
  read-only (spike §5.10). Existence of the file in the data directory is the
  only rule.
- `validate` must only read. It must not delete a mismatching file, in the cache
  or in the data directory.
- A region pyrosm knows offline is required in every test, because `OSMAdapter`
  resolves its URLs through `pyrosm.data.search_source`. The names it returns
  match the adapter's file names for the regions checked (`new mexico`,
  `ile-de-france`, `valencia`, `minnesota`).
- Python conventions: full type hints, pep257 docstrings with
  **Parameters**/**Returns**/**Raises**, xdoctest for the happy path, no leading
  underscore on new function names.
- The implementation pull request targets `spike/cache-storage-dedup` (#1335)
  and says "Stacked on #1335". Once #1335 is squash-merged, replay it with
  `git rebase --onto main spike/cache-storage-dedup <implementation branch>`.
