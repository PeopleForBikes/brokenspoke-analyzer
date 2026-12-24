# Requirements Document: Hide Stack Traces in the Console Scripts

## Introduction

Since #1382, `bna` shows an unexpected error as one `<Type>: <message>` line,
with a hint to run again with `-vv`, and prints the stack trace only from `-vv`
on. The other console scripts of the workspace do not: `bna-cache-warmer` and
`bna-batch` print a long stack trace for every error, which buries the one line
users need, and have no option to ask for more or less output. This feature,
requested in
[#1383](https://github.com/PeopleForBikes/brokenspoke-analyzer/issues/1383),
gives both the behavior of `bna`, and gives `bna-bench` the same verbosity
option.

`bna-bench` keeps printing the stack trace of a crash at every verbosity. This
is a decision of the team, and it narrows the "every console script" of the
issue: the bench is a developer tool, its expected errors are already one line,
and a crash in it is a bug to investigate.

**In scope:**

- `bna-cache-warmer` and `bna-batch`: the one-line error, and `-v/--verbose`.
- `bna-bench`: `-v/--verbose`, and loading `.env` once the verbosity is known.
- Sharing the code that `bna` already has, without changing what `bna` does.
- Replacing the legacy `main()` function of `bna-cache-warmer`.

**Out of scope:**

- Hiding the stack trace of a crash of `bna-bench`.
- Passing the verbosity of `bna-bench` on to the `bna` commands it starts.
- New log records, or changes to the existing ones.
- Changes to which errors stop a batch or a cache warm-up.

## Glossary

- **Console_Script**: A command installed by a workspace member: `bna`,
  `bna-batch`, `bna-bench` or `bna-cache-warmer`.
- **Unexpected_Error**: An exception that no command handles. Usage errors
  reported by Typer, `typer.Exit`, an interruption by the user, and the errors
  that `bna-bench` reports as `Error: <message>` are not unexpected errors.
- **One_Line_Error**: The log record `<Type>: <message>`, followed by the hint
  `Run again with -vv to see the stack trace.` The terminal may wrap it.
- **Verbosity**: The number of `-v` (or `--verbose`) flags given before any
  subcommand.
- **Env_File**: The `.env` file at the root of the git repository that contains
  the working directory.

## Requirements

### Requirement 1: One-line errors in the cache warmer and the batch

**User Story:** As a user of `bna-cache-warmer` or `bna-batch`, I want an error
to be one readable line, so that I see what went wrong without reading a stack
trace.

#### Acceptance Criteria

1. IF an Unexpected_Error occurs in `bna-cache-warmer` or `bna-batch` while the
   Verbosity is 0 or 1, THEN the system SHALL print the One_Line_Error on
   standard error, without a stack trace.
2. IF an Unexpected_Error occurs in `bna-cache-warmer` or `bna-batch` while the
   Verbosity is 2 or more, THEN the system SHALL print the full stack trace on
   standard error, without the hint.
3. IF an Unexpected_Error occurs in `bna-cache-warmer` or `bna-batch`, THEN the
   system SHALL exit with code 1, whatever the Verbosity.
4. IF the Unexpected_Error has no message, THEN the system SHALL print its type
   alone in the One_Line_Error.
5. IF the message of the Unexpected_Error contains square brackets, such as
   `[/x] [b]y[/b]`, THEN the system SHALL print them literally in the
   One_Line_Error.
6. The system SHALL NOT print any part of an Unexpected_Error on standard
   output.

### Requirement 2: Verbosity option

**User Story:** As a user of any Console_Script, I want the same `-v` option
everywhere, so that I ask for debugging output the same way in every tool.

#### Acceptance Criteria

1. The system SHALL accept `-v` and `--verbose`, repeatable, in
   `bna-cache-warmer`, `bna-batch` and `bna-bench`, and list the option in the
   `--help` of each.
2. The system SHALL show log records on standard error from the WARNING level at
   Verbosity 0, INFO at 1, DEBUG at 2, and every record at 3, in every
   Console_Script.
3. WHILE the Verbosity is 0, `bna-batch` SHALL hide the output of
   `docker compose up`, and WHILE it is 1 or more, `bna-batch` SHALL show it, as
   `bna run-with compose` does.

### Requirement 3: No change in `bna`, nor in normal exits

**User Story:** As a user with scripts around these tools, I want everything but
the display of unexpected errors to stay the same, so that nothing I built
breaks.

#### Acceptance Criteria

1. The system SHALL keep, for `bna`, the One_Line_Error, the Verbosity from
   which the stack trace is printed, and the exit codes that it has today.
2. WHEN a command succeeds, or `--help` or `--version` is given, every
   Console_Script SHALL exit with code 0.
3. IF the command line is wrong, such as an unknown option or subcommand, THEN
   every Console_Script SHALL print Typer's usage error on standard error and
   exit with code 2, without a One_Line_Error.
4. WHEN `bna-batch` is given `--version` and a batch file that does not exist,
   the system SHALL print the version and exit with code 0.

### Requirement 4: `bna-bench`

**User Story:** As a developer comparing two branches, I want `bna-bench` to
keep showing where it crashed, and to load `.env` only when a command runs, so
that a crash can be investigated from its first run.

#### Acceptance Criteria

1. IF an Unexpected_Error occurs in `bna-bench`, the loading of the Env_File
   included, THEN the system SHALL print the full stack trace on standard error
   and exit with code 2, whatever the Verbosity.
2. The system SHALL keep the exit codes of `bna-bench` for its other results: 0
   when nothing differs, 1 when something differs, and 2 with an
   `Error: <message>` line for the errors it expects.
3. WHEN a subcommand of `bna-bench` runs, the system SHALL load the Env_File
   before it reads `DATABASE_URL`, so that `--database-url` wins over an
   exported `DATABASE_URL`, which wins over the Env_File.
4. IF the Env_File cannot be read or decoded, THEN the system SHALL print a
   warning on standard error and run the subcommand.
5. WHEN `bna-bench --help` or `bna-bench --version` is run, the system SHALL NOT
   load the Env_File.
6. The system SHALL start the same `bna` commands, with the same arguments,
   whatever the Verbosity of `bna-bench`.

### Requirement 5: Entry point of the cache warmer

**User Story:** As a maintainer, I want `main()` to be the entry point of
`bna-cache-warmer`, as in `bna` and `bna-bench`, so that the tools are built the
same way.

#### Acceptance Criteria

1. The system SHALL run the same command line through the `bna-cache-warmer`
   console script, `python -m bna.cache_warmer.main`, and a call to
   `bna.cache_warmer.main.main()`.
2. WHEN `bna.cache_warmer.main.main()` is called without command-line arguments,
   the system SHALL print the help instead of warming the local cache.
3. The system SHALL keep the behavior of the `local` and `s3` subcommands when
   no error occurs.

### Requirement 6: Documentation

**User Story:** As a user upgrading to the next release, I want the changes
written down, so that I can adapt my scripts and logs.

#### Acceptance Criteria

1. The `Unreleased` section of `CHANGELOG.md` SHALL name the One_Line_Error of
   `bna-cache-warmer` and `bna-batch`, the new `-v/--verbose` option, and the
   replacement of the legacy `main()` by `bna-cache-warmer local`.
2. The usage documentation at the top of `packages/batch/src/bna/batch/main.py`
   SHALL describe `-v/--verbose`.
