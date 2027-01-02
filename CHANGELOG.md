# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning].

## [Unreleased]

### Added

- `import all` and `import osm` gained the `--city-speed-limit` option of
  `prepare` and `run`. [#1360]

### Changed

- `prepare` reads the OSM region file from the cache instead of copying it into
  the data directory, which saves the size of the region file in every data
  directory. [#1336]
- Removed the unused `tdg_id` column of `neighborhood_ways`. [#1330]
- Numbered the paths by `road_id` and the destinations by `osm_id`. [#1330]
- Accepted a low-stress route between two census blocks that is at most 250 m
  longer than the shortest one, as well as one at most 1.25 times as long.
  [#1418]

### Fixed

- Fixed low order segment stress output so it matches the methodology. [#1163]
- Fixed the download of the US job data when `--lodes-year` is given. [#1306]
- Made the exports byte-identical between two runs. [#1330]
- Fixed the duplicated `mileage` rows when computing twice. [#1330]
- Allowed a read-only `--cache-dir`. A file missing from a read-only cache now
  stops the command with an error naming the file. [#1339]
- `import all` and `import osm` store the city speed limit that `prepare` set
  for a non-US city (30 mph by default), as `run` does. They used to store none.
  [#1360]
- `--city-speed-limit` refuses values below 1: `prepare` replaced 0 with 30
  while the import stored 0. [#1360]
- Fixed stress output for motorways & trunks which have protected
  infrastructure. [#1355]
- Fix bug in identifying one-way contraflow and two-way cycle tracks. [#1107]
- `configure` reloads the database configuration, so that the settings it writes
  take effect, and warns about the ones that need a restart. [#1357]
- Connected census blocks at low stress only through a low-stress route, from
  the roads that belong to each block. [#1396]
- `bna-cache-warmer --clear-osm` deletes the cached OSM data instead of
  crashing. [#1406]
- `bna-cache-warmer` goes on when an OSM region fails to download or to be
  cached, then lists the missing regions and exits with an error. It used to
  exit with 0, or to stop at the first connection or storage error. [#1407]
- `bna-cache-warmer` no longer downloads the five multi-state US extracts, such
  as `us-west`, which duplicate the states. [#1407]
- `bna-cache-warmer` caches the OSM data of Georgia (US) and Beijing, and
  `beijing` is accepted as an OSM region. [#1407]

[#1163]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1163
[#1306]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1306
[#1330]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1330
[#1360]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1360
[#1336]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1336
[#1339]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1339
[#1355]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1355
[#1357]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1357
[#1107]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1107
[#1396]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1396
[#1418]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1418
[#1406]: https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1406
[#1407]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1407

## [3.3.0] - 2026-10-29

### Fixed

- Fixed the `--city-speed-limit` flag in the CLI. [#1242]

### Changed

- Refined the specs for detecting protected bike lanes. [#1250]

[#1242]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1242
[#1250]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1250
[3.3.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.3.0

## [3.2.5] - 2026-09-04

### Fixed

- Fixed the OSM download for Czech Republic. [#1209]
- Honored the `--city-speed-limit` flag. [#1213]
- Fixed the import of US job data only when available from the US Census Bureau.
  [#1214]
- Fixed the population grid provided by WorldPop. [#1215] [#1216]

[#1209]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1209
[#1213]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1213
[#1214]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1214
[#1215]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1215
[#1216]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1216
[3.2.5]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.2.5

## [3.2.4] - 2026-08-21

### Fixed

- Updated custom OSM region mapping for Geofabrik. [#1201]

[#1201]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1198
[3.2.4]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.2.4

## [3.2.3] - 2026-08-15

### Fixed

- Handled unsupported or ambiguous places in `pyrosm`. [#1198]

[#1198]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1198
[3.2.3]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.2.3

## [3.2.2] - 2026-08-10

### Fixed

- Fixed country name conversion to ISO 3166 representation. [#1195]

[#1195]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1195
[3.2.2]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.2.2

## [3.2.1] - 2026-08-09

### Fixed

- Fixed export issues cause by using the `trio` async framework. [#1190]

### Changed

- Updated the logic of the `cache-warmer` script. [#1191]

[#1190]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1190
[#1191]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1191
[3.2.1]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.2.1

## [3.2.0] - 2026-08-02

### Changed

- Expand the exporter to support more object stores. [#1059]
- Add SourceAdapters to BNAStore. [#1069]
- Add WorldPop support for all/supported countries. [#1167]

[#1059]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1059
[#1069]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1069
[#1167]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1167
[3.2.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.2.0

## [3.1.1] - 2026-04-03

### Fixed

- Fixed bug where the `--with-bundle` flag was not honored for all exports.
  [#1063]

[#1063]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1063
[3.1.1]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.1.1

## [3.1.0] - 2026-04-01

### Fixed

- Exclude blocks with null cost from connected census blocks. [#1031]
- Remove parking and set widths for higher segment stress. [#1046]
- Exclude miniature train stations. [#1055]
- Fix two-way cycle tracks. [#1057]

### Changed

- Calculate overall score by weighted census blocks. [#1054]
- Include shop=\* in retail destinations. [#1056]

### Added

- Improve mileage calculation speed. [#1053]

[#1031]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1031
[#1046]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1046
[#1053]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1053
[#1054]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1054
[#1055]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1055
[#1056]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1056
[#1057]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1057
[3.1.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.1.0

## [3.0.0] - 2026-01-28

We are thrilled to announce the release of version 3.0.0, our latest milestone
and the result of months of steady work over the past year.

This update brings a number of improvements that make the analyzer more
reliable, easier to use, and better aligned with current data sources. We’ve
updated core dependencies, added support for new OSM tagging conventions,
improved boundary handling, refreshed population and employment data, and fixed
several long-standing issues. Together, these changes should make analyses more
accurate and reduce the amount of troubleshooting needed when running cities in
different regions.

We want to highlight the contribution of
[Mitchell Henke](mailto:mitchell@mitchellhenke.com), who has consistently helped
move the project forward through thoughtful PRs and careful reviews. His work
has directly shaped several of the improvements included in this release.

We also want to recognize the broader ecosystem, from OSM mappers to data tool
maintainers, which plays a major role in making tools like this possible.

Finally, thank you to everyone who reported bugs, proposed fixes, or contributed
ideas along the way. Your feedback directly improves the tool, and we’re
grateful for every contribution, no matter the size.

### Fixed

- Added support for US Census County Subdivisions [#991]
- Implemented an exception for Puerto Rico. [#978]

### Changed

- Simplify stress designation on lower order segments [#1011]
- Higher order segment stress updates [#1010]
- Ignore width for footpaths where bike=designated [#1007]
- Autodetect latest LODES year. [#967]
- Upgrade to `osm2pgrouting` 3. [#977]
- Use Census Bureau boundaries for US cities. [#956]
- Exclude calculating census blocks that are outside of boundary. [#896]
- Use 2020 Census Population and Employment Data. [#850]
- Better documentation. [multiple PRs]

### Added

- Add ferry terminals to transit destinations [#1006]
- Add Classifying Bike Infrastructure with QGIS How-to Guide [#1004]
- Export city boundaries. [#953]
- Support new contraflow bike lane tagging. [#890]
- Remove redundant LODES table updates. [#888]
- Support new pedestrian island tagging when setting island column. [#900]
- Implement a caching mechanism. [#894]
- Add missing block-level category scores. [#961]

[#850]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/850
[#888]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/888
[#890]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/890
[#894]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/894
[#896]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/896
[#900]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/900
[#953]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/953
[#956]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/956
[#961]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/961
[#967]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/967
[#977]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/977
[#991]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/991
[#1004]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1004
[#1006]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1006
[#1007]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1007
[#1010]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1010
[#1011]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1011
[3.0.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/3.0.0

## [2.6.5] - 2025-10-04

### Fixed

- Fixed logic to retrieve city boundaries. [#947]
- Removed the country of Georgia from the Geofabrik client. [#948]
- Escaped special characters in SQL command to export files. [#949]

[#947]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/947
[#948]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/948
[#949]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/949
[2.6.5]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.6.5

## [2.6.4] - 2025-09-05

### Fixed

- Fixed PostgreSQL healthcheck command. [#914]

### Changed

- Improved osmnx query to be more specific. [#913]
- Improved DEV container user experience. [#925]

[#913]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/913
[#914]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/914
[#925]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/925
[2.6.4]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.6.4

## [2.6.3] - 2025-08-06

### Fixed

- Fixed conversion of zero to NULL in SQL query substitution .[#895]
- Fixed ignored `lodes_year` parameter in the run-with command.[#910]

[#895]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/895
[#910]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/910
[2.6.3]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.6.3

## [2.6.2] - 2025-07-23

### Fixed

- Excluded golf courses paths from bicycle infrastructure. [#889]

[#889]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/889
[2.6.2]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.6.2

## [2.6.1] - 2025-06-29

### Fixed

- Fixed a bug preventing to export the results in some cases. [#883]

[#883]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/883
[2.6.1]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.6.1

## [2.6.0] - 2025-06-18

### Fixed

- Removed unused columns and indices in `neighborhood_connected_census_blocks`
  table. [#824]
- Fixed normalizing country name before building location slug in compute
  command. [#851]
- Fixed the calver algorithm to handle more than 10 revisions. [#856]
- Fixed issues preventing running cities in Malaysia. [#864]

### Changed

- Used new format for street parking tagging. [#807]
- Excluded ways with access=private or have access=no and do no explicitly allow
  bicycles. [#847]

### Added

- Added cache folder for downloads. [#842]
- Added ability to run partial analysis. [#845]
- Added ability to compute bike lane mileage. [#831] [#870]

### External contributor(s)

- [@mitchellhenke](https://github.com/mitchellhenke)

[#807]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/807
[#824]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/824
[#831]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/831
[#842]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/842
[#845]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/845
[#847]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/847
[#851]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/851
[#856]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/856
[#864]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/864
[#870]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/870
[2.6.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.6.0

## [2.5.0] - 2025-03-22

### Fixed

- Water blocks where not being deleted. [#832]
- `--export-dir` option was ignored. [#820]

### Changed

- Updated `width` calculation logic. [#800]

### Added

- Added the ability to use a development container for local development. [#718]

[#718]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/718
[#800]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/800
[#820]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/820
[#832]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/832
[2.5.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.5.0

## [2.4.0] - 2024-11-13

### Fixed

- Prevent database tables from being moved incorrectly. [#727]
- Extra dependencies were not being installed in the Docker image. [#729]

### Added

- Update the Docker Compose file to use PostgreSQL 17 and PostGIS 3.4. [#724]
- Export all tables as GeoJSON. [#726]

[#724]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/724
[#726]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/726
[#727]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/727
[#729]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/729
[2.4.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.4.0

## [2.3.0] - 2024-09-17

### Fixed

- Fixed table name in census block calculations. [#648]

### Changed

- Added indexes for intersection_to and intersection_from on neighborhood_ways.
  [#654]
- Reduced size of connected roads tables and indexes. [#660]

### New contributor(s)

A warm welcome and big thank you to our new contributor(s) for this release:

- [@mitchellhenke](https://github.com/mitchellhenke)

Thank you for joining our community and making a difference!

[#648]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/648
[#654]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/654
[#660]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/660
[2.3.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.3.0

## [2.2.1] - 2024-07-06

### Fixed

- Fixed the Docker image. [#652]

[#652]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/652
[2.2.1]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.2.1

## [2.2.0] - 2024-07-06 [YANKED]

### Added

- Added the ability to bundle the results. [#617]

[#617]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/617
[2.2.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.2.0

## [2.1.2] - 2024-05-14

### Fixed

- Added missing parameter to the `run` command. [#603]

[#603]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/603
[2.1.2]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.1.2

## [2.1.1] - 2024-03-16

This is a release to fix the release workflows.

[2.1.1]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.1.1

## [2.1.0] - 2024-03-16

### Added

- Added a new CLI sub-command to export results to a custom S3 bucket. [#518]

### Changed

- Updated dentists, doctors, hospitals, pharmacies, retail, and schools to
  incorporate alternate or new OSM tags. [#542]

[#518]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/518
[#542]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/542
[2.1.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.1.0

## [2.0.0] - 2024-02-19

We are incredibly proud to announce the release of version 2.0.0 of the
brokenspoke-analyzer, a significant milestone marking a comprehensive overhaul
of the original Bicycle Network Analyzer.

In the process of rewriting the original tool, and incorporating it into the
brokenspoke-analyzer, a myriad of changes and improvements were implemented to
enhance its functionality and performance.

However, given the extensive nature of these modifications, providing a detailed
changelog for every feature proved impractical and overwhelming.

Instead, the decision was made to focus on the overarching shift from Bash to
Python in the changelog, emphasizing the fundamental improvements and the
migration to a more robust programming language.

Moving forward, a commitment has been made to maintain a comprehensive and
up-to-date changelog, ensuring that all future enhancements and features will be
meticulously documented to provide transparency and facilitate user
understanding.

[2.0.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.0.0

## [2.0.0-alpha] - 2023-09-16

### Added

- Add Python scripts for importing data into database and configuring database.
  [#265]
- Enable MyPy to ensure coherence between the various parameters passed from the
  command line to the core modules. [#282]
- Add Python scripts for computing the analysis. [#291]
- Add Python scripts for exporting the results of the analysis using the calver
  naming scheme. [#294]
- Add the capability to package the application as a Docker container. [#301]
- Add the `run` sub-command. [#305]
- Add the `run-with` sub-command. [#310]
- Add the `run-with compare` sub-command. [#315]
- Add end-to-end testing for comparing the results between the brokenspokespoke
  analyzer and the original BNA. [#316]
- Add a new CI workflow to run end-to-end tests. [#321]
- Add a feature to validate downloaded PBF OpenStreetMap files using md5
  checksums and gzip files using the `gzip` package. [#329]

### Changed

- Update and reorganize the CLI. [#274]
- Update the documentation. [#330]

### Fixed

- Various SQL-related fixes. [#320]

[#265]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/265
[#274]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/274
[#282]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/282
[#291]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/291
[#294]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/294
[#301]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/301
[#305]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/305
[#310]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/310
[#315]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/315
[#316]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/316
[#320]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/320
[#321]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/321
[#329]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/329
[#330]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/330
[2.0.0-alpha]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/2.0.0-alpha

## [1.3.0] - 2023-08-20

### Added

- Add an option to name the container running the analysis. [#215]
- Add a dataset to represent California. [#223]
- Add a CLI flag to specify the city FIPS code. [#240]
- Add capability to retry and cleanup partial downloads. [#272]

### Changed

- Replaced GDAL dependency with pandas. [#259]

### Fixed

- Bind the `population.zip` file to the internal `/data` directory. [#211]
- Ensure the boundary shapefile encoding is UTF-8. [#212]
- Fix the logic to retrieve the state information. [#213]
- Sanitize variables passed to the Docker container. [#214]
- Ensure the District of Columbia is considered as a US state. [#220]
- Ensure regions use only ASCII characters. [#225]
- Use mph for the default speed limit instead of km/h. [#239]

[#211]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/211
[#212]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/212
[#213]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/213
[#214]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/214
[#215]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/215
[#220]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/220
[#223]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/223
[#225]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/225
[#239]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/239
[#240]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/240
[#259]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/259
[#272]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/272
[1.3.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/1.3.0

## [1.2.1] - 2023-06-18

### Fixed

- Fix the Geofabrik downloader for Spain. [#205]
- Adjust synthetic population shapefile name. [#206]

[#205]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/205
[#206]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/206
[1.2.1]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/1.2.1

## [1.2.0] - 2023-06-14

### Added

- Update the `bna prepare` command to fetch all the required files even for US
  cities. [#192]

[#192]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/192

### Fixed

- Fix BNA run parameters in case the target is a US city. [#152]
- Fix invalid CLI arguments for the `bna prepare` command. [#190]
- Fix the `output_dir` option of the `bna prepare` command. [#191]

[#152]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/152
[#190]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/190
[#191]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/191
[1.2.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/1.2.0

## [1.1.0] - 2022-10-08

### Fixed

- Add better support for international cities. [#52]

### Changed

- Updated the analyzer image to 0.16.1. [#52]

[#52]: https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/52
[1.1.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/1.1.0

## [1.0.0] - 2022-08-14

First stable version.

[1.0.0]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/1.0.0

## [1.0.0-rc.1] - 2022-08-07

This is the first usable release. It is possible to run analysis for any city in
the world (although the analyzer will fail for some of them).

The tool is still a bit rough on the edges, that is why this is a release
candidate, but the quirks will be ironned out for 1.0.0.

[1.0.0-rc.1]:
  https://github.com/PeopleForBikes/brokenspoke-analyzer/releases/tag/1.0.0-rc.1
[Semantic Versioning]: https://semver.org/spec/v2.0.0.html
