from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
from pathlib import Path
from textwrap import dedent
from typing import Annotated

import pytest

from cyclopts import (
    App,
    Argument,
    ArgumentOrderError,
    CoercionError,
    MissingArgumentError,
    MixedArgumentError,
    Parameter,
    Token,
    UnknownCommandError,
    ValidationError,
)
from cyclopts.types import PositiveInt


def positive_validator(type_, value):
    if value <= 0:
        # Seeing if we can translate a ValueError into a ValidationError as helpfully as possible.
        raise ValueError("Value must be positive.")


def multi_positive_validator(type_, values):
    for value in values:
        if value <= 0:
            raise ValueError("Value must be positive.")


def test_exceptions_missing_argument_single(app, console):
    @app.command
    def foo(bar: int):
        pass

    with console.capture() as capture, pytest.raises(MissingArgumentError):
        app("foo", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Command "foo" parameter --bar requires an argument.                │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_missing_argument_flag(app, console):
    @app.command
    def foo(bar: bool):
        pass

    with console.capture() as capture, pytest.raises(MissingArgumentError):
        app("foo", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Command "foo" parameter --bar flag required.                       │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_missing_argument_with_short_flag(app, console):
    """Error message should reference the flag actually used, not the canonical name."""

    @app.command
    def foo(option: Annotated[int, Parameter(alias="-o")]):
        pass

    with console.capture() as capture, pytest.raises(MissingArgumentError):
        # Use just -o without a value (GNU-style -o1 now works)
        app("foo -o", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Command "foo" parameter -o requires an argument.                   │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_validation_error_cli_single_positional(app, console):
    argument = Argument(
        hint=int,
        parameter=Parameter(name=("--bar",), validator=positive_validator),
        tokens=[
            Token(keyword=None, value="-2", source="cli"),
        ],
    )
    with pytest.raises(ValidationError) as e:
        argument.convert_and_validate()

    expected = dedent(
        """
        ValidationError
        Invalid value "-2" for BAR. Value must be positive.
        """
    ).strip()
    assert str(e.value) == expected


def test_exceptions_validation_error_cli_single_keyword(app, console):
    argument = Argument(
        hint=int,
        parameter=Parameter(name=("--bar",), validator=positive_validator),
        tokens=[
            Token(keyword="--bar", value="-2", source="cli"),
        ],
    )
    with pytest.raises(ValidationError) as e:
        argument.convert_and_validate()

    expected = dedent(
        """
        ValidationError
        Invalid value "-2" for --bar. Value must be positive.
        """
    ).strip()
    assert str(e.value) == expected


def test_exceptions_validation_error_class(app, console):
    """Double checks that error message is appropriately handled for class validators.

    https://github.com/BrianPugh/cyclopts/issues/432
    """

    def v(type_, value):
        raise ValueError("My custom message.")

    @Parameter(validator=v)
    @dataclass
    class Movie:
        title: str
        year: int

    @app.command
    def add(movie: Movie):
        pass

    with pytest.raises(ValidationError) as e:
        app("add foo 2020", exit_on_error=False)

    expected = """My custom message."""
    assert str(e.value) == expected


def test_exceptions_validation_error_non_cli_single_keyword(app, console):
    argument = Argument(
        hint=int,
        parameter=Parameter(name=("--bar",), validator=positive_validator),
        tokens=[
            Token(value="-2", source="test"),
        ],
    )
    with pytest.raises(ValidationError) as e:
        argument.convert_and_validate()

    expected = dedent(
        """
        ValidationError
        Invalid value "-2" for BAR provided by test. Value must be positive.
        """
    ).strip()
    assert str(e.value) == expected


def test_exceptions_validation_error_cli_multi_positional(app, console):
    argument = Argument(
        hint=tuple[int, int],
        parameter=Parameter(name=("--bar",), validator=multi_positive_validator),
        tokens=[
            Token(keyword=None, value="100", source="cli"),
            Token(keyword=None, value="-2", source="cli"),
        ],
    )
    with pytest.raises(ValidationError) as e:
        argument.convert_and_validate()

    expected = dedent(
        """
        ValidationError
        Invalid value "(100, -2)" for BAR. Value must be positive.
        """
    ).strip()
    assert str(e.value) == expected


def test_exceptions_validation_error_cli_multi_keyword(app, console):
    argument = Argument(
        hint=tuple[int, int],
        parameter=Parameter(name=("--bar",), validator=multi_positive_validator),
        tokens=[
            Token(keyword="--bar", value="100", source="cli"),
            Token(keyword="--bar", value="-2", source="cli"),
        ],
    )
    with pytest.raises(ValidationError) as e:
        argument.convert_and_validate()

    expected = dedent(
        """
        ValidationError
        Invalid value "(100, -2)" for --bar. Value must be positive.
        """
    ).strip()
    assert str(e.value) == expected


def test_exceptions_coercion_error_from_positional_cli(app, console):
    @app.command
    def foo(bar: int):
        pass

    with console.capture() as capture, pytest.raises(CoercionError):
        app("foo fizz", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Invalid value for BAR: unable to convert "fizz" into int.          │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_coercion_error_from_keyword_cli(app, console):
    @app.command
    def foo(bar: Annotated[int, Parameter(name=("--bar", "-b"))]):
        pass

    with console.capture() as capture, pytest.raises(CoercionError):
        app("foo -b fizz", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Invalid value for -b: unable to convert "fizz" into int.           │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_coercion_error_verbose(app, console):
    @app.command
    def foo(bar: int):
        pass

    with console.capture() as capture, pytest.raises(CoercionError):
        app("foo fizz", error_console=console, exit_on_error=False, verbose=True)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ CoercionError                                                      │
        """
    )
    assert actual.startswith(expected)

    expected = dedent(
        """\
        │     foo(bar: int)                                                  │
        │ Root Input Tokens: ['foo', 'fizz']                                 │
        │ Invalid value for BAR: unable to convert "fizz" into int.          │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual.endswith(expected)


def test_exceptions_mixed_argument_error(app, console):
    @app.default
    def foo(bar: int | dict):
        pass

    with console.capture() as capture, pytest.raises(MixedArgumentError):
        app("--bar 5 --bar.baz fizz", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Cannot supply keyword & non-keyword arguments to --bar.            │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )
    assert actual == expected


def test_exceptions_unknown_command(app, console):
    @app.command
    def foo(bar: int):
        pass

    with console.capture() as capture, pytest.raises(UnknownCommandError):
        app("bar fizz", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Unknown command "bar". Available commands: foo.                    │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_argument_order_error_singular(app, console):
    @app.command
    def foo(a, b, c):
        pass

    with console.capture() as capture, pytest.raises(ArgumentOrderError):
        app("foo --b=5 1 2", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Cannot specify token "2" positionally for parameter c due to       │
        │ previously specified keyword --b. --b must either be passed        │
        │ positionally, or "2" must be passed as a keyword to --c.           │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


@pytest.mark.parametrize(
    "cmd",
    [
        ["--server", "localhost", "80", "x"],
        ["--server", '{"host": "localhost", "port": 80}', "x"],
    ],
)
def test_exceptions_argument_order_error_dataclass(app, console, cmd):
    """The fields of a class supplied with ``--server`` have no tokens of their own."""

    @dataclass
    class Server:
        host: str
        port: int

    @app.default
    def default(server: Server, name: str):
        pass

    with console.capture() as capture, pytest.raises(ArgumentOrderError):
        app(cmd, error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Cannot specify token "x" positionally for parameter name due to    │
        │ previously specified keyword --server. --server must either be     │
        │ passed positionally, or "x" must be passed as a keyword to --name. │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_argument_order_error_plural(app, console):
    @app.command
    def foo(a, b, c):
        pass

    with console.capture() as capture, pytest.raises(ArgumentOrderError):
        app("foo --a=1 --b=5 3", error_console=console, exit_on_error=False)

    actual = capture.get()

    expected = dedent(
        """\
        ╭─ Error ────────────────────────────────────────────────────────────╮
        │ Cannot specify token "3" positionally for parameter c due to       │
        │ previously specified keywords ['--a', '--b']. ['--a', '--b'] must  │
        │ either be passed positionally, or "3" must be passed as a keyword  │
        │ to --c.                                                            │
        ╰────────────────────────────────────────────────────────────────────╯
        """
    )

    assert actual == expected


def test_exceptions_combined_short_option_error(app, console):
    """With GNU-style support, -bo is now valid: -b with value 'o'.

    The CombinedShortOptionError for mixing value-taking options is no longer possible
    because the first value-taking option consumes the rest of the string as its value.
    This test now verifies that GNU-style combinations work correctly.
    """

    @app.command
    def foo(
        *,
        bar: Annotated[str, Parameter(name=("--bar", "-b"))],
    ):
        pass

    # -bo is now valid GNU-style: -b with value "o"
    _, bound, _ = app.parse_args("foo -bo", exit_on_error=False)
    assert bound.arguments["bar"] == "o"


def test_unknown_option_starting_with_h():
    """Test that --h (not --help) is treated as an unknown option, not a NameError.

    Previously, passing --h would trigger a NameError about Console not being defined,
    because it would try to inspect the help_print method's signature which had a
    forward reference to Console that wasn't available at runtime.

    From issue #697.
    """
    app = App(exit_on_error=False)

    @app.default
    def foo(loops: int):
        for i in range(loops):
            print(f"Looping! {i}")

    # Should raise an error about unknown option, not NameError about Console
    with pytest.raises(Exception) as exc_info:
        app.parse_args(["--h"])

    # Make sure it's not a NameError about Console
    assert not (isinstance(exc_info.value, NameError) and "Console" in str(exc_info.value))

    # It should be an unknown option error
    assert "Unknown option" in str(exc_info.value) or "unknown" in str(exc_info.value).lower()


class _Level(Enum):
    VERY_LOW = 1


@pytest.mark.parametrize(
    "type_, tokens, expected",
    [
        (_Level, "very-low", "very-low"),
        (list[_Level], "very-low", "[very-low]"),
        (list[Path], "foo", "[foo]"),
        (timedelta, "90m", "1h30m"),
    ],
)
def test_validation_error_formats_value(app, type_, tokens, expected):
    def validator(type_, value):
        raise ValueError("Bad.")

    @app.default
    def main(*, foo: Annotated[type_, Parameter(validator=validator)]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(ValidationError) as e:
        app(["--foo", tokens], exit_on_error=False, print_error=False)

    assert str(e.value) == f'Invalid value "{expected}" for --foo. Bad.'


@pytest.mark.parametrize(
    "type_, tokens, expected",
    [
        (dict[str, PositiveInt], "--foo.a 1 --foo.b -2", 'Invalid value "-2" for --foo.b.'),
        (dict[str, dict[str, PositiveInt]], "--foo.a.x 1 --foo.b.y -2", 'Invalid value "-2" for --foo.b.y.'),
        (dict[str, list[PositiveInt]], "--foo.a 1 --foo.b 2 --foo.b -2", 'Invalid value "-2" for --foo.b.'),
    ],
)
def test_validation_error_names_dict_key(app, type_, tokens, expected):
    """The error names the key of the bad value, not the first key."""

    @app.default
    def main(*, foo: type_):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(ValidationError) as e:
        app(tokens, exit_on_error=False, print_error=False)

    assert str(e.value) == f"{expected} Must be > 0."


@pytest.mark.parametrize("type_", [PositiveInt, list[PositiveInt]])
def test_validation_error_names_kwargs_key(app, type_):
    @app.default
    def main(**kwargs: type_):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(ValidationError) as e:
        app("--a 1 --b -2", exit_on_error=False, print_error=False)

    assert str(e.value) == 'Invalid value "-2" for --b. Must be > 0.'


def test_validation_error_shows_invalid_args_value(app):
    @app.default
    def main(*args: PositiveInt):
        pass

    with pytest.raises(ValidationError) as e:
        app("1 2 -- -3", exit_on_error=False, print_error=False)

    assert str(e.value) == 'Invalid value "-3" for ARGS. Must be > 0.'


@pytest.mark.parametrize(
    "container, tokens, expected",
    [
        (list, ["--foo", '{"age": 1}', "--foo", '{"age": -2}'], "[foo][age]"),
        (dict, ["--foo.a", '{"age": 1}', "--foo.b", '{"age": -2}'], "[foo.b][age]"),
    ],
)
def test_validation_error_names_nested_class_field(app, container, tokens, expected):
    """An error inside a contained class names the class's own field."""

    @dataclass
    class User:
        age: PositiveInt

    @app.default
    def main(*, foo: list[User] if container is list else dict[str, User]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(ValidationError) as e:
        app(tokens, exit_on_error=False, print_error=False)

    assert str(e.value) == f'Invalid value "-2" for {expected}. Must be > 0.'
