# Spike: Cache coverage and storage deduplication

## Status

Concluded — Conditional Go (after review): read the cache in place on every
platform, cloud included, instead of copying from it. That keeps one code path
everywhere (measured against a read-only cache, §5.10), where links would drift
between local and cloud runs (§5.7; the first verdict, §6.1, is superseded).
Timing against v5 (§6.3): read the `.pbf` in place in v4, with the
`gunzip`/`unzip` fix, a "no write to the cache" test and a read-only
`--cache-dir`. The census zip and LODES `.gz` are read in place by v5's Python
import as they are (§5.11), so no cache layout change. See §6.2 and §6.3.

## 1. Intent

Two questions about the disk space a local run of the analyzer uses:

1. **Coverage**: does every download go through the cache, so a run with a warm
   cache needs no network?
2. **Storage**: `BNADataStore` copies each cached file into the run's data
   directory (`data/<slug>/`), so every run that uses the same state or region
   adds another full copy of the same inputs. Could hardlinks, symlinks or
   another technique replace the copy, and what are the pros and cons of each?

The spike informs whether to change how `bna-lib` moves files from the cache to
the data store, and how.

**Constraints that shaped scope** (as corrected by the review, see below):

- The storage problem is about local runs, on macOS, Linux and Windows. But any
  change **must not create a drift** between macOS, Linux, Windows and the
  cloud: the same code path and the same data directory semantics everywhere.
- In the cloud, the cache is a **pre-populated, read-only volume mounted at
  runtime**, so it is never on the same disk as the data directory.
  `bna-cache-warmer` **must** be able to pre-populate that volume.
- Code changes are permitted, provided they do not create such a drift.
- Only storage is measured. Speed is not a criterion.
- Experiments run outside the repository: real `bna prepare` runs into a scratch
  data directory, with candidate code patched in at runtime by a scratch
  wrapper.

**Reframe after review (2026-12-07).** The first round (§4 to §5.6, §6.1) worked
under narrower constraints, kept here for the record: local runs only with the
cloud out of scope, caching limited to downloads, and "no project code is
changed". The last one was a misreading: code changes were always permitted, as
long as they introduce no drift. The review added the cloud constraints above
and asked whether caching uncompressed files and final artifacts would pay off
(§5.8).

**Success bar**: on a second run in the same state, the bytes duplicated from
the cache fall from 545 MB to under 1 MB, the cache is byte-identical after the
run, and the technique works with no elevated rights on macOS, Linux and
Windows, falling back to a plain copy where it cannot apply. _Superseded by the
review_: "falling back to a plain copy" is itself a drift when the fallback is
what the cloud always gets (§5.7). The bar now also requires the same behaviour
in the cloud, with a read-only cache on another volume.

## 2. Current Baseline

### How files reach the data store

- `BNADataStore.fetch_from_source` (`packages/lib/src/bna/lib/datastore.py:316`)
  downloads each source file into the cache (`fetch_to_cache`), then calls
  `copy_to_store` (`datastore.py:191`), which reads the whole file from the
  cache store and writes it into the data store through `obstore` (`get_async` +
  `put_async`): a full byte copy.
- The adapters' `prepare()` then derives the files the import needs, in the data
  directory (`packages/lib/src/bna/lib/core/datasource.py`):
  - `CensusAdapter.prepare` (`datasource.py:159`) unzips the state census blocks
    and renames every `tl_2020_<fips>_tabblock20.*` file to `population.*`. The
    glob also matches the copied zip, so it becomes `population.zip`, despite
    the "keep the original file" comment.
  - `LodesAdapter.prepare` (`datasource.py:531`) gunzips the LODES files;
    `utils.gunzip` deletes the copied `.csv.gz` afterwards (`delete_after`
    defaults to `True`).
- `prepare_cmd` (`packages/cli/src/bna/cli/prepare.py`) then runs
  `analysis.prepare_city_file`, an `osmium extract` of the copied state
  `.osm.pbf` into `<slug>.osm`.
- After `prepare`, nothing reads the copied state `.osm.pbf` or the census zip.
  The import reads only the boundary shapefile, `population.shp`, the LODES
  CSVs, `<slug>.osm` and the speed limit CSVs (`ingestor.py:549-619`).

### Measured storage per run

Two real `prepare` runs of Minnesota cities (same state, so the same cached
inputs), warm user cache, scratch data directory:

```sh
uv run bna prepare usa northfield minnesota 2746924 \
  --lodes-year 2023 --data-dir "$SCRATCH/baseline/data"
uv run bna prepare usa "st. louis park" minnesota 2757220 \
  --lodes-year 2023 --data-dir "$SCRATCH/baseline/data"
```

Every file of both data directories was then classified with a scratch script
that matches it against the cache by size and SHA-256, and sums allocated blocks
(`st_blocks * 512`, as `du` does):

| File                       | Northfield (MB) | St. Louis Park (MB) | Origin                                 |
| -------------------------- | --------------: | ------------------: | -------------------------------------- |
| `minnesota-latest.osm.pbf` |           279.9 |               279.9 | copy of `osm/minnesota-latest.osm.pbf` |
| `population.zip`           |           265.2 |               265.2 | copy of `census/tl_2020_27_tabblock20` |
| boundary, speed CSVs, md5  |            <0.1 |                <0.1 | copies of cache files                  |
| **Copied from the cache**  |       **545.2** |           **545.2** |                                        |
| `population.shp/.dbf/.shx` |           265.2 |               265.2 | unzipped census blocks (state-level)   |
| `mn_od_*_JT00_2023.csv`    |           157.1 |               157.1 | gunzipped LODES (state-level)          |
| `<slug>.osm`               |            12.4 |                42.2 | osmium city extract                    |
| **Produced locally**       |       **434.7** |           **464.5** |                                        |

