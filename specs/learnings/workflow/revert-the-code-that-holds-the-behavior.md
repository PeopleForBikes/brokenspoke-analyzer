---
title:
  Prove a regression test guards a change by reverting the code that holds the
  behavior
date: 2026-12-07
updated: 2026-12-07
category: workflow
status: active
tags: [testing, regression, revert, pathlib, basetemp]
modules:
  [
    packages/lib/src/bna/lib/datastore.py,
    packages/cli/src/bna/cli/prepare.py,
    packages/cli/tests/test_prepare.py,
  ]
spec: packages/lib/specs/0000-cache-storage-dedup
related: [packages/lib/specs/0000-cache-storage-dedup/findings.md]
superseded_by:
---

# Prove a regression test guards a change by reverting the code that holds the behavior

## Context

`packages/lib/specs/0000-cache-storage-dedup` stopped copying the OSM region
file into the data directory. The change has two parts:

- in the library, `BNADataStore.download_osm_data` returns the absolute path of
  the region file to read, in the cache or the data directory
  (`packages/lib/src/bna/lib/datastore.py:518-525`);
- in the CLI, `prepare_` passes that path to osmium
  (`packages/cli/src/bna/cli/prepare.py:149`, `:155`) instead of building
  `data_dir / region_file_name`.

Three warm-cache tests guard it (`packages/cli/tests/test_prepare.py:565`,
`:584`, `:608`). They passed on their first run.

## Symptom

A new regression test that passes at once proves nothing by itself: it may not
exercise the code, or it may pass just as well without the change. The spec's
checkpoint asked to check this by reverting the CLI change and watching the
tests fail. That check would have passed with the old CLI line back, giving
false confidence.

## What Did Not Work

- Reverting the CLI line: `data_dir / region_file_name` gives the same path as
  before, because the library now returns an absolute path. The tests stay green
  with or without that line; it was never what held the behavior.

## Root Cause

`pathlib` drops the left operand when the right one is absolute:
`PurePosixPath("/data/x") / "/cache/r.pbf"` is `/cache/r.pbf`, and
`PureWindowsPath("C:/data") / "D:/cache/r.pbf"` is `D:\cache\r.pbf` (checked
with Python 3.15). On Windows, a rooted path without a drive keeps the left
operand's drive: `PureWindowsPath("C:/data") / "/cache/r.pbf"` is
`C:\cache\r.pbf`.

So once the library returns absolute paths, the CLI join is a no-op, and the
behavior lives entirely in `download_osm_data`. A revert only tests something if
it removes the code the behavior actually depends on.

## Solution

Two checks, run whenever a regression test passes at once:

1. **Look at what the test produced.** `uv run pytest <test> --basetemp=<dir>`
   keeps the temporary directories (pytest deletes `<dir>` first, so use a
   scratch path). Here each data directory held what `import` reads (census
   blocks, LODES CSVs, population, the city extract) and no region file, so the
   tests really ran the pipeline.
2. **Revert the code that holds the behavior, and read which assertion fails.**
   Putting the old `download_osm_data` back (through `fetch_from_source`, which
   copies the file and returns its bare name) made all three tests fail, on the
   region file osmium received (`test_prepare.py:557`); restoring it made them
   pass. The cache snapshot assertion just before it (`test_prepare.py:556`)
   passed on the old code too, which showed it guards a different property.

The spec's checkpoint was corrected to revert the library function
(`packages/lib/specs/0000-cache-storage-dedup/tasks.md` task 6).

## Prevention

- Before choosing what to revert, ask whether the change would still work
  without it. A path join, a default argument or a wrapper often makes one side
  of a change redundant.
- When a function starts returning absolute paths, its callers' joins become
  no-ops. Remove them so the code does not suggest otherwise, but do not count
  their removal as the change under test.
- Write the revert check into the spec's checkpoint, naming the function to
  revert, and note which assertion is expected to fail.
