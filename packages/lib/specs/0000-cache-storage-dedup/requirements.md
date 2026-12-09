# Requirements Document: Read the OSM region file from the cache

## Introduction

Every `bna prepare` run copies the OSM region file (`<region>-latest.osm.pbf`)
and its checksum file out of the cache into the city's data directory, although
nothing reads them after `prepare`: they only feed the `osmium` extract of the
city. Every city of a state or region gets another full copy: 280 MB for a
Minnesota city, 1.3 GB for a California one. The approved spike (`spike.md`,
§6.2 and §6.3) concluded that `prepare` should read cached inputs where they sit
in the cache instead, because it is the only option that keeps one code path on
macOS, Linux, Windows and the cloud, where the cache is a read-only volume on
another disk.

This feature applies that conclusion to the OSM region file, the v4 part of the
spike, and adds a regression guard that a `prepare` run never modifies a warm
cache, so local runs and cloud runs stay identical.

**In scope**:

- Reading the OSM region file and its checksum file from the cache, without
  copying them into the data directory.
- Keeping user-provided region files (documented in
  `docs/source/how-to/custom-input-files.md`) working, with precedence over the
  cache.
- A test that `prepare` leaves a warm cache untouched, for US cities, non-US
  cities with WorldPop data and non-US cities with a synthetic population.
- Updating the documentation that lists the data directory's content.

**Fixed separately**, each in its own pull request to `main`. They come from the
same spike but neither depends on this feature, nor this feature on them:

- #1333: `utils.gunzip` and `utils.unzip` delete the target of a symlink.
- #1334: `--cache-dir` must accept a read-only directory. Decided during this
  spec's discovery, for that issue: on a cache miss with a read-only cache, keep
  today's flow, and turn the write failure into a clear error naming the missing
  cache file and the cache directory.

**Out of scope**:

- Census blocks and LODES files: they wait for v5, whose Python import reads the
  cached archives as they are (spike §5.11).
- Copy-on-write clones (dropped, spike §6.3).
- Removing region files that earlier runs copied into existing data directories.
- Speed, such as the checksum being computed on every run.
- Changes to `bna-cache-warmer`.

## Glossary

- **Cache**: the directory holding downloaded inputs: the user cache directory,
  or the directory given with `--cache-dir`. Locally it is writable. In the
  cloud it is a pre-populated, read-only volume on another disk.
- **Data directory**: the per-city directory `prepare` writes its outputs to
  (`<data-dir>/<city-slug>/`). `import`, `compute` and `export` read it.
- **Region file**: the OSM extract of the state, region or country containing
  the city, `<region>-latest.osm.pbf`.
- **Checksum file**: the region file's MD5 checksum, `<region file>.md5`.
- **City extract**: `<city-slug>.osm`, the part of the region file inside the
  city boundary, produced by `osmium extract` in the data directory.
- **User-provided region file**: a region file already present in the data
  directory when `prepare` runs, whether a user put it there (custom input) or
  an earlier run copied it there.
- **Read in place**: using a cached file from its location in the cache, with no
  copy in the data directory.
- **Warm cache**: a cache that already holds every input a `prepare` run needs.
- **Cache snapshot**: for every file and directory of the cache, its relative
  path, and for files their size, modification time and content hash.

## Requirements

### Requirement 1: Read the region file in place

**User Story:** As an analyst running several cities of the same state, I want
`prepare` to use the cached region file without copying it, so that each data
directory does not hold another copy of a file that can weigh more than a
gigabyte.

#### Acceptance Criteria

1. WHEN `prepare` runs and the data directory holds no region file, the system
   SHALL use the region file and the checksum file from the cache.
2. WHEN `prepare` completes using the region file from the cache, the data
   directory SHALL contain neither the region file nor the checksum file.
3. WHEN `prepare` uses the region file from the cache, the system SHALL produce
   the city extract in the data directory from that file.
4. WHEN caching is disabled (`--no-cache`), the system SHALL download the region
   file and the checksum file into the data directory and use them from there.
5. The system SHALL choose where to read the region file from by the same rules
   whatever the platform (macOS, Linux, Windows, cloud) and whether the cache is
   writable or not, and SHALL NOT inspect the cache's permissions to choose.

### Requirement 2: User-provided region files keep precedence

**User Story:** As an analyst testing a hypothesis with my own OSM data, I want
the region file I put in the data directory to be used instead of the cached
one, so that custom inputs keep working as documented.

#### Acceptance Criteria

1. IF the data directory holds the region file when `prepare` runs, THEN the
   system SHALL use the region file and the checksum file from the data
   directory, and SHALL NOT use the cached ones for the city extract.
2. IF the data directory holds the region file but not its checksum file, THEN
   `prepare` SHALL fail with an error naming the missing checksum file.
3. The system SHALL NOT modify or delete a region file or a checksum file found
   in the data directory.

### Requirement 3: Check the integrity of the region file used

**User Story:** As an analyst, I want a corrupted region file to stop the run,
so that no analysis is computed from damaged OSM data.

#### Acceptance Criteria

1. WHEN `prepare` uses a region file, the system SHALL verify it against the
   checksum file from the same directory (cache or data directory).
2. IF the region file does not match its checksum file, THEN `prepare` SHALL
   fail with an error naming the region file's full path.
3. IF the region file read from the cache does not match its checksum file, THEN
   the system SHALL NOT modify or delete any file in the cache.

### Requirement 4: A prepare run never modifies a warm cache

**User Story:** As a maintainer, I want a test proving that `prepare` leaves a
warm cache untouched, so that runs behave the same against a local writable
cache and against the cloud's read-only volume.

#### Acceptance Criteria

1. WHILE the cache is warm, a `prepare` run SHALL NOT create, modify or delete
   any file or directory of the cache.
2. WHILE the cache is warm and the LODES year is given, a `prepare` run SHALL
   make no network request.
3. The test suite SHALL check criteria 4.1 and 4.2, by comparing cache snapshots
   taken before and after `prepare`, for a US city.
4. The test suite SHALL check criteria 4.1 and 4.2 for a non-US city with
   WorldPop data.
5. The test suite SHALL check criteria 4.1 and 4.2 for a non-US city with a
   synthetic population.
6. The tests of criteria 4.3 to 4.5 SHALL run in the existing unit test suite
   (`just test`) without `osmium`, a database or network access.

### Requirement 5: Later stages and other tools are unaffected

**User Story:** As an analyst, I want the data directory to stay sufficient for
the later stages, so that `import`, `compute` and `export` keep working without
the cache, as the Docker instructions show.

#### Acceptance Criteria

1. WHEN `prepare` has completed, `import`, `compute` and `export` SHALL succeed
   without access to the cache.
2. WHEN `bna-cache-warmer` warms a cache, the system SHALL store the region file
   and the checksum file in the cache as today.

### Requirement 6: Documentation matches the data directory

**User Story:** As an analyst reading the documentation, I want the listed data
directory content to match what `prepare` produces, so that I know where the
region file comes from and how to override it.

#### Acceptance Criteria

1. The documentation SHALL state that `prepare` reads the region file and its
   checksum file from the cache, and no longer lists them in a data directory
   produced automatically.
2. The documentation SHALL state that a region file placed in the data
   directory, with its checksum file, is used instead of the cached one.