- The cache did not grow (`du -sk` of the cache: 19133016 KiB before and after),
  so both runs were all cache hits.
- **545.2 MB per Minnesota run (about 55 % of the data directory) duplicates
  files already in the cache**, and nothing reads them after `prepare`. The cost
  grows with the size of the state or region: the cached
  `california-latest.osm.pbf` alone is 1.3 GB.
- A further ~422 MB per run are state-level derived files (census blocks,
  LODES), identical for every city of the state. Under the agreed scope they are
  not cache candidates, and links cannot remove them.
- The same pattern shows in the six older data directories in the repository's
  `data/` (92 MB to 1.0 GB each). For example,
  `ypsilanti-michigan-united-states` (984 MB) holds a 309 MB copy of
  `michigan-latest.osm.pbf` and a 225 MB copy of the Michigan census zip.

Tools: brokenspoke-analyzer 3.3.0 (main at `c60acd2`), Python 3.15.2, osmium
1.19.1, macOS on APFS.

## 3. Candidates Considered

| Candidate            | Verdict                                               | Why                                                                                                                                                                                                                            |
| -------------------- | ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Hardlinks            | Tested — see §5.3                                     | Removes all 545 MB per run, cache intact. Same volume only, so a copy fallback is needed. Any in-place write in the data dir would reach the cache.                                                                            |
| Symlinks             | Tested — see §5.4                                     | Removes all 545 MB per run, but **deleted cache files**: `utils.gunzip` resolves the link before deleting it. On Windows, symlinks need Developer Mode or admin rights (not verified).                                         |
| Copy-on-write clones | Tested — see §5.5                                     | Removes all 545 MB per run with true copy semantics (writes cannot reach the cache). Only on copy-on-write filesystems: APFS (measured), btrfs/XFS and ReFS/Dev Drive (not verified). Not on ext4 or NTFS, the usual defaults. |
| Read in place        | Tested for reference — see §5.6; not to implement now | Removes all 545 MB per run on any OS or filesystem, with nothing linked into the cache. Ruled out by the user for now: it cannot work with the current cloud design.                                                           |

After review (cloud constraints, no drift, code changes permitted):

| Candidate                      | Verdict                          | Why                                                                                                                                    |
| ------------------------------ | -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| Hardlinks                      | Rejected — see §5.7              | The cloud always falls back to a copy, so local and cloud data dirs behave differently.                                                |
| Symlinks                       | Rejected — see §5.4, §5.7        | Drift on Windows (privilege), and it needs the `gunzip`/`unzip` fix to work at all with a read-only cache.                             |
| Copy-on-write clones           | Kept for remaining copies — §5.7 | Same semantics as a copy, so transparent everywhere. The cloud, ext4 and NTFS never get the clone, and little is left to copy (§6.2).  |
| Read in place                  | **Recommended** — §5.7, §5.10    | Same code path everywhere; measured with a read-only cache. The reviewer confirmed it can work in the cloud.                           |
| Cache extracted census files   | Worth it — §5.8                  | +5 % cache size. Removes the zip and, with read-in-place, the 265 MB of unzipped files per run. Must be done in the shared fetch path. |
| Cache decompressed LODES       | Rejected — §5.8                  | ×10 cache size (2.0 → 20.2 GB) to save 157 MB per run.                                                                                 |
| Stream LODES `.gz` into import | Not tested — §5.8                | Removes the 157 MB per run with no cache change. Must stream from Python (no `gzip` on Windows, #1320).                                |
| Cache city extracts            | Rejected — §5.8                  | One entry per city and per OSM update; the warmer cannot know the cities; the state `.pbf` stays needed.                               |

## 4. Evaluation Method

- **Data**: the user's real cache (`~/Library/Caches/brokenspoke-analyzer`, 18
  GB, warm for Minnesota) and two Minnesota cities, Northfield (`2746924`) and
  St. Louis Park (`2757220`), with `--lodes-year 2023`.
- **Runs**: real `bna prepare` runs through a scratch wrapper (`bna_linked.py`,
  outside the repository) that replaces `BNADataStore.copy_to_store` in the
  running process. Depending on `BNA_LINK_MODE`, it keeps the original copy or
  makes an `os.link`, an `os.symlink`, or an APFS clone (`clonefile(2)` through
  `ctypes`; the stdlib has no clone call on macOS, and `shutil.copyfile` uses
  `fcopyfile` with `COPYFILE_DATA`, which is a plain copy). Everything else is
  the analyzer's own code. A scratch shell script (`run_mode.sh`) runs both
  cities for one mode into a fresh scratch data directory:

  ```sh
  BNA_LINK_MODE=<copy|hardlink|symlink|clone> \
    uv run python -I bna_linked.py prepare usa "<city>" minnesota <fips> \
    --lodes-year 2023 --data-dir "$SCRATCH/<mode>/data"
  ```

- **Storage measures**, taken before and after the two runs of each mode:
  - `df -k /System/Volumes/Data` used blocks, after `sync`: the only measure
    that sees APFS clones sharing blocks. Other activity on the machine adds
    noise, but less than 2 MB in the copy run (df and du agree within 160 KiB).
  - `du -sk <cache> <data>` minus `du -sk <cache>`: `du` counts a hardlinked
    inode once and does not follow symlinks, so this is the real extra space for
    hardlinks and symlinks. It counts clones at full size.
- **Cache integrity**: `cache_state.py` records the SHA-256, size, mtime and
  link count of every cache file a Minnesota run uses, before and after each
  mode.
- **Not measured**: Linux and Windows. The vendor documentation could not be
  fetched from this sandbox (its proxy refused `man7.org` and
  `learn.microsoft.com`), so the statements about those platforms below are
  marked _not verified_.
