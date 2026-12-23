import asyncio
import sys
from pathlib import Path

import pytest

from cyclopts import App


def test_version_print_console_from_init(app, console):
    app.console = console

    with console.capture() as capture:
        app.version_print()

    assert "0.0.0\n" == capture.get()


def test_version_print_console_from_method(app, console):
    with console.capture() as capture:
        app.version_print(console)

    assert "0.0.0\n" == capture.get()


def test_version_print_console_none(app, console):
    app.version = None
    with console.capture() as capture:
        app.version_print(console)

    assert "0.0.0\n" == capture.get()


def test_version_print_custom_string(app, console):
    """The asterisks also test to make sure the proper help_format is being used."""
    app.version = "**foo**"

    with console.capture() as capture:
        app.version_print(console)

    assert "foo\n" == capture.get()


def test_version_print_custom_callable(app, console):
    def my_version():
        return "**foo**"

    app.version = my_version

    with console.capture() as capture:
        app.version_print(console)

    assert "foo\n" == capture.get()


def test_version_print_help_format_fallback(app, console):
    """If no explicit version_format is provided, we should fallback to help_format."""
    app.help_format = "rich"
    app.version = "[red]foo[/red]"

    with console.capture() as capture:
        app.version_print(console)

    assert "foo\n" == capture.get()


def test_version_print_help_format_override(app, console):
    """If version_format is provided, help_format should not be used for version."""
    app.help_format = "plain"
    app.version_format = "rich"
    app.version = "[red]foo[/red]"

    with console.capture() as capture:
        app.version_print(console)

    assert "foo\n" == capture.get()


def test_version_print_custom_async_callable(app, console):
    """Test that async callables work for version via command-line."""

    async def my_async_version():
        return "**async-foo**"

    app.version = my_async_version

    # Test via command-line invocation (uses _run_maybe_async_command)
    with console.capture() as capture:
        app(["--version"], console=console)

    assert "async-foo\n" == capture.get()


def test_version_print_async_in_async_context(app, console):
    """Test that async version callables work when called from within an async context."""

    async def my_async_version():
        # Verify we're in an async context
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return "ERROR: Not in async context"
        return "**async-version-from-async-context**"

    app.version = my_async_version

    async def run_test():
        with console.capture() as capture:
            # This should use _version_print_async and not create a new event loop
            await app.run_async(["--version"], console=console)
        return capture.get()

    result = asyncio.run(run_test())
    assert "async-version-from-async-context\n" == result


def test_version_print_sync_callable_end_to_end(app, console):
    """Test that vanilla sync version callables works end-to-end."""

    def my_sync_version():
        return "**sync-foo**"

    app.version = my_sync_version

    with console.capture() as capture:
        app(["--version"], console=console)

    assert "sync-foo\n" == capture.get()


def test_help_and_version_flags_together(app, console):
    """Test that help flag takes priority when both --help and --version are provided.

    Regression test for bug where having both flags caused NameError on Console forward reference.
    """

    @app.command
    def files(
        input_file: Path,
        output_file: Path | None = None,
    ):
        """Work with files."""
        pass

    with console.capture() as capture:
        app(["files", "-h", "--version"], console=console)

    output = capture.get()
    assert "Work with files" in output
    assert "INPUT-FILE" in output


def test_version_and_help_flags_together(console):
    """Test that help flag takes priority when --version --help are provided (version first).

    Regression test for issue #645 where having multiple --version/--help flags caused
    NameError: name 'Console' is not defined.
    """
    import pytest

    from cyclopts import App

    # Create app without result_action override to reproduce the issue
    app = App(name="myapp", version="1.0.0")

    @app.command
    def files(
        input_file: Path,
        output_file: Path | None = None,
    ):
        """Work with files."""
        pass

    # Test with multiple help/version flags - should show help and exit cleanly
    # The issue occurs when more than one help/version flag is present
    with console.capture() as capture:
        with pytest.raises(SystemExit) as exc_info:
            app(["files", "--version", "--help", "--help"], console=console)
        assert exc_info.value.code == 0

    output = capture.get()
    assert "Work with files" in output
    assert "INPUT-FILE" in output

    # Test with different combinations
    with console.capture() as capture:
        with pytest.raises(SystemExit) as exc_info:
            app(["files", "--help", "--version", "--version"], console=console)
        assert exc_info.value.code == 0

    output = capture.get()
    assert "Work with files" in output
    assert "INPUT-FILE" in output


