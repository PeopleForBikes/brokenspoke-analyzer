# Contributing

## General guidelines

The Brokenspoke-analyzer project follows the
[BNA Mechanics Contributing Guidelines](https://peopleforbikes.github.io/contributing/).
Refer to them for general principles.

In the sections below we provide instructions for how to set up a
[developer environment locally](Developer_environment) or using a
[development container](Development_container). Specific instructions will be
described in other sections on this page.

## Pull requests created by AI agents

Every pull request needs a manual review before it is merged. An AI agent such
as Claude Code opens pull requests under the identity of the person running it,
and GitHub does not let that person approve their own pull request. So the
author reviews the code first, then lets the team know:

1. The agent always opens the pull request as a draft.
2. The author reviews the whole change and fixes anything they are not happy
   with. They answer for this code as if they had written it themselves.
3. The author marks the pull request as ready for review, and posts this
   comment:

   ```text
   Self-review done ✅ ready for more eyes 👀
   ```

4. A teammate reviews and approves it, as for any other pull request.

Reviewers wait for that comment before starting their review.

(Developer_environment)=

## Developer environment

### Requirements

- [Just] (See the "Administration tasks" section for details)
- [Uv]
- [Python] 3.12+
- [Docker]
- [Osmium]

### Setup

Fork [brokenspoke-analyzer] into your account. Clone your fork for local
development:

```bash
git clone git@github.com:your_username/brokenspoke-analyzer.git
```

Then `cd` into `brokenspoke-analyzer`, and to setup the project and install
dependencies, run:

```bash
uv sync --all-extras --dev
```

#### Workspace layout

The repository is a
[uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/). Each
tool is a member under `packages/`:

| Directory               | Distribution       | Import name        |
| :---------------------- | :----------------- | :----------------- |
| `packages/lib`          | `bna-lib`          | `bna.lib`          |
| `packages/cli`          | `bna-cli`          | `bna.cli`          |
| `packages/batch`        | `bna-batch`        | `bna.batch`        |
| `packages/cache-warmer` | `bna-cache-warmer` | `bna.cache_warmer` |

Every member installs its code under the shared `bna` namespace package, in
`packages/<member>/src/bna/<member>/`. `bna` must stay a namespace package:
never add a `src/bna/__init__.py` to a member. Python would then load `bna` from
that member only, and the other members' code could no longer be imported.
`packages/lib/tests/test_namespace.py` fails if such a file appears.

#### Database

The [brokenspoke-analyzer] requires a PosgreSQL/PostGIS server to run the
analysis.

We provide 2 options to make it easy for the developpers to set it up:

- a Docker compose file which spins up the server with all the required
  extensions
- a `configure` sub-command which helps configuring the server

## Serving the documentation site

To render the site when adding new content, run the following command:

```bash
just docs-autobuild
```

Then open the <http://127.0.0.1:1111> URL to view the site.

The content will automatically be refreshed when a file is saved on disk.

(Administration_tasks)=

## Administration tasks

Administration tasks are being provided as convenience in a `justfile`.

More information about [Just] can be found in their repository. The
[installation](https://github.com/casey/just#installation) section of their
documentation will guide you through the setup process.

Run `just -l` to see the list of provided tasks.

[just]: https://github.com/casey/just
[uv]: https://docs.astral.sh/uv/
[python]: https://www.python.org/downloads/
[docker]: https://www.docker.com/get-started/
[osmium]: https://osmcode.org/osmium-tool/

### Running the BNA using Brokenspoke-analyzer

To run using the virtual environment, prefix all your commands with:

```bash
uv run
```

See the
[command reference manual](https://docs.astral.sh/uv/reference/cli/#uv-run) for
more details.

The `brokenspoke-analyzer` can be run using the `bna` script defined in
`pyproject.toml` or by activating the virtual environment that was created by
[uv] inside the project and running the cli commands. To run the modified BNA
for a city in the US, for example Flagstaff, AZ, using the `bna` script:

```bash
uv run bna --help
```

For example to run an analysis for Santa Rosa, NM:

```bash
uv run bna run usa "santa rosa" "new mexico" 3570670
```

[brokenspoke-analyzer]: https://github.com/PeopleForBikes/brokenspoke-analyzer

### AI agents in the nono sandbox

The `justfile` provides recipes to run Claude Code inside the [nono] sandbox,
using the team's `pfb-claude` profile:

- `just nono-claude` uses the profile as it is, and Claude asks before running
  commands.
- `just nono-claude-danger` skips Claude's permission prompts, and lets the
  agent download the data an analysis needs. These extra permissions are added
  by this project's recipe only. The shared `pfb-claude` profile does not
  change.

The extra permissions of `just nono-claude-danger` are:

| Permission                                 | Needed for                                   |
| :----------------------------------------- | :------------------------------------------- |
| `www2.census.gov`                          | US Census TIGER boundaries and census blocks |
| `lehd.ces.census.gov`                      | US Census LODES jobs data                    |
| `data.worldpop.org`                        | WorldPop population data, outside the US     |
| `s3.amazonaws.com/pfb-public-documents/**` | PeopleForBikes public documents (S3 bucket)  |

S3 is limited to the `pfb-public-documents` bucket: nono intercepts the TLS
traffic to `s3.amazonaws.com` and rejects any other path, so the agent cannot
download from, or upload to, any other bucket.

```{important}
**Agents do not get access to Docker, on purpose.**

Anything that can talk to the Docker daemon controls it: an agent could start
a container that mounts any folder Docker shares with its virtual machine (with
Docker Desktop, the whole of `/Users`), including the folders nono protects,
such as `~/.ssh` or `~/.aws`. The network traffic of containers does not go
through nono's proxy either. Docker access would void most of the sandbox, so
do not add the Docker socket to the recipe.

As a consequence, `bna run-with compose` and `bna configure docker` do not work
inside the sandbox.
```

To let an agent run analyses, start the database yourself, outside the sandbox,
before starting the agent. `just compose-up` returns once the database is
healthy:

```bash
just compose-up
just nono-claude-danger
```

The agent then works with the database through `localhost:5432`, which the
`pfb-claude` profile opens:

```bash
export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/postgres
uv run bna configure custom 4 4096 postgres
uv run bna run "united states" "santa rosa" "new mexico" 3570670
```

`bna run` also exports the results. Before the next analysis, the agent must
clean the database, otherwise the next run fails:

```bash
uv run bna configure reset
```

If the database itself needs a fresh start, recreate it outside the sandbox with
`just compose`, which runs `just compose-down` then `just compose-up`. The agent
must then run `bna configure custom` again. When you are done, stop the
database, outside the sandbox, with `just compose-down`.

### Claude Code settings

Contributors choose how they work with AI agents: some use the nono sandbox and
the team's Claude Code settings, others do not. So this repository, like every
PeopleForBikes repository, does not commit Claude Code settings: there is no
`.claude/settings.json`, and Git ignores it.

To use the team's shared settings (permission rules, the `pfb-plugins`
marketplace and the `pfb-sdld` plugin), merge them from [ai-toolkit] into your
own `.claude/settings.local.json`, which Git ignores too. From a clone of
ai-toolkit, up to date with its `main` branch:

```bash
python3 scripts/sync_claude_settings.py claude/settings/base.json \
  path/to/brokenspoke-analyzer/.claude/settings.local.json
```

The merge only adds entries, so your own settings are kept. Run it again
whenever the shared settings change.

[ai-toolkit]: https://github.com/PeopleForBikes/ai-toolkit
[nono]: https://nono.sh

(Development_container)=

## Development Container

This method provides a replicable developer and debugging environment based on a
VS Code development container.

Build and open the application in a development container in VS Code by running
the command `Dev Containers: Rebuild and Reopen in Container` via the command
palette (⇧⌘P in Mac or `Ctrl+Shift+P` in Windows). The database will be started
in the background and once the development container opens, a terminal will be
available to run the analyzer.

In the development container's terminal, configure the database:

```bash
bna -vv configure custom 4 4096 postgres
```

Run the analysis:

```bash
bna -vv run "united states" "santa rosa" "new mexico" 3570670
```

After the analysis runs, by default, the results will be exported locally.

All the [administration tasks](Administration_tasks) can also be ran inside the
development container.

Close the container and return to your local environment by running the command
`Dev Containers: Reopen Folder Locally` via the command palette (⇧⌘P in Mac or
`Ctrl+Shift+P` in Windows). The container running the database will be stopped.

### Debugging

You can make changes to the source code of `brokenspoke-analyzer` and run the
debugger to see the effect of your changes. But since the `bna-lib` and
`bna-cli` packages are already installed in the dev container, running the
system `python` interpreter in `/usr/local/bin/python/` will run the ones
installed in `/usr/local/lib/python3.15/site-packages`. What we need to do is
run the debugger using the sources in `/usr/src/app` so we create a virtual
environment:

```bash
uv sync
```

Run from the workspace root, `uv sync` editable-installs every workspace member
at once, so both packages are picked up from the sources.

Then we open the the command palette (⇧⌘P in Mac or `Ctrl+Shift+P` in Windows)
and choose `Python: Select Interpreter`, `./.venv/bin/python`. Once we are set
up, we can place breakpoints, and the debugger will pause at breakpoints.