- Agreed with the user: the real cache instead of a scratch copy of it, so no
  deliberate write-through test. Only storage is measured, not speed.

## 5. Findings

### 5.1 Cache coverage: every data download is cached

Two `prepare` runs of Northfield into fresh scratch data directories, with every
HTTP(S) request routed to a dead proxy, so any network access fails (the
analyzer's `aiohttp` session uses `trust_env=True`, `downloader.py:43`):

```sh
export HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 \
  http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 NO_PROXY= no_proxy=
uv run --offline bna prepare usa northfield minnesota 2746924 \
  --lodes-year 2023 --data-dir "$SCRATCH/offline/pinned"      # exit 0
uv run --offline bna prepare usa northfield minnesota 2746924 \
  --data-dir "$SCRATCH/offline/autodetect"                    # exit 1
```

The second run failed with
`ClientProxyConnectionError: Cannot connect to host 127.0.0.1:9`.

- With a warm cache and a given LODES year, `prepare` needs no network: the city
  boundary, the OSM region file and its md5, the census blocks, the LODES files
  and both speed limit files all come from the cache.
- Without `--lodes-year`, `downloader.autodetect_latest_lodes_year`
  (`downloader.py:131`) fetches the LEHD directory listing on every run. The
  user confirmed this is **by design**: in automatic mode the year must always
  be looked up so the latest data is used, and the listing is a small web page,
  not data. The LODES files themselves come from the cache. The lookup runs in
  `prepare` and again in `import` (`ingestor.py:268`) when the year is not given
  (`run_with.py:182` and `:201`).
- Reading the code confirms the other adapters (`PlaceAdapter`,
  `CountySubdivisionAdapter`, `WorldPopAdapter`) go through the same
  `fetch_from_source` path. The osmnx geocoding of non-US boundaries runs only
  on a boundary cache miss, and its result is cached under `boundary/`.
- Minor cache hygiene: the user cache root holds boundary files from an older
  layout (`houston-texas-united-states.*`, `northfield-…`, `washington-…`),
  outside `boundary/`. Two `cache/` folders (repository root and
  `packages/lib/`) hold osmnx HTTP responses (16 KiB per folder). They do not
  come from the analyzer: its only osmnx call, in `download_city_boundaries`,
  turns the osmnx cache off first (`settings.use_cache = False`,
  `datastore.py:500`), and the result is cached as the boundary itself, under
  `boundary/`. None of this spike's `prepare` runs from the repository root
  touched these folders (dated Nov 26). They hold the Claymont, Delaware
  Nominatim responses written by `test_osmnx_query_multipolygon`
  (`packages/lib/tests/core/test_analysis.py:17`). That test geocodes with
  osmnx's defaults (`use_cache=True`, `cache_folder="./cache"`, osmnx 2.2.0), so
  each pytest run writes to its working directory.
  - Redirecting osmnx's cache into the analyzer cache is **not worth it**. It
    would store raw Nominatim responses next to the boundary files already
    derived from them. It would add a run-time write to the cache, against
    condition 2 of §6.2, and fail in the cloud's read-only volume. And it would
    only change the test, which is not a cache user.
  - The useful fix is in the test: point `settings.cache_folder` at pytest's
    `tmp_path` (or set `use_cache = False`), and restore the osmnx settings
    afterwards. `cache/` is already in `.gitignore`, so this is tidiness only.

### 5.2 Storage of the three candidates on APFS — all remove the 545 MB per run

Two runs (Northfield, then St. Louis Park) per mode, in this order: copy,
hardlink, symlink, clone. Raw output in `run-modes.txt` in the scratch
directory.

| Mode     | `df` used Δ (KiB) | `du` cache+data − cache (KiB) | Duplicated per run | Cache after the runs                  |
| -------- | ----------------: | ----------------------------: | -----------------: | ------------------------------------- |
| copy     |         1 943 208 |                     1 943 048 |           545.2 MB | unchanged                             |
| hardlink |           879 548 |                       878 148 |                  0 | unchanged (link count +1 per run)     |
| symlink  |        861 204 \* |                       878 148 |                  0 | **2 LODES files deleted** (see §5.4)  |
| clone    |      893 364 \*\* |    (1 943 048, counts clones) |                  0 | unchanged (LODES re-downloaded, §5.4) |

- \* Lower than the others because the symlink runs deleted 14 684 KiB of cache
  files.
- \*\* Includes the 14 684 KiB of LODES files the clone run had to download
  again into the cache: 893 364 − 14 684 = 878 680 KiB, the same as the other
  modes.

- All three candidates bring the two runs from 1 943 MB down to 878 MB of new
  disk use. The 1 065 MB difference is exactly twice the 545.2 MB per run of §2:
  **the duplicated bytes drop to zero** on APFS, which meets the success bar's
  storage criterion.
- The remaining 878 MB (two runs) are the derived files of §2: unpacked census
  blocks, gunzipped LODES and the city extract. No link strategy reduces them.
- `classify.py` confirms the files involved: in hardlink mode the data
  directory's `minnesota-latest.osm.pbf` and `population.zip` share the cache
  files' inodes. In symlink mode they are 0-byte links to the cache paths.

### 5.3 Hardlinks — works, with sharp edges

- Both runs succeeded. The cache content and mtimes are unchanged. Only the link
  count rose while the data directories existed, and it went back to 1 when they
  were deleted.
- Renames and deletions in the data directory affect only the link, never the
  cache. That covers the census zip renamed to `population.zip`, and `gunzip`
  deleting the `.csv.gz` (`resolve()` on a hardlink returns its own path).
- **Writes do reach the cache.** A hardlink is the same file, so any code that
  opens a data directory file for writing modifies the cache. Today the only
  such code, `analysis.change_speed_limit` (`analysis.py:246`, which truncates
  `city_fips_speed.csv`), runs only for non-US cities, which never take that
  file from the cache, so no current path is affected. Not exercised, by
  agreement (§4).
- The data directory and the cache must be on the same volume: `link(2)` fails
  with `EXDEV` otherwise. The default locations (`./data` and the platform user
  cache dir) share a volume on a single-disk machine, as on the test Mac, but a
  project or `--data-dir` on another disk or partition does not. On Linux, two
  bind mounts of one filesystem also count as different mounts, and with
  `fs.protected_hardlinks=1` linking to a file the user does not own is refused
  (_not verified_). Windows NTFS supports hardlinks on the same volume without
  special rights (_not verified_).
- Usability: `du`, Finder and Explorer count the file in each directory, so the
  data directory still looks 545 MB larger than it is. Deleting the cache
  (`bna cache clean`) frees nothing while data directories still link to the
  files.

### 5.4 Symlinks — destroyed cache files

- Both runs exited 0, but **after them two cache files were gone**:
  `lodes/mn_od_main_JT00_2023.csv.gz` and `lodes/mn_od_aux_JT00_2023.csv.gz`.
  The Northfield data directory was left with two dangling `*.csv.gz` links.
- Cause: `utils.gunzip` (`packages/lib/src/bna/lib/utils.py:55`) does
  `gzip_file = gzip_file.resolve(strict=True)` before
  `gzip_file.unlink(missing_ok=False)`. On a symlink, `resolve()` returns the
  cache path, so "delete the copied archive" deletes the cache's file.
  `utils.unzip` follows the same `resolve()`-then-`unlink()` pattern; census
  passes `delete_after=False`, which is the only reason the census zip survived.
- Tracked in #1333.
- Each run then re-downloads the LODES files on a cache miss, links them and
  deletes them again. The St. Louis Park run did exactly that. The next mode
  (clone) found the cache miss and downloaded both files again from
  lehd.ces.census.gov. Their SHA-256 matches the original (`5d428bd9…`,
  `c525614805…`), so the cache is whole again.
- Beyond that bug, the documented limits remain (_not verified_): on Windows,
  creating a symlink needs `SeCreateSymbolicLinkPrivilege` (admin) unless
  Developer Mode is on. `bna cache clean` would leave every data directory with
  dangling links. Writes through a symlink also reach the cache.

### 5.5 Copy-on-write clones — safest semantics, filesystem-dependent

- Both runs succeeded, and the cache content was unchanged apart from the LODES
  re-download caused by §5.4. `df` shows the clones took no new blocks: 878 MB
  of new disk use, the same as hardlinks.
- A clone is an independent file that shares blocks until one side is written.
  Writes, truncations, renames and deletions in the data directory never reach
  the cache, so it behaves exactly like today's copy. `du` and Finder still
  report full sizes; only `df` shows the saving.
- Availability (_not verified_ beyond APFS): Linux `FICLONE` works on btrfs, XFS
  (reflink, default in recent `mkfs.xfs`) and a few others, but **not ext4**,
  the most common default. Windows block cloning needs ReFS or a Dev Drive,
  **not NTFS**. Same volume only. On the other filesystems, a clone attempt
  fails, and the fallback copy costs the same as today.
- Implementation: macOS needs `clonefile(2)` through `ctypes` (no stdlib API).
  On Linux, `shutil.copyfile` already uses `copy_file_range(2)`, and the CPython
  source notes "reflink may be implicit in copy_file_range", so a
  `shutil.copyfile` in place of the `obstore` get/put might clone for free on
  btrfs/XFS (_not verified_). Today's `obstore` copy streams the bytes, so it
  can never clone.

### 5.6 Read in place (reference only) — same saving, no link at all

After §5.2, the user asked for this approach to be tested for reference only: it
cannot work with the current cloud design, so it is not to be implemented for
now. _Superseded by the review_: it can work in the cloud (§5.10).

The wrapper's `inplace` mode does not copy the state `.osm.pbf` or the census
zip. It points `analysis.prepare_city_file` (osmium), `OSMAdapter.validate` (md5
check) and `CensusAdapter.prepare` (unzip) at the cache paths instead. LODES
keeps today's copy, because `gunzip` deletes its input (`delete_after=True`) and
would delete the cache file.

| Mode    | `df` used Δ (KiB) | `du` cache+data − cache (KiB) |   Duplicated per run | Cache after the runs |
| ------- | ----------------: | ----------------------------: | -------------------: | -------------------- |
| inplace |           878 424 |                       878 264 | 0.1 MB (small files) | unchanged            |

- Both runs succeeded, with the same 878 MB of new disk use as the link
  candidates. The data directories hold only derived files plus the small
  boundary, speed limit and md5 copies. Their derived files (`population.*`,
  `<slug>.osm`) have the same sizes as in the baseline.
- Unlike links, it does not depend on the OS, the filesystem or the volume, and
  no file in the data directory shares anything with the cache.
- Costs: the data directory is no longer self-contained, since `prepare` needs
  the cache present. Today's `population.zip` (the renamed census copy) is no
  longer produced; nothing in the import reads it (§2).

### 5.7 After review: the candidates against the cloud — links create a drift

Analysis, not measured: no cloud environment was available. It combines the
cloud facts given by the reviewer (read-only cache volume, mounted at runtime,
never on the data directory's disk) with the behaviour measured in §5.3 to §5.6.

| Candidate     | Locally (macOS, Linux, Windows)                                                      | In the cloud (read-only cache, other volume)                                                        | Drift?                                                                                                                                                    |
| ------------- | ------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Clone         | Clone on APFS, btrfs, XFS, ReFS; copy on ext4 and NTFS                               | Always the copy fallback: a clone cannot cross volumes                                              | Two code paths, but the same semantics: a clone is a copy. The cloud and most Linux/Windows machines gain nothing.                                        |
| Hardlink      | Hardlink when on the same volume, else copy                                          | Always the copy fallback (`EXDEV`)                                                                  | **Yes**: local data dirs share inodes with the cache (writes reach it, `bna cache clean` frees nothing), cloud ones do not.                               |
| Symlink       | Link on macOS and Linux; on Windows only with admin or Developer Mode (not verified) | Link works: it only needs write access to the data dir, and the target may be on a read-only volume | **Yes on Windows**. It also needs the §5.4 fix first: today `gunzip` would try to delete the read-only cache file, and `prepare` would fail in the cloud. |
| Read in place | Reads the cache file directly                                                        | Same: reads only, so a read-only volume is fine (measured, §5.10)                                   | **None found**: the same code path and data directory content everywhere. The reviewer confirmed it can work in the cloud.                                |

- The fallback chain recommended in §6.1 therefore splits behaviour along the
  local/cloud line, which the review rules out. Hardlinks are the clear drift.
  Clones are semantically safe, but the cloud never takes that path.
- Today's copy and read-in-place are the only options with one code path on
  every platform. Of the two, only read-in-place removes the 545 MB per run.

### 5.8 After review: caching uncompressed files and final artifacts

Cache-size impact, measured from archive headers only (zip central directory,
gzip `ISIZE` trailer) over the whole user cache, with a scratch script
(`uncompressed_sizes.py`):

| Cached set               | Files | Archive (MB) | Uncompressed (MB) | Ratio |
| ------------------------ | ----: | -----------: | ----------------: | ----: |
| `census/*.zip` (all)     |    53 |     10 334.5 |          10 832.3 |  1.05 |
| `census/` Minnesota      |     1 |        265.2 |             265.2 |  1.00 |
| `lodes/*.gz` (all years) |   231 |      1 975.1 |          20 163.7 | 10.21 |
| `lodes/` Minnesota 2023  |     2 |         15.0 |             157.1 | 10.45 |
| `place/*.zip`            |    12 |         35.1 |              58.0 |  1.65 |
| `cousub/*.zip`           |     1 |          3.6 |               5.8 |  1.62 |

- **Census blocks: worth it.** The zips barely compress (×1.05, +0.5 GB on 10.3
  GB). Caching the extracted `population.*` files instead of the zip makes the
  zip unnecessary at run time, and with read-in-place it also removes the 265 MB
  of unzipped files each run writes today (§2). The shapefile must stay on disk
  as files: `shp2pgsql` reads it (`ingestor.py:47`).
- **LODES: not worth it.** Uncompressed, the LODES cache grows ×10 (2.0 GB →
  20.2 GB here, all years), to save 157 MB per Minnesota run. A cheaper route
  with no cache change and no drift: stream the `.gz` into the import, so no
  decompressed file is ever written. Not tried:
  `dbcore.import_csv_file_with_header` shells out to
  `psql \copy … FROM '<file>'` (`dbcore.py:60`) because a psycopg cursor copy
  "does not work" (`dbcore.py:54`). `psql \copy … FROM PROGRAM 'gzip -dc …'`
  would bring a `gzip` dependency missing on Windows, which is a drift, and runs
  into #1320, so the stream would have to come from Python.
- **Final artifacts (city `.osm` extract): not worth it for the cache.** The
  extract depends on the city boundary and on the version of the region file, so
  it is one cache entry per city and per OSM update (12.4 MB for Northfield,
  42.2 MB for St. Louis Park, uncompressed XML). The state `.osm.pbf` is still
  needed for every city not yet extracted, so nothing can be dropped from the
  cache. `bna-cache-warmer` does not know which cities will run, so it could not
  pre-populate them.
- **Impact on `bna-cache-warmer`.** It warms every state, but with
  `cache_only=True`, so it never runs an adapter's `prepare()`
  (`cache_warmer/main.py`, "Unused: prepare() only runs when cache_only=False").
  Caching extracted census files means:
  - the extraction must live in the **shared** fetch path (`fetch_from_source`,
    when the file enters the cache), not in the warmer alone. Otherwise the
    lazily filled local cache and the warmed cloud volume would have different
    layouts: a drift.
  - the `s3` mode streams downloads straight to S3 with no local files (spec
    `specs/0001-cache-warmer-s3`). Extracting a zip needs random access, so it
    needs a local temporary file per state. The largest census zip in the cache
    is Texas (`tl_2020_48_tabblock20.zip`, 746 MB), so the warmer needs at least
    that much temporary disk.
  - existing caches hold zips: either the code accepts both layouts during a
    transition, or every cache (local and the cloud volume) is re-warmed when
    the change ships.
  - LODES and OSM stay as they are, so the warmer's other steps do not change.

### 5.9 After review: a read-only cache fails on a boundary cache miss

`BNADataStore.download_city_boundaries` writes into the cache: it creates
`boundary/` (`datastore.py:479-480`) and stores the computed boundary there
(`datastore.py:559-562`). `bna-cache-warmer` does not pre-populate boundaries.

A scratch script (`ro_boundary.py`) called it directly for Dover, Delaware
(`1021200`) with a custom cache holding only the cached Delaware places file,
made read-only with `chmod -R a-w` (so `EACCES`, where a read-only mount gives
`EROFS`):

```text
FAILED: PermissionError [Errno 13] Permission denied: '…/readonly/cache/boundary'
```

So with a read-only cache, today's code cannot prepare a city whose boundary is
not already on the volume, whatever the storage strategy. The reviewer confirmed
that in the cloud, boundaries are pre-populated on the volume by another
process, outside this repository. The lesson still holds: any change that writes
more into the cache at run time (such as extracting census files lazily, §5.8)
would fail in the cloud, so the cache's layout must be complete when the warmer
builds it.

### 5.10 After review: read in place works with a read-only cache

The reviewer confirmed that read-in-place can work in the cloud: the earlier
objection (§5.6) is lifted. To check it the way the cloud would run it, both
Minnesota cities were prepared against a **read-only** cache, in today's copy
mode and in the wrapper's `inplace` mode.

- The scratch cache holds only the files a Minnesota run needs, as APFS clones
  of the user cache (`cp -c`, so no extra disk), made read-only with
  `chmod -R a-w`.
- `--cache-dir` refuses it:
  `Invalid value for '--cache-dir': dir '…/cache' is not writable.` The option
  is declared `writable=True` (`packages/cli/src/bna/cli/common.py:57`). Click
  checks it with `os.access(path, os.W_OK)`. The wrapper therefore points
  `file_utils.get_user_cache_dir()` at the read-only scratch cache
  (`BNA_CACHE`), with no `--cache-dir`. That goes through the same
  `BNADataStore` code as `--cache-dir`, which only switches the cache to
  `CacheType.CUSTOM`.
- The cloud does use `--cache-dir`, as the reviewer explained afterwards: its
  mount is read-write although the underlying volume refuses writes, so
  `os.access` passes. **Writability as `os.access` reports it does not tell
  whether the cache can really be written.**
- On a cache miss with a read-only cache, `prepare` fails, which is the cloud's
  behaviour today. It fails late, though: the HTTP request is sent first, then
  obstore cannot create the cache folder
  (`GenericError: … Unable to create dir …/state_speed_limits: Permission denied`,
  measured with a scratch script on `StateSpeedLimitAdapter`).

| Mode (read-only cache) | Northfield | St. Louis Park | `du -sk` of both data dirs (KiB) |
| ---------------------- | ---------- | -------------- | -------------------------------: |
| copy (today)           | exit 0     | exit 0         |                        1 943 048 |
| inplace                | exit 0     | exit 0         |                          878 264 |

- Both modes succeed, with exactly the disk use of the writable-cache runs
  (§5.2, §5.6). With a warm cache, nothing in `prepare` writes to the cache: any
  write would have failed. The `boundary/` `mkdir(exist_ok=True)` on the
  existing read-only directory passes.
- Read in place therefore runs the same code, and leaves the same data
  directory, with a writable local cache and a read-only cloud-like cache.

### 5.11 After review: v5 can read the cached archives without extracting them

A reviewer asked whether this is worth doing in v4, since v5 (planned for the
end of summer 2027) removes Docker and PostgreSQL. The v5 migration spec
(`specs/0003-sql-to-python-migration/requirements.md`, only on the
`feature/nosql` branch) puts `downloader.py`/`datasource.py` out of its scope
(§3) and keeps `osmium`/`pyosmium` for OSM ingestion. What v5 replaces are the
consumers of today's extracted files: `shp2pgsql` (census blocks) and
`psql \copy` (LODES).

Read directly from the user cache, with no extraction (geopandas 1.2.0, pyogrio
0.13.0, pandas 3.1.1):

```python
pyogrio.read_info(cache / "census/tl_2020_27_tabblock20.zip")
# 198705 features, EPSG:4269
geopandas.read_file(cache / "census/tl_2020_27_tabblock20.zip", max_features=3)
# STATEFP20, COUNTYFP20, TRACTCE20, BLOCKCE20, GEOID20, NAME20, ...
pandas.read_csv(cache / "lodes/mn_od_aux_JT00_2023.csv.gz", nrows=3)
# (3, 13): w_geocode, h_geocode, S000, SA01, ...
```

- A Python import reads the census zip and the LODES `.gz` **where they sit in
  the cache, as they are**. v5 needs neither the extracted-census cache layout
  (§8 step 3) nor LODES streaming (§8 step 4): reading in place comes with the
  rewrite of the import, with no change to the cache, to `bna-cache-warmer` or
  to the existing volumes.
- So steps 3 and 4 would only serve v4's PostgreSQL import. Step 3 would also
  impose a cache layout change and a warmer change that v5 would not need, and
  might have to undo.
- The `.pbf` is read in place by `osmium` today and by `osmium`/`pyosmium` in
  v5, through the same `prepare` code that v5 leaves alone: step 2 carries over
  unchanged.

## 6. Conclusion & Recommendation

### 6.3 Timing against v5

Do the parts that live in the download and `prepare` layer in v4 (or as soon as
v4 allows). Leave the parts that only serve the PostgreSQL import to v5, where
reading in place comes with the rewrite (§5.11).

| §8 step                            | Layer            | Survives v5? | When           | Per Minnesota run |
| ---------------------------------- | ---------------- | ------------ | -------------- | ----------------: |
| 1. `gunzip`/`unzip` fix (#1333)    | download/prepare | yes          | v4             |                 — |
| 2. Read the `.pbf` in place        | prepare (osmium) | yes          | v4             |           −280 MB |
| 3. Cache extracted census          | cache + warmer   | **no**       | v5, read zip   |   (−530 MB in v5) |
| 4. Stream LODES into the import    | import (psql)    | **no**       | v5, read `.gz` |   (−157 MB in v5) |
| 5. "No write to the cache" test    | prepare          | yes          | v4             |                 — |
| 6. Read-only `--cache-dir` (#1334) | CLI              | yes          | v4             |                 — |
| 7. Clone the remaining copies      | data store       | yes          | drop           |           ~0.1 MB |

- **v4: steps 1, 2, 5, 6.** They are small and independent of PostgreSQL, and v5
  keeps them. The `.pbf` is the largest copied file (280 MB for Minnesota, 1.3
  GB for California), so step 2 alone removes most of the duplicated bytes of §2
  (280 of 545 MB for Minnesota). Steps 5 and 6 give v5 a ready-made guard and a
  CLI that can reproduce the cloud.
- **v5: steps 3 and 4 as "read the zip and the `.gz` in place"** in the new
  Python import. There is then no cache layout change, no warmer change and no
  cache migration.
- **Drop step 7**: once the `.pbf` is read in place, the clone would save about
  0.1 MB per run, which is not worth platform-specific code.
- Until v5, a data directory keeps the census zip copy and the extracted census
  and LODES files: about 700 MB per Minnesota run (Northfield), down from 980
  MB.
- v4 is mainly a methodology bugfix release (planned for mid-January 2027). If
  steps 1, 2, 5 and 6 do not fit, nothing in them ties them to v4.0.0, but none
  of them should wait for v5.

### 6.2 After review

_Refined by §6.3: steps 3 and 4 move to v5 as read-in-place of the archives, and
step 7 (clones) is dropped._

**Verdict: Conditional Go — read the cache in place, everywhere; clone only what
is still copied.** The bar is now that the process stays identical and
transparent on macOS, Linux, Windows and the cloud. Gains in the cloud do not
matter (reviewer).

**Coverage** is unchanged: every data download is cached (§5.1).

**Why read in place.** Links create a drift: in the cloud the cache is on
another, read-only volume, so a link chain always falls back to a copy there.
With hardlinks, a local data directory then shares files with the cache while a
cloud one does not (§5.7). Reading the inputs where they sit in the cache is the
only option found that keeps a single code path and the same data directory
everywhere. It was measured against a read-only cache like the cloud's: same
saving, no write to the cache (§5.10). Clones are kept for the files that are
still copied, because a clone behaves exactly like a copy.

**Projected effect** on a Minnesota run (§2 sizes; not measured end to end, as
`import` was not run):

| Data directory, Northfield           |   Today | With §8 steps 2–3 | With §8 steps 2–4 |
| ------------------------------------ | ------: | ----------------: | ----------------: |
| State `.osm.pbf` copy                |   280.0 |                 0 |                 0 |
| Census zip copy + unzipped shapefile |   530.4 |                 0 |                 0 |
| Gunzipped LODES                      |   157.1 |             157.1 |                 0 |
| City extract, boundary, CSVs, md5    |    12.5 |              12.5 |              12.5 |
| **Total (MB)**                       | **980** |          **~170** |           **~13** |

At the cost of about +5 % of cache size (census extracted instead of zipped,
§5.8), and a cache warmer that extracts census files (including in `s3` mode).

**Rejected after review**: hardlinks and symlinks (drift, §5.7), caching
decompressed LODES (×10 cache size, §5.8), and caching city extracts (one entry
per city and OSM update, which the warmer cannot predict, §5.8).

**Conditions**:

1. The `gunzip`/`unzip` fix lands first (§8 step 1, #1333).
2. No run writes to or deletes from the cache. This is enforced by a test
   against a read-only cache (§8 step 5), and it means the cache layout must be
   complete when `bna-cache-warmer` builds it (§5.9). The code must never branch
   on whether the cache _looks_ writable: `os.access` reports the cloud's cache
   as writable (§5.10), so such a branch would behave differently in the cloud.
3. The census layout is produced by the shared fetch path, so the local cache
   and the warmed cloud volume are identical (§8 step 3).
4. LODES streaming is only adopted if it works from Python on every platform
   (§7). Otherwise the gunzipped files stay in the data directory, the same way
   everywhere.

### 6.1 First round (superseded by the review)

**Verdict: Conditional Go.** Replace the byte copy in
`BNADataStore.copy_to_store` with a fallback chain: **clone → hardlink → copy**.

**Coverage.** Every data download already goes through the cache: with a warm
cache and a given LODES year, `prepare` runs with no network at all (§5.1). The
LODES year lookup is the only network call left, and it is by design. Nothing
needs to change for coverage.

**Storage.** Each run copies the state or region inputs out of the cache: 545 MB
for a Minnesota city, about 55 % of its data directory, and more for larger
states (the California `.osm.pbf` alone is 1.3 GB). Nothing reads these copies
after `prepare` (§2). On APFS, hardlinks, symlinks and clones each brought them
to zero, measured with `df` and `du` over real `prepare` runs (§5.2). They
differ in safety and portability:

| Candidate | Pros                                                                                                                                                                 | Cons                                                                                                                                                                                                                          |
| --------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Clone     | Behaves exactly like today's copy: writes, renames and deletions never reach the cache. No new failure modes. Measured on APFS.                                      | Only on copy-on-write filesystems: APFS (measured), btrfs/XFS, ReFS/Dev Drive (not verified). **No saving on ext4 or NTFS**, the usual defaults. macOS needs `clonefile(2)` through `ctypes`. `du` still shows full sizes.    |
| Hardlink  | Works on almost every filesystem, NTFS included (not verified), with no special rights. Renames and deletions in the data dir are safe (measured). Measured on APFS. | Same volume only (`EXDEV`). **Any in-place write in the data dir changes the cache**: none today (§5.3), but nothing enforces it. `bna cache clean` frees nothing while data dirs exist. `du` and Explorer double-count.      |
| Symlink   | Works across volumes. Measured saving on APFS.                                                                                                                       | **Deleted cache files in the measured run** (`utils.gunzip` resolves then unlinks, §5.4). Needs admin rights or Developer Mode on Windows (not verified). Dangling after `bna cache clean`. Writes reach the cache. Rejected. |
| In place  | Same saving everywhere, no link at all (§5.6).                                                                                                                       | Not compatible with the current cloud design (user decision): reference only, not to implement now. Data dirs are no longer self-contained.                                                                                   |

**Recommendation.** Try a clone first, since it is free and safe wherever the
filesystem supports it. Fall back to a hardlink, which brings the saving to ext4
and NTFS, the most common Linux and Windows setups. Fall back to the current
copy for anything else. This meets the success bar under these conditions:

1. **Fix `utils.gunzip` and `utils.unzip` first.** They resolve symlinks before
   deleting their input, which deletes cache files (§5.4). The bug exists today,
   independently of this change: a user who symlinks an input into a data
   directory hits it.
2. **Link only between two local stores on the same volume.** Otherwise keep the
   `obstore` copy: an S3 cache (`bna-cache-warmer s3`), `--no-cache` (where the
   cache is the store), another disk, or any `EXDEV`/`EPERM`.
3. **Enforce "never write in place to a file that came from the cache"** with a
   regression test that runs `prepare` with hardlinks and asserts the cache is
   byte-identical afterwards, as §4 did.
4. **Verify on Linux (ext4, XFS) and Windows (NTFS, Dev Drive) before release.**
   Every non-APFS statement in this spike comes from documentation that could
   not be fetched from the sandbox.

## 7. Still Open

- **Streaming LODES into the import is untested.** `import_csv_file_with_header`
  uses `psql \copy` because a psycopg cursor copy "does not work"
  (`dbcore.py:54`). The streaming route has to come from Python (no `gzip`
  binary on Windows, and `COPY … FROM PROGRAM` is #1320). Whether the original
  psycopg problem can be solved decides step 4 of §8.
- **Clone support on Linux and Windows is not verified**: `FICLONE` per
  filesystem, whether `shutil.copyfile` (`copy_file_range`) clones on btrfs/XFS,
  block cloning on ReFS/Dev Drive. Clones change nothing functionally, but this
  decides whether they are worth their platform code.
- **The boundary pre-population process** is outside this repository (§5.9). If
  read-in-place makes `bna-cache-warmer` the single source of the cloud volume's
  layout, boundaries are the one part it does not produce.
- **The LODES year is looked up twice per `run`** when it is not given
  (`prepare`, then `import`). If LEHD published a new year between the two
  calls, `import` would look for a file `prepare` never downloaded. Unlikely,
  noted only.
- **Cache hygiene**: boundary files from an older layout sit at the user cache
  root, and `test_osmnx_query_multipolygon` leaves osmnx HTTP responses in
  `./cache` wherever pytest runs (§5.1). Both are small; the second is a
  test-only fix.
- **The `population.zip` rename**: `CensusAdapter.prepare` renames the copied
  census zip, contrary to its "keep the original file" comment, so
  `copy_to_store` never finds it on a re-run and copies it again. Read in place
  removes this path.
- _Superseded by the review_: "why read-in-place cannot work with the cloud
  design" (answered: it can, §5.10), "how the cloud mounts the cache" (answered:
  through `--cache-dir`, on a read-write mount over a read-only volume, §5.10),
  and Linux/Windows hardlink and symlink behaviour (both candidates rejected,
  §5.7).

## 8. Remaining Work

In priority order, to settle before or while specifying the feature. Timing
against v5 is in §6.3: steps 1, 2, 5 and 6 for v4, steps 3 and 4 for v5 as
read-in-place of the archives, step 7 dropped.

1. **Fix `utils.gunzip` and `utils.unzip`** so they delete the path they were
   given, never its resolved target (§5.4). It is a bug on its own, tracked in
   #1333.
2. **Read the state `.osm.pbf` in place**: `osmium extract` and the md5 check
   read the cache path; the `.pbf` is no longer copied. Projected: −280 MB per
   Minnesota run.
3. **Cache the extracted census blocks instead of the zip**, extracted in the
   shared fetch path so the lazily filled local cache and the warmed cloud
   volume get the same layout. The import reads the shapefile from the cache (US
   cities), while WorldPop and synthetic populations keep writing
   `population.shp` in the data directory (non-US). This is a per-country
   branch, the same on every platform. Covers `bna-cache-warmer` (local and `s3`
   modes, with temporary disk for the largest state, 746 MB for Texas) and the
   transition for existing caches, which hold zips. Projected: cache +5 %, −530
   MB per Minnesota run (the zip copy and the unzipped files).
4. **Stream the LODES `.gz` from the cache into the import** from Python, with
   no decompressed file and no copy. Projected: −157 MB per Minnesota run.
   Depends on the open psycopg question (§7). Never call `gunzip` with
   `delete_after=True` on a cache path: in the cloud it would fail on the
   read-only volume, and locally it would delete the cache file.
5. **Enforce "a run never writes to the cache"** with a test that runs `prepare`
   against a read-only cache (as in §5.10), so local runs and the cloud stay
   identical.
6. **Allow a read-only `--cache-dir`** (drop `writable=True`), so developers can
   reproduce the cloud setup locally, and the step 5 test can go through the
   CLI. A cache miss on a read-only cache keeps failing `prepare`, ideally with
   an error naming the missing file. Tracked in #1334. It is independent of the
   rest of this list.
7. **Use a clone instead of a byte copy** for whatever is still copied, where
   the filesystem supports it, with the copy as the fallback. It is transparent,
   since a clone behaves like a copy. After steps 2 to 4, only the boundary
   files, speed limit CSVs and md5 remain, about 0.1 MB per run, so do it only
   if it stays a small helper.