def test_subcommand_version(console):
    """Test that subcommands display their own version, not the parent's version.

    Regression test for issue #627 where subcommand --version showed parent version.
    """
    from cyclopts import App

    # Root app with no version (defaults to 0.0.0)
    root_app = App(version_flags=[], result_action="return_value")

    # Subcommand with explicit version
    subcommand = App(
        name="subcommand",
        version="1.2.3",
        version_flags=["--version"],
    )
    root_app.command(subcommand)

    @subcommand.default
    def subcommand_default():
        """Subcommand default function."""
        return "executed"

    # Test that subcommand --version shows subcommand's version, not root's
    with console.capture() as capture:
        root_app(["subcommand", "--version"], console=console)

    assert "1.2.3\n" == capture.get()


def test_subcommand_version_with_meta_app(console):
    """Test that subcommand version works correctly with meta apps.

    Regression test for issue #627 with meta app wrapper.
    """
    from typing import Annotated

    from cyclopts import App, Parameter

    # Root app with no version
    root_app = App(version_flags=[], result_action="return_value")

    # Subcommand with explicit version
    subcommand = App(
        name="subcommand",
        version="1.2.3",
        version_flags=["-v", "--version"],
    )
    root_app.command(subcommand)

    @subcommand.default
    def subcommand_default():
        """Subcommand default function."""
        return "executed"

    @root_app.meta.default
    def meta(
        *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
        verbose: Annotated[bool, Parameter(alias="-V")] = False,
    ):
        return root_app(tokens)

    # Test that subcommand --version shows subcommand's version even with meta app
    with console.capture() as capture:
        root_app.meta(["subcommand", "--version"], console=console)

    assert "1.2.3\n" == capture.get()

    # Also test with meta flag present
    with console.capture() as capture:
        root_app.meta(["-V", "subcommand", "-v"], console=console)

    assert "1.2.3\n" == capture.get()


def test_subcommand_inherits_parent_version(console):
    """Test that subcommand inherits parent's version when not explicitly set.

    When a subcommand doesn't have an explicit version, it should inherit
    the parent's version if the parent has one set.
    """
    from cyclopts import App

    # Root app with explicit version
    root_app = App(version="2.0.0", result_action="return_value")

    # Subcommand without explicit version - should inherit from parent
    subcommand = App(name="subcommand")
    root_app.command(subcommand)

    @subcommand.default
    def subcommand_default():
        """Subcommand default function."""
        return "executed"

    # Test that subcommand --version shows parent's version
    with console.capture() as capture:
        root_app(["subcommand", "--version"], console=console)

    assert "2.0.0\n" == capture.get()


def test_subcommand_explicit_version_overrides_parent(console):
    """Test that subcommand's explicit version overrides parent's version."""
    from cyclopts import App

    # Root app with version 2.0.0
    root_app = App(version="2.0.0", result_action="return_value")

    # Subcommand with explicit different version - should NOT inherit
    subcommand = App(name="subcommand", version="3.0.0")
    root_app.command(subcommand)

    @subcommand.default
    def subcommand_default():
        """Subcommand default function."""
        return "executed"

    # Test that subcommand --version shows its own version, not parent's
    with console.capture() as capture:
        root_app(["subcommand", "--version"], console=console)

    assert "3.0.0\n" == capture.get()


def lazy_command():
    raise NotImplementedError


@pytest.mark.parametrize("tokens", ["--version", "func --version", "lazy --version", "sub leaf --version"])
def test_command_version_derived_from_instantiating_module(monkeypatch, console, tokens):
    """Commands without an explicit version report the version of the package that defined the app."""
    monkeypatch.setattr(sys.modules[__name__], "__version__", "1.2.3", raising=False)

    app = App(result_action="return_value")
    sub = App(name="sub")
    app.command(sub)
    app.command(f"{__name__}:lazy_command", name="lazy")

    @app.command
    def func():
        raise NotImplementedError

    @sub.command
    def leaf():
        raise NotImplementedError

    with console.capture() as capture:
        app(tokens, console=console)

    assert capture.get() == "1.2.3\n"


def test_meta_version_print_derived_from_instantiating_module(monkeypatch, console):
    monkeypatch.setattr(sys.modules[__name__], "__version__", "1.2.3", raising=False)

    with console.capture() as capture:
        App().meta.version_print(console)

    assert capture.get() == "1.2.3\n"


def test_function_command_inherits_parent_version(console):
    """Test that function commands inherit parent's version."""
    from cyclopts import App

    root_app = App(version="4.0.0", result_action="return_value")

    @root_app.command
    def my_command():
        """A command function."""
        return "executed"

    # Test that function command --version shows parent's version
    with console.capture() as capture:
        root_app(["my-command", "--version"], console=console)

    assert "4.0.0\n" == capture.get()


def test_subcommand_version_parameter_overrides_auto_version():
    """A user-defined ``version`` parameter on a subcommand takes precedence
    over the auto-registered ``--version`` flag (reported by octo-yart on PR #776).
    """
    from cyclopts import App

    app = App(name="myapp", version="1.0.0", result_action="return_value")

    @app.command
    def sub(version: bool = False):
        return version

    result = app(["sub", "--version"])
    assert result is True

    result = app(["sub"])
    assert result is False


