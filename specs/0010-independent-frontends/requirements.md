# Requirements Document: Independent Frontends

## Introduction

The frontends are the workspace members that build an interface on top of
`bna-lib`: `bna-cli`, `bna-batch`, `bna-bench` and `bna-cache-warmer`. Today the
last three depend on `bna-cli`, which is therefore both a frontend and the
toolkit of the others: a change to the `bna` command can break them, and none of
them can be installed without it.

This feature, requested in
[#1450](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1450) and
planned for v4.0.0, moves what the frontends share into a new workspace member,
`bna-frontend`. Each frontend then depends only on `bna-lib` and `bna-frontend`,
and a test keeps it that way. Users of the commands see no difference.

**In scope:**

- The new library `bna-frontend`, holding the shared options, defaults, console,
  logger setup and error handling, and the code that runs a full analysis.
- Moving the rules that check the state and the FIPS code of a city to
  `bna-lib`, since they are about cities and not about an interface.
- Moving the four frontends to both, and removing `bna.cli.common`.
- A test that fails when a member depends on, or imports, a member it must not.
- The packaging, the Docker image, `CLAUDE.md` and the documentation.

**Out of scope:**

- Any change to a command, an option, a default or a message.
- The reader of cities files (#1448), which goes to `bna.lib.cities`.
- Keeping `bna.cli.common` as an alias of the new modules: v4.0.0 is a major
  release.
- Removing Docker Compose from `bna run-with compose` and `bna-batch`.
- The `bna` commands that `bna-bench` starts in the two trees it compares. They
  belong to those trees, not to the environment of `bna-bench`.

## Dependencies

This feature depends on three changes, which must all be implemented and merged
before it starts. Everywhere below, "before this feature" means the code with
all of them.

- **`specs/0009-hide-stack-traces`**, implemented by
  [#1429](https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1429). It
  creates the shared logger setup, the `-v` option and the one-line errors, and
  puts them in `bna.cli.common`. This feature moves them to the
  Frontend_Library. It replaces the location that 0009 chose, and none of the
  behavior that 0009 requires.
- **[#1438](https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1438)**,
  which has no specification. It gives the logger and the spinners one Rich
  console, also in `bna.cli.common`.
- **[#1410](https://github.com/PeopleForBikes/brokenspoke-analyzer/pull/1410)**,
  which has no specification. It changes the rules for the state and the FIPS
  code of a city, and how `bna` reports a city that breaks them. This feature
  moves these rules, and must not start from the older ones.

## Glossary

- **Core_Library**: `bna-lib`, imported as `bna.lib`.
- **Frontend_Library**: `bna-frontend`, imported as `bna.frontend`.
- **Frontend**: Any workspace member other than the Core_Library and the
  Frontend_Library. Today: `bna-cli`, `bna-batch`, `bna-bench` and
  `bna-cache-warmer`.
- **Console_Script**: A command installed by a Frontend: `bna`, `bna-batch`,
  `bna-bench` or `bna-cache-warmer`.
- **Shared_Console**: The one Rich console, writing to standard error, that
  #1438 introduces.
- **City_Rules**: The rules of #1410 for the state and the FIPS code of a city.
  A US city needs a known state, and a code of 1 to 7 digits that belongs to
  that state, which is padded with zeros to 7. A non-US city always uses
  `0000000`.
- **Full_Analysis**: The prepare, import, compute and export steps for one city,
  as `bna run` and `bna run-with compose` run them.

## Requirements

### Requirement 1: Frontends independent from each other

**User Story:** As a maintainer, I want each Frontend to stand alone, so that a
change to one cannot break another and each can be installed by itself.

#### Acceptance Criteria

1. Each Frontend SHALL declare no workspace member as a dependency other than
   the Core_Library and the Frontend_Library.
2. Each Frontend SHALL import no workspace member, in its source and its tests,
   other than itself, the Core_Library and the Frontend_Library.
3. WHEN a Frontend is installed in an empty environment with only the
   Core_Library and the Frontend_Library, its Console_Script SHALL run `--help`
   and `--version` with exit code 0.

### Requirement 2: A library for the frontends

**User Story:** As a developer of a Frontend, I want one place for what the
frontends share, so that they behave the same way without depending on each
other.

#### Acceptance Criteria

1. The Frontend_Library SHALL be the workspace member `packages/frontend`,
   distribution `bna-frontend`, importable as `bna.frontend`, and SHALL install
   no console script.
2. The Frontend_Library SHALL depend on no workspace member other than the
   Core_Library.
3. The Core_Library SHALL depend on, and import, neither another workspace
   member nor `typer`.
4. The Frontend_Library SHALL provide the code that runs a Full_Analysis, with
   and without Docker Compose, and `bna` and `bna-batch` SHALL both use it.
5. The repository's quality command, `just ci`, SHALL lint, type-check, test,
   measure the coverage of, document and check the wheel of the
   Frontend_Library.
6. The Frontend_Library SHALL name each of its modules after what it holds, and
   SHALL have no catch-all module, such as `common`: everything in this library
   is common to the frontends.
7. The Core_Library SHALL provide the City_Rules, and every Frontend and the
   Frontend_Library SHALL use them from there.

### Requirement 3: A guard against new dependencies

**User Story:** As a reviewer, I want a test to refuse a dependency between two
frontends, so that the problem does not come back unnoticed.

#### Acceptance Criteria

1. IF a Frontend declares another Frontend as a dependency, THEN the test suite
   SHALL fail with a message naming both members.
2. IF a Python file of a Frontend, tests included, imports another Frontend,
   THEN the test suite SHALL fail with a message naming the file and the import.
3. IF the Core_Library or the Frontend_Library breaks criterion 2.2 or 2.3, THEN
   the test suite SHALL fail in the same way.
4. WHEN a member is added to the workspace, the system SHALL check it as a
   Frontend without any change to the test.
5. The system SHALL detect an import wherever it is in a file, `lazy` imports
   and imports inside a function or an `if TYPE_CHECKING` block included.

### Requirement 4: No change for users

**User Story:** As a user with scripts around these tools, I want them to work
as before, so that the upgrade costs me nothing.

#### Acceptance Criteria

1. The system SHALL keep the commands, arguments, options, defaults and help
   texts of the four Console_Scripts.
2. The system SHALL keep the exit codes and the messages of the four
   Console_Scripts, and the stream, standard output or standard error, that each
   message goes to.
3. WHEN `bna run`, `bna run-with compose` or `bna-batch` analyzes a city from
   given inputs, the system SHALL export the same results as before this
   feature.
4. IF `docker compose up`, the analysis or the Docker cleanup fails, THEN
   `bna run-with compose` and `bna-batch` SHALL report the failure and clean up
   as before this feature.
5. WHILE no `-v` flag is given, `bna run-with compose` and `bna-batch` SHALL
   hide the output of `docker compose up`, and WHILE at least one is given, they
   SHALL show it.
6. IF a US city breaks the City_Rules, THEN `bna` SHALL report a usage error
   naming the argument and exit with code 2, and `bna-batch` SHALL report an
   unexpected error and exit with code 1, as before this feature.
7. WHEN a FIPS code other than `0` is given for a non-US city, `bna` and
   `bna-batch` SHALL log a warning that it is ignored, and analyze the city.

### Requirement 5: One console

**User Story:** As a user watching a long analysis, I want log records and
progress spinners to share one console, so that they do not garble each other.

#### Acceptance Criteria

1. In each Console_Script, the logger and every progress message and spinner
   printed with Rich SHALL use the Shared_Console.
2. The system SHALL create the Shared_Console in the Frontend_Library only.

The report that `bna-bench` prints on standard output is a result, not a
progress message, and keeps its own console.

### Requirement 6: Packaging

**User Story:** As a maintainer publishing a release, I want the new library
shipped with the others, so that the Docker image and the release keep working.

#### Acceptance Criteria

1. The Docker image SHALL install the Frontend_Library from the wheel built from
   the repository, never from a package index.
2. Each member SHALL declare the third-party packages that it imports, and SHALL
   NOT keep one that it stops importing because of this feature.
3. The Frontend_Library SHALL read its version from the root `VERSION` file.

### Requirement 7: Documentation

**User Story:** As a contributor, or an agent, I want the documentation to
describe the new dependencies, so that I put new code in the right place.

#### Acceptance Criteria

1. `CLAUDE.md` SHALL describe the Frontend_Library, state that no Frontend
   depends on another, and no longer say that one depends on `bna-cli`.
2. The `bna-bench` acceptance check of `CLAUDE.md` SHALL apply to changes of the
   Frontend_Library, and name the module that holds the prepare step.
3. The workspace layout in `.github/CONTRIBUTING.md` SHALL list every member.
4. The API reference SHALL document the modules of the Frontend_Library.
5. The `Unreleased` section of `CHANGELOG.md` SHALL say that `bna.cli.common` is
   removed, name the modules of the Frontend_Library and of the Core_Library
   that replace it, and say that the code running a Full_Analysis moved to the
   Frontend_Library.
