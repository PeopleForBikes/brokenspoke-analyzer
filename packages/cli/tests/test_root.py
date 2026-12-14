"""Test the root module."""

from importlib import metadata

from typer.testing import CliRunner

from bna.cli import root

runner = CliRunner()


def test_help_lists_the_subcommands() -> None:
    """Ensure the top level help advertises every pipeline stage."""
    result = runner.invoke(root.app, ["--help"])
    assert result.exit_code == 0
    for subcommand in [
        "cache",
        "compute",
        "configure",
        "export",
        "import",
        "prepare",
        "run",
        "run-with",
    ]:
        assert subcommand in result.output


def test_version_reports_the_cli_distribution_version() -> None:
    """Ensure ``--version`` reads the version of the ``bna-cli`` distribution."""
    result = runner.invoke(root.app, ["--version"])
    assert result.exit_code == 0
    assert metadata.version("bna-cli") in result.output


def test_subcommand_help_runs_the_root_callback() -> None:
    """Ensure a subcommand runs the root callbacks, ``--version`` included.

    The root ``--help`` exits before the option callbacks run, so it cannot
    detect a callback that fails on every invocation.
    """
    result = runner.invoke(root.app, ["cache", "--help"])
    assert result.exit_code == 0, result.output


def test_completion_lists_the_matching_subcommands() -> None:
    """Ensure the shell completion offers the subcommands matching a prefix.

    The completion scripts that ``--install-completion`` installs call ``bna``
    with these environment variables on every <TAB>.
    """
    result = runner.invoke(
        root.app,
        [],
        prog_name="bna",
        env={"_BNA_COMPLETE": "complete_zsh", "_TYPER_COMPLETE_ARGS": "bna ru"},
    )
    assert result.exit_code == 0, result.output
    assert '"run":"Run a full analysis."' in result.output
    assert '"run-with":"Run an analysis in different ways."' in result.output
    assert "configure" not in result.output


def test_completion_reaches_the_nested_commands() -> None:
    """Ensure the shell completion offers the commands of a sub-application."""
    result = runner.invoke(
        root.app,
        [],
        prog_name="bna",
        env={
            "_BNA_COMPLETE": "complete_bash",
            "COMP_WORDS": "bna run-with ",
            "COMP_CWORD": "2",
        },
    )
    assert result.exit_code == 0, result.output
    assert result.output.split() == ["compose"]