def test_parent_version_still_works_when_subcommand_overrides(console):
    """The override only affects the subcommand; the parent ``--version`` still
    triggers the auto-registered handler.
    """
    from cyclopts import App

    app = App(name="myapp", version="1.0.0", result_action="return_value")

    @app.command
    def sub(version: bool = False):
        return version

    with console.capture() as capture:
        app(["--version"], console=console)

    assert "1.0.0\n" == capture.get()


def test_subcommand_help_parameter_overrides_auto_help():
    """A user-defined ``help`` parameter on a subcommand takes precedence over
    the auto-registered ``--help`` flag.
    """
    from cyclopts import App

    app = App(name="myapp", result_action="return_value")

    @app.command
    def sub(help: bool = False):
        return help

    result = app(["sub", "--help"])
    assert result is True


def test_subcommand_version_parameter_non_bool():
    """Override works for non-bool parameter types as well."""
    from cyclopts import App

    app = App(name="myapp", version="1.0.0", result_action="return_value")

    @app.command
    def sub(version: str = "default"):
        return version

    result = app(["sub", "--version", "custom"])
    assert result == "custom"


def test_subcommand_repeated_version_flag_restores_all():
    """When the user provides ``--version`` more than once and the command
    shadows it, every occurrence is restored. The second occurrence triggers
    cyclopts' normal repeat-argument detection rather than silently routing
    to auto-version.
    """
    from cyclopts import App
    from cyclopts.exceptions import RepeatArgumentError

    app = App(name="myapp", version="1.0.0", result_action="return_value")

    @app.command
    def sub(version: bool = False):
        return version

    with pytest.raises(RepeatArgumentError):
        app(["sub", "--version", "--version"], exit_on_error=False)


def test_var_keyword_command_keeps_help_and_version(capsys):
    """A command taking ``**kwargs`` must not be treated as shadowing the
    help/version flags (a VAR_KEYWORD catch-all matches ANY keyword).
    """
    from cyclopts import App

    app = App(name="myapp", version="9.9.9", result_action="return_value")

    @app.command
    def cmd(**kwargs: str):
        return kwargs

    app(["cmd", "--help"], exit_on_error=False)
    assert "Usage" in capsys.readouterr().out

    app(["cmd", "--version"], exit_on_error=False)
    assert "9.9.9" in capsys.readouterr().out


def test_meta_driven_subcommand_version_shadowing():
    """A subcommand's own ``version`` parameter must win over the auto handler
    when the app is driven through its meta.
    """
    from typing import Annotated

    from cyclopts import App, Parameter

    app = App(name="myapp", version="9.9.9", result_action="return_value")
    captured: dict[str, object] = {}

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)]):
        return app(tokens)

    @app.command
    def cmd(*, version: bool = False):
        captured["version"] = version

    app.meta(["cmd", "--version"], exit_on_error=False)
    assert captured == {"version": True}


def test_strict_mode_shadowed_version_on_plain_app():
    """``parse_mode='strict'`` must not strand a shadowed ``--version`` token in
    the (pseudo-command driven) hierarchical path.
    """
    from cyclopts import App

    app = App(name="myapp", parse_mode="strict", version="9.9.9", result_action="return_value")

    @app.default
    def main(version: bool = False):
        return version

    assert app(["--version"], exit_on_error=False) is True


def test_shadowed_version_with_help_flag_shows_help(console):
    """``sub --version --help`` where ``sub`` shadows ``--version``: help wins,
    and the leftover shadowed token must not be re-parsed by ``help_print`` as
    the version pseudo-command (formerly crashed with ``NameError``).
    """
    from cyclopts import App

    app = App(name="myapp", version="1.0.0", result_action="return_value")

    @app.command
    def sub(version: bool = False):
        return version

    with console.capture() as capture:
        app(["sub", "--version", "--help"], console=console)

    assert "Usage: myapp sub" in capture.get()


def test_version_flag_after_end_of_options_delimiter_is_positional():
    """``--version`` after ``--`` is positional data, not a version request."""
    from cyclopts import App

    app = App(name="myapp", version="1.0.0", result_action="return_value")

    @app.default
    def main(*args: str):
        return args

    assert app(["--", "--version"], exit_on_error=False) == ("--version",)


def test_version_flag_before_end_of_options_delimiter_still_intercepts(console):
    from cyclopts import App

    app = App(name="myapp", version="1.0.0", result_action="return_value")

    @app.default
    def main(*args: str):
        return args

    with console.capture() as capture:
        app(["--version", "--", "x"], console=console)

    assert "1.0.0\n" == capture.get()
