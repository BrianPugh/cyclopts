from datetime import timedelta, timezone
from enum import Enum
from fractions import Fraction
from functools import partial
from typing import Annotated, Any

import pytest

from cyclopts import App, Parameter
from cyclopts.exceptions import (
    ArgumentOrderError,
    CoercionError,
    MissingArgumentError,
    RepeatArgumentError,
    UnknownCommandError,
    UnknownOptionError,
    UnusedCliTokensError,
)
from cyclopts.group import Group


def test_parse_known_args(app):
    @app.command
    def foo(a: int, b: int):
        pass

    command, _, unused_tokens, ignored = app.parse_known_args("foo 1 2 --bar 100")
    assert ignored == {}
    assert command == foo
    assert unused_tokens == ["--bar", "100"]


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1 2 3",
        "foo 1 2 --c=3",
        "foo --a 1 --b 2 --c 3",
        "foo --c 3 --b=2 --a 1",
    ],
)
def test_basic_1(app, cmd_str, assert_parse_args):
    @app.command
    def foo(a: int, b: int, c: int):
        pass

    assert_parse_args(foo, cmd_str, 1, 2, 3)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1 2 3 --d 10 --some-flag",
        "foo --some-flag 1 --b=2 --c 3 --d 10",
        "foo 1 2 --some-flag 3 --d 10",
    ],
)
def test_basic_2(app, cmd_str, assert_parse_args):
    @app.command
    def foo(a: int, b: int, c: int, d: int = 5, *, some_flag: bool = False):
        pass

    assert_parse_args(foo, cmd_str, 1, 2, 3, d=10, some_flag=True)


def test_enum_with_init_is_a_choice_set(app, assert_parse_args):
    """An Enum defining ``__init__`` must still be treated as a set of choices.

    https://github.com/BrianPugh/cyclopts/issues/876
    """

    class Choice(Enum):
        A = 0
        B = 2

        def __init__(self, value: int) -> None: ...

    @app.default
    def default(choice: Choice):
        pass

    assert_parse_args(default, "a", Choice.A)


def test_functools_partial_default(app, assert_parse_args):
    def foo(a: int, b: int, c: int):
        pass

    foo_partial = partial(foo, c=3)
    app.default(foo_partial)

    assert_parse_args(foo_partial, "1 2", a=1, b=2)


def test_functools_partial_command(app, assert_parse_args):
    def foo(a: int, b: int, c: int):
        pass

    foo_partial = partial(foo, c=3)
    app.command(foo_partial)

    assert_parse_args(foo_partial, "foo 1 2", a=1, b=2)


def test_basic_allow_hyphen_or_underscore(app, assert_parse_args):
    @app.default
    def default(foo_bar):
        pass

    assert_parse_args(default, "--foo-bar=bazz", "bazz")
    assert_parse_args(default, "--foo_bar=bazz", "bazz")


def test_out_of_order_mixed_positional_or_keyword(app, assert_parse_args):
    @app.command
    def foo(a, b, c):
        pass

    with pytest.raises(ArgumentOrderError):
        app.parse_args("foo --b=5 1 2", print_error=False, exit_on_error=False)


def test_out_of_order_mixed_positional_or_keyword_with_delimiter(app, assert_parse_args):
    # The ``--`` end-of-options delimiter only forces the following tokens to be
    # positional; it must not change the diagnosis. So ``foo --b=5 -- 1 2`` must
    # raise the same ArgumentOrderError as ``foo --b=5 1 2``, not leak ``--`` into
    # an "Unknown option: --" error.
    @app.command
    def foo(a, b, c):
        pass

    with pytest.raises(ArgumentOrderError):
        app.parse_args("foo --b=5 -- 1 2", print_error=False, exit_on_error=False)


def test_out_of_order_mixed_positional_or_keyword_with_bare_delimiter(app, assert_parse_args):
    # A trailing bare ``--`` supplies no positional tokens, so ``foo --a=5 --``
    # must behave like ``foo --a=5``: a MissingArgumentError for the next unfilled
    # parameter — never an internal error like IndexError.
    @app.command
    def foo(a, b, c):
        pass

    with pytest.raises(MissingArgumentError):
        app.parse_args("foo --a=5 --", print_error=False, exit_on_error=False)


def test_command_rename(app, assert_parse_args):
    @app.command(name="bar")
    def foo():
        pass

    assert_parse_args(foo, "bar")


def test_command_delete(app, assert_parse_args):
    @app.command
    def foo():
        pass

    del app["foo"]

    with pytest.raises(UnknownCommandError):
        assert_parse_args(foo, "foo")


def test_command_multiple_alias(app, assert_parse_args):
    @app.command(name=["bar", "baz"])
    def foo():
        pass

    assert_parse_args(foo, "bar")
    assert_parse_args(foo, "baz")


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo --age 10",
        "foo --duration 10",
        "foo -a 10",
    ],
)
def test_multiple_names(app, cmd_str, assert_parse_args):
    @app.command
    def foo(age: Annotated[int, Parameter(name=["--age", "--duration", "-a"])]):
        pass

    assert_parse_args(foo, cmd_str, age=10)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo --age 10",
        "foo --duration 10",
        "foo -a 10",
    ],
)
def test_alias(app, cmd_str, assert_parse_args):
    @app.command
    def foo(age: Annotated[int, Parameter(alias=["--duration", "-a"])]):
        pass

    assert_parse_args(foo, cmd_str, age=10)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo --age 10",
        "foo --duration 10",
        "foo -a 10",
    ],
)
def test_name_and_alias(app, cmd_str, assert_parse_args):
    """Weird use-case, but should be handled."""

    @app.command
    def foo(age: Annotated[int, Parameter(name="--age", alias=["--duration", "-a"])]):
        pass

    assert_parse_args(foo, cmd_str, age=10)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "--job-name foo",
        "-j foo",
    ],
)
def test_short_name_j(app, cmd_str, assert_parse_args):
    """
    "-j" previously didn't work as a short-name because it's a valid complex value.

    https://github.com/BrianPugh/cyclopts/issues/328
    """

    @app.default
    def main(
        *,
        job_name: Annotated[str, Parameter(name=["--job-name", "-j"], negative=False)],
    ):
        pass

    assert_parse_args(main, cmd_str, job_name="foo")


def test_short_flag_combining(app, assert_parse_args):
    @app.default
    def main(
        foo: Annotated[bool, Parameter(name=("--foo", "-f"))] = False,
        bar: Annotated[bool, Parameter(name=("--bar", "-b"))] = False,
        my_list: Annotated[list | None, Parameter(negative=("--empty-my-list", "-e"))] = None,
    ):
        pass

    # Note: ``my_list`` is explicitly getting an empty list.
    assert_parse_args(main, "-bfe", foo=True, bar=True, my_list=[])


def test_short_flag_combining_unknown_flag(app, assert_parse_args):
    @app.default
    def main(
        foo: Annotated[bool, Parameter(name=("--foo", "-f"))] = False,
        bar: Annotated[bool, Parameter(name=("--bar", "-b"))] = False,
    ):
        pass

    with pytest.raises(UnknownOptionError):
        # The flag "-e" is unknown
        app("-be", exit_on_error=False)


def test_short_flag_combining_with_short_option(app, assert_parse_args):
    @app.default
    def main(
        *,
        foo: Annotated[bool, Parameter(name=("--foo", "-f"))] = False,
        bar: Annotated[str, Parameter(name=("--bar", "-b"))],
    ):
        pass

    # With GNU-style support, -fb is now valid: -f (flag) + -b (needs value from next token)
    # Since no next token exists, should raise MissingArgumentError
    with pytest.raises(MissingArgumentError):
        app("-fb", exit_on_error=False)

    # But -fb with a value should work
    assert_parse_args(main, "-fb value", foo=True, bar="value")


def test_short_integer_flag(app, assert_parse_args):
    @app.default
    def main(
        foo: Annotated[int, Parameter(name=("--foo", "-f"))],
        *,
        bar: Annotated[bool, Parameter(name=("--bar", "-1"))],
    ):
        pass

    assert_parse_args(main, "-1 -2", -2, bar=True)


@pytest.mark.parametrize(
    "cmd_str,expected",
    [
        ("-9", -9),
        ("-10", -10),  # Multi-digit negatives should NOT be treated as combined short flags
        ("-100", -100),
        ("-3.14", -3.14),
        ("-1e5", -1e5),
        ("-1.5e-3", -1.5e-3),
    ],
)
def test_negative_number_not_combined_short_flags(app, cmd_str, expected, assert_parse_args):
    """Negative numbers should be parsed as values, not as combined short flags.

    Regression test for issue where -10 was incorrectly interpreted as combined
    short flags -1 and -0, while -9 worked because len("-9") == 2 doesn't trigger
    combined flag parsing (which requires len > 2).
    """

    @app.default
    def main(value: float):
        pass

    assert_parse_args(main, cmd_str, expected)


@pytest.mark.parametrize("cmd_str", ["-0xFF", "-0o17", "-0b101"])
def test_negative_base_prefixed_number_positional(app, cmd_str, assert_parse_args):
    """Negative base-prefixed numbers should be parsed as values, not as options.

    ``-255`` was already accepted positionally, but ``-0xFF`` was treated as an
    unknown option because the negative-number detection couldn't parse base prefixes.
    """

    @app.default
    def main(value: str):
        pass

    assert_parse_args(main, cmd_str, cmd_str)


@pytest.mark.parametrize(
    "hint, cmd_str, expected",
    [
        (timedelta, "-1h30m", timedelta(hours=-1, minutes=-30)),
        (timedelta, "-1.5d", timedelta(days=-1.5)),
        (timedelta | None, "-30m", timedelta(minutes=-30)),
        (tuple[int, timedelta], "-3 -1h", (-3, timedelta(hours=-1))),
    ],
)
def test_negative_timedelta_value(app, assert_parse_args, hint, cmd_str, expected):
    """Negative durations are values for a parameter that accepts a timedelta."""

    @app.command
    def positional(value: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    @app.command
    def keyword(*, value: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(positional, f"positional {cmd_str}", expected)
    assert_parse_args(keyword, f"keyword --value {cmd_str}", value=expected)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("-05:30:00", timezone(-timedelta(hours=5, minutes=30))),
        ('"-05:30:00 "', timezone(-timedelta(hours=5, minutes=30))),
        ("-02:00:30.5", timezone(-timedelta(hours=2, seconds=30, milliseconds=500))),
    ],
)
def test_negative_timezone_offset(app, assert_parse_args, value, expected):
    @app.default
    def main(zone: timezone):
        pass

    assert_parse_args(main, value, expected)
    assert_parse_args(main, f"--zone {value}", expected)


def test_negative_timedelta_value_after_keyword(app, assert_parse_args):
    @app.default
    def main(*values: timedelta, offset: timedelta = timedelta(), limit: list[timedelta] | None = None):
        pass

    assert_parse_args(
        main,
        "--offset -30m --limit -1h --limit -2h -1h30m 2h -1w",
        timedelta(hours=-1, minutes=-30),
        timedelta(hours=2),
        timedelta(weeks=-1),
        offset=timedelta(minutes=-30),
        limit=[timedelta(hours=-1), timedelta(hours=-2)],
    )


@pytest.mark.parametrize("cmd_str", ["-1000000000d", "--offset -1000000000d"])
def test_negative_timedelta_out_of_range(app, cmd_str):
    @app.default
    def main(value: timedelta = timedelta(), *, offset: timedelta = timedelta()):
        pass

    with pytest.raises(CoercionError):
        app.parse_args(cmd_str, print_error=False, exit_on_error=False)


@pytest.mark.parametrize("hint", [str, int, list[str]])
def test_negative_duration_is_option_for_non_timedelta_keyword(app, hint):
    """A duration-shaped token is only a value where a timedelta is accepted."""

    @app.default
    def main(*, name: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(MissingArgumentError):
        app.parse_args("--name -5m", print_error=False, exit_on_error=False)


def test_negative_duration_is_option_for_non_timedelta_positional(app):
    @app.default
    def main(n: int = 0, *args: str):
        pass

    with pytest.raises(UnknownOptionError):
        app.parse_args("-5m", print_error=False, exit_on_error=False)
    with pytest.raises(UnknownOptionError):
        app.parse_args("1 -2d", print_error=False, exit_on_error=False)


@pytest.mark.parametrize("hint", [str, timedelta])
def test_duration_shaped_combined_short_flags(app, assert_parse_args, hint):
    """Digit-named short flags still combine with unit-letter flags (``-1d``), even next to a timedelta."""

    @app.default
    def main(
        value: hint | None = None,  # pyright: ignore[reportInvalidTypeForm]
        *,
        one: Annotated[bool, Parameter(name="-1")] = False,
        d: Annotated[bool, Parameter(name="-d")] = False,
        m: Annotated[int, Parameter(name="-m")] = 0,
    ):
        pass

    assert_parse_args(main, "-1d", one=True, d=True)
    assert_parse_args(main, "-1m 5", one=True, m=5)
    with pytest.raises(MissingArgumentError):
        app.parse_args("-1m", print_error=False, exit_on_error=False)


def test_duration_after_timedelta_option_is_value(app, assert_parse_args):
    """Like ``--n 5 -1`` for numbers, a value slot takes a duration even if it could be combined short flags."""

    @app.default
    def main(
        *,
        offsets: Annotated[list[timedelta], Parameter(consume_multiple=True)],
        one: Annotated[bool, Parameter(name="-1")] = False,
        d: Annotated[bool, Parameter(name="-d")] = False,
    ):
        pass

    assert_parse_args(main, "--offsets 2h -1d", offsets=[timedelta(hours=2), timedelta(days=-1)])


def test_duration_shaped_combined_short_flags_meta():
    app = App(result_action="return_value")

    @app.command
    def cmd(*, s: Annotated[bool, Parameter(name="-s")] = False):
        return s

    @app.meta.default
    def meta(
        *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
        one: Annotated[bool, Parameter(name="-1")] = False,
    ):
        return one, app(tokens)

    assert app.meta(["cmd", "-1s"], exit_on_error=False) == (True, True)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo --age 10",
        "foo --duration 10",
        "foo -a 10",
    ],
)
def test_multiple_names_no_hyphen(app, cmd_str, assert_parse_args):
    @app.command
    def foo(age: Annotated[int, Parameter(name=["age", "duration", "-a"])]):
        pass

    assert_parse_args(foo, cmd_str, age=10)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1",
        "foo --a=1",
        "foo --a 1",
    ],
)
@pytest.mark.parametrize("annotated", [False, True])
def test_optional_nonrequired_implicit_coercion(app, cmd_str, annotated, assert_parse_args):
    """
    For a union without an explicit coercion, the first non-None type annotation
    should be used. In this case, it's ``int``.
    """
    if annotated:

        @app.command
        def foo(a: Annotated[int | None, Parameter(help="help for a")] = None):
            pass

    else:

        @app.command
        def foo(a: int | None = None):
            pass

    assert_parse_args(foo, cmd_str, 1)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1",
        "foo --a=1",
        "foo --a 1",
    ],
)
@pytest.mark.parametrize("annotated", [False, True])
def test_optional_nonrequired_implicit_coercion_python310_syntax(app, cmd_str, annotated, assert_parse_args):
    """
    For a union without an explicit coercion, the first non-None type annotation
    should be used. In this case, it's ``int``.
    """
    if annotated:

        @app.command
        def foo(a: Annotated[int | None, Parameter(help="help for a")] = None):  # pyright: ignore
            pass

    else:

        @app.command
        def foo(a: int | None = None):  # pyright: ignore
            pass

    assert_parse_args(foo, cmd_str, 1)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "--foo val1 --foo val2",
    ],
)
def test_exception_repeat_argument(app, cmd_str):
    @app.default
    def default(foo: str):
        pass

    with pytest.raises(RepeatArgumentError):
        app.parse_args(cmd_str, print_error=False, exit_on_error=False)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "--foo val1 --foo val2",
    ],
)
def test_exception_repeat_argument_kwargs(app, cmd_str):
    @app.default
    def default(**kwargs: str):
        pass

    with pytest.raises(RepeatArgumentError):
        app.parse_args(cmd_str, print_error=False, exit_on_error=False)


@pytest.mark.parametrize("type_hint", [list[str], str])
def test_allow_repeating_false(app, type_hint):
    @app.default
    def default(foo: Annotated[type_hint, Parameter(allow_repeating=False)]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(RepeatArgumentError):
        app.parse_args("--foo a --foo b", print_error=False, exit_on_error=False)


def test_allow_repeating_false_consume_multiple(app, assert_parse_args):
    @app.default
    def default(foo: Annotated[list[str], Parameter(allow_repeating=False, consume_multiple=True)]):
        pass

    assert_parse_args(default, "--foo a b c", foo=["a", "b", "c"])


def test_allow_repeating_false_consume_multiple_repeated(app):
    @app.default
    def default(foo: Annotated[list[str], Parameter(allow_repeating=False, consume_multiple=True)]):
        pass

    with pytest.raises(RepeatArgumentError):
        app.parse_args("--foo a --foo b", print_error=False, exit_on_error=False)


@pytest.mark.parametrize(
    "consume_multiple,cmd_str,expected",
    [
        (False, "--foo a --foo b", ["a", "b"]),
        (True, "--foo a --foo b", ["a", "b"]),
        (True, "--foo a b --foo c d", ["a", "b", "c", "d"]),
    ],
)
def test_allow_repeating_true_list(app, assert_parse_args, consume_multiple, cmd_str, expected):
    @app.default
    def default(foo: Annotated[list[str], Parameter(allow_repeating=True, consume_multiple=consume_multiple)]):
        pass

    assert_parse_args(default, cmd_str, foo=expected)


@pytest.mark.parametrize(
    "cmd_str,expected",
    [
        ("--foo a --foo b", "b"),
        ("--foo a --foo b --foo c", "c"),
    ],
)
def test_allow_repeating_true_scalar(app, assert_parse_args, cmd_str, expected):
    @app.default
    def default(foo: Annotated[str, Parameter(allow_repeating=True)]):
        pass

    assert_parse_args(default, cmd_str, foo=expected)


def test_exception_unused_token(app):
    @app.default
    def default(foo: str):
        pass

    with pytest.raises(UnusedCliTokensError):
        app.parse_args("foo bar", print_error=False, exit_on_error=False)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1",
        "foo --a=1",
        "foo --a 1",
    ],
)
@pytest.mark.parametrize("annotated", [False, True])
def test_bind_no_hint_no_default(app, cmd_str, annotated, assert_parse_args):
    """Parameter with no type hint & no default should be treated as a ``str``."""
    if annotated:

        @app.command
        def foo(a: Annotated[Any, Parameter(help="help for a")]):  # pyright: ignore[reportRedeclaration]
            pass

    else:

        @app.command
        def foo(a):  # pyright: ignore[reportRedeclaration]
            pass

    assert_parse_args(foo, cmd_str, "1")


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1",
        "foo --a=1",
        "foo --a 1",
    ],
)
@pytest.mark.parametrize("annotated", [False, True])
def test_bind_no_hint_none_default(app, cmd_str, annotated, assert_parse_args):
    """Parameter with no type hint & ``None`` default should be treated as a ``str``."""
    if annotated:

        @app.command
        def foo(a: Annotated[Any, Parameter(help="help for a")] = None):  # pyright: ignore[reportRedeclaration]
            pass

    else:

        @app.command
        def foo(a=None):  # pyright: ignore[reportRedeclaration]
            pass

    assert_parse_args(foo, cmd_str, "1")


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1",
        "foo --a=1",
        "foo --a 1",
    ],
)
@pytest.mark.parametrize("annotated", [False, True])
def test_bind_no_hint_typed_default(app, cmd_str, annotated, assert_parse_args):
    """Parameter with no type hint & typed default should be treated as a ``type(default)``."""
    if annotated:

        @app.command
        def foo(a: Annotated[Any, Parameter(help="help for a")] = 5):  # pyright: ignore[reportRedeclaration]
            pass

    else:

        @app.command
        def foo(a=5):  # pyright: ignore[reportRedeclaration]
            pass

    assert_parse_args(foo, cmd_str, 1)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "foo 1",
        "foo --a=1",
        "foo --a 1",
    ],
)
@pytest.mark.parametrize("annotated", [False, True])
def test_bind_any_hint(app, cmd_str, annotated, assert_parse_args):
    """The ``Any`` type hint should be treated as a ``str``."""
    if annotated:

        @app.command
        def foo(a: Annotated[Any, Parameter(help="help for a")] = None):
            pass

    else:

        @app.command
        def foo(a: Any = None):
            pass

    assert_parse_args(foo, cmd_str, "1")


@pytest.mark.parametrize(
    "cmd_str",
    [
        "1",
        "0b1",
        "0x01",
        "1.0",
        "0.9",
    ],
)
def test_bind_int_advanced(app, cmd_str, assert_parse_args):
    @app.default
    def foo(a: int):
        pass

    assert_parse_args(foo, cmd_str, 1)


def test_bind_int_advanced_coercion_error(app):
    @app.default
    def foo(a: int):
        pass

    with pytest.raises(CoercionError):
        app.parse_args("foo", exit_on_error=False)


@pytest.mark.parametrize(
    "value",
    [
        "10000000000000001",
        "10000000000000011",
        "100000000000000111234",
    ],
)
def test_bind_large_int(app, assert_parse_args, value):
    """Test that large integers are parsed correctly without precision loss.

    Reproduces bug: https://github.com/BrianPugh/cyclopts/issues/581
    """

    @app.default
    def foo(a: int):
        pass

    assert_parse_args(foo, value, int(value))


def test_bind_override_app_groups(app):
    g_commands = Group("Custom Commands")
    g_arguments = Group("Custom Arguments")
    g_parameters = Group("Custom Parameters")

    @app.command(group_commands=g_commands, group_arguments=g_arguments, group_parameters=g_parameters)
    def foo():
        pass

    assert app["foo"].group_commands == g_commands
    assert app["foo"].group_arguments == g_arguments
    assert app["foo"].group_parameters == g_parameters


def test_bind_version(app, capsys):
    app.version = "1.2.3"
    actual_command, actual_bind, ignored = app.parse_args("--version")
    assert ignored == {}
    assert actual_command == app.version_print

    actual_command(*actual_bind.args, **actual_bind.kwargs)
    captured = capsys.readouterr()
    assert captured.out == "1.2.3\n"


def test_bind_version_factory(app, capsys):
    app.version = lambda: "1.2.3"
    actual_command, actual_bind, ignored = app.parse_args("--version")
    assert ignored == {}
    assert actual_command == app.version_print

    actual_command(*actual_bind.args, **actual_bind.kwargs)
    captured = capsys.readouterr()
    assert captured.out == "1.2.3\n"


@pytest.mark.parametrize(
    "cmd_str_e",
    [
        ("foo 1 2 3", MissingArgumentError),
        ("foo 1 2", MissingArgumentError),
    ],
)
def test_missing_keyword_argument(app, cmd_str_e):
    cmd_str, e = cmd_str_e

    @app.command
    def foo(a: int, b: int, c: int, *, d: int):
        pass

    with pytest.raises(e):
        app.parse_args(cmd_str, print_error=False, exit_on_error=False)


@pytest.mark.parametrize(
    "cmd_str",
    [
        "1 -- --2 3 4",
        "-- 1 --2 3 4",
        "--c=3 4 -- 1 --2",
        "--c 3 4 -- 1 --2",
    ],
)
def test_default_double_hyphen_end_of_options_delimiter(app, cmd_str, assert_parse_args):
    @app.default
    def foo(a: int, b: str, c: tuple[int, int]):
        pass

    assert_parse_args(foo, cmd_str, 1, "--2", (3, 4))


def test_disabled_double_hyphen_end_of_options_delimiter_from_app(app, assert_parse_args):
    app.end_of_options_delimiter = ""

    @app.default
    def foo(a: int, b: Annotated[str, Parameter(allow_leading_hyphen=True)], c: tuple[int, int]):
        pass

    assert_parse_args(foo, "1 -- 3 4", 1, "--", (3, 4))


def test_disabled_double_hyphen_end_of_options_delimiter_from_parse_args(app, assert_parse_args_config):
    @app.default
    def foo(a: int, b: Annotated[str, Parameter(allow_leading_hyphen=True)], c: tuple[int, int]):
        pass

    assert_parse_args_config({"end_of_options_delimiter": ""}, foo, "1 -- 3 4", 1, "--", (3, 4))


def test_disabled_double_hyphen_end_of_options_delimiter_on_subcommand(app):
    """A subcommand's ``end_of_options_delimiter=""`` must disable ``--`` stripping.

    Regression test for issue #933: the delimiter was resolved from the root
    app's stack instead of the resolved command's, so a subcommand-level
    ``end_of_options_delimiter=""`` was ignored and ``--`` was still stripped
    (breaking pass-through commands like ``k exec pod -- sh -c id``).
    """

    @app.command(help_flags=[], version_flags=[], end_of_options_delimiter="")
    def k(*args: Annotated[str, Parameter(allow_leading_hyphen=True)]):
        pass

    _, actual_bind, _ = app.parse_args(
        ["k", "exec", "pod", "--", "sh", "-c", "id"], print_error=False, exit_on_error=False
    )
    assert actual_bind.args == ("exec", "pod", "--", "sh", "-c", "id")


def test_end_of_options_delimiter_custom_on_subcommand(app, assert_parse_args):
    """A subcommand may define its own non-default delimiter (issue #933).

    ``AND`` is the delimiter for ``sub``, so ``--2`` after it is forced positional
    and a literal ``--`` is just an ordinary leading-hyphen value.
    """

    @app.command(end_of_options_delimiter="AND")
    def sub(a: int, b: Annotated[str, Parameter(allow_leading_hyphen=True)], c: tuple[int, int]):
        pass

    assert_parse_args(sub, "sub 1 AND --2 3 4", 1, "--2", (3, 4))
    assert_parse_args(sub, "sub 1 AND -- 3 4", 1, "--", (3, 4))


def test_end_of_options_delimiter_subcommand_overrides_parent(app, assert_parse_args):
    """A subcommand delimiter takes precedence over the parent app's (issue #933)."""
    app.end_of_options_delimiter = "PARENT"

    @app.command(end_of_options_delimiter="CHILD")
    def sub(a: int, b: Annotated[str, Parameter(allow_leading_hyphen=True)], c: tuple[int, int]):
        pass

    assert_parse_args(sub, "sub 1 CHILD --2 3 4", 1, "--2", (3, 4))


def test_end_of_options_delimiter_nested_subcommand(app):
    """Delimiter resolution walks the full command chain to a grandchild (issue #933)."""
    mid = App(name="mid", help_flags=[], version_flags=[])
    app.command(mid)

    @mid.command(help_flags=[], version_flags=[], end_of_options_delimiter="")
    def leaf(*args: Annotated[str, Parameter(allow_leading_hyphen=True)]):
        pass

    _, actual_bind, _ = app.parse_args(["mid", "leaf", "x", "--", "-y", "z"], print_error=False, exit_on_error=False)
    assert actual_bind.args == ("x", "--", "-y", "z")


def test_end_of_options_delimiter_from_parse_args(app, assert_parse_args):
    app.end_of_options_delimiter = "AND"

    @app.default
    def foo(a: int, b: str, c: tuple[int, int]):
        pass

    assert_parse_args(foo, "1 AND --2 3 4", 1, "--2", (3, 4))


def test_end_of_options_delimiter_override(app, assert_parse_args_config):
    app.end_of_options_delimiter = "AND"  # This gets overridden

    @app.default
    def foo(a: int, b: str, c: tuple[int, int]):
        pass

    assert_parse_args_config({"end_of_options_delimiter": "DELIMIT"}, foo, "1 DELIMIT --2 3 4", 1, "--2", (3, 4))


# ============================================================================
# GNU-style combined short options tests
# Tests for the feature where short options can be combined with their values
# in a single token, similar to GNU getopt behavior.
#
# Examples:
#     -o9         →  -o with value "9"
#     -iuroot     →  -i (flag), -u with value "root"
#     -fvbfile    →  -f (flag), -v (flag), -b with value "file"
# ============================================================================


def test_single_short_option_with_attached_value(app, assert_parse_args):
    """Test that -o9 is equivalent to -o 9."""

    @app.default
    def main(output: Annotated[str, Parameter(name=("-o", "--output"))]):
        pass

    # Traditional syntax should still work
    assert_parse_args(main, "-o 9", output="9")
    assert_parse_args(main, "-o=9", output="9")

    # NEW: Attached value should work
    assert_parse_args(main, "-o9", output="9")


def test_single_short_option_with_attached_string_value(app, assert_parse_args):
    """Test that -ofile.txt works for string values."""

    @app.default
    def main(output: Annotated[str, Parameter(name=("-o", "--output"))]):
        pass

    # Traditional syntax
    assert_parse_args(main, "-o file.txt", output="file.txt")

    # NEW: Attached string value
    assert_parse_args(main, "-ofile.txt", output="file.txt")
    assert_parse_args(main, "-oroot", output="root")


def test_combined_flags_before_option_with_value(app, assert_parse_args):
    """Test sudo -iuroot style: flags followed by option with attached value."""

    @app.default
    def main(
        user: Annotated[str, Parameter(name=("-u", "--user"))],
        interactive: Annotated[bool, Parameter(name=("-i", "--interactive"))] = False,
    ):
        pass

    # Traditional syntax
    assert_parse_args(main, "-i -u root", interactive=True, user="root")

    # NEW: GNU-style combined
    assert_parse_args(main, "-iuroot", interactive=True, user="root")


def test_multiple_flags_before_option_with_value(app, assert_parse_args):
    """Test multiple flags combined with an option that takes a value."""

    @app.default
    def main(
        output: Annotated[str, Parameter(name=("-o", "--output"))],
        force: Annotated[bool, Parameter(name=("-f", "--force"))] = False,
        verbose: Annotated[bool, Parameter(name=("-v", "--verbose"))] = False,
    ):
        pass

    # Traditional syntax
    assert_parse_args(main, "-f -v -o file.txt", force=True, verbose=True, output="file.txt")

    # NEW: GNU-style combined
    assert_parse_args(main, "-fvofile.txt", force=True, verbose=True, output="file.txt")
    assert_parse_args(main, "-vfofile.txt", verbose=True, force=True, output="file.txt")


def test_option_with_value_at_end_consumes_next_token(app, assert_parse_args):
    """Test that -fu (without attached value) consumes next token."""

    @app.default
    def main(
        user: Annotated[str, Parameter(name=("-u", "--user"))],
        force: Annotated[bool, Parameter(name=("-f", "--force"))] = False,
    ):
        pass

    # When -u is at the end without attached value, next token is the value
    assert_parse_args(main, "-fu root", force=True, user="root")


def test_option_with_value_in_middle_stops_processing(app, assert_parse_args):
    """Test that once we hit an option with a value, rest is consumed as the value."""

    @app.default
    def main(
        user: Annotated[str, Parameter(name=("-u", "--user"))],
        force: Annotated[bool, Parameter(name=("-f", "--force"))] = False,
        verbose: Annotated[bool, Parameter(name=("-v", "--verbose"))] = False,
    ):
        pass

    # -fuvroot should be: -f (flag), -u with value "vroot"
    # The 'v' is NOT treated as a flag, it's part of the value
    assert_parse_args(main, "-fuvroot", force=True, user="vroot")


def test_combined_short_options_numeric_value(app, assert_parse_args):
    """Test numeric values attached to short options."""

    @app.default
    def main(
        port: Annotated[int, Parameter(name=("-p", "--port"))],
        verbose: Annotated[bool, Parameter(name=("-v", "--verbose"))] = False,
    ):
        pass

    # Traditional syntax
    assert_parse_args(main, "-v -p 8080", verbose=True, port=8080)

    # NEW: Attached numeric value
    assert_parse_args(main, "-vp8080", verbose=True, port=8080)
    assert_parse_args(main, "-p8080", port=8080)


def test_gnu_backward_compatibility_all_flags(app, assert_parse_args):
    """Test that combining only flags still works (no regression)."""

    @app.default
    def main(
        force: Annotated[bool, Parameter(name=("-f", "--force"))] = False,
        verbose: Annotated[bool, Parameter(name=("-v", "--verbose"))] = False,
        quiet: Annotated[bool, Parameter(name=("-q", "--quiet"))] = False,
    ):
        pass

    # This should continue to work as before
    assert_parse_args(main, "-fvq", force=True, verbose=True, quiet=True)
    assert_parse_args(main, "-qvf", quiet=True, verbose=True, force=True)


def test_gnu_backward_compatibility_space_separated(app, assert_parse_args):
    """Ensure traditional space-separated syntax still works."""

    @app.default
    def main(
        output: Annotated[str, Parameter(name=("-o", "--output"))],
        user: Annotated[str, Parameter(name=("-u", "--user"))],
    ):
        pass

    # Traditional syntax must still work
    assert_parse_args(main, "-o file.txt -u root", output="file.txt", user="root")


def test_gnu_backward_compatibility_equals_syntax(app, assert_parse_args):
    """Ensure equals syntax still works."""

    @app.default
    def main(
        output: Annotated[str, Parameter(name=("-o", "--output"))],
    ):
        pass

    # Equals syntax must still work
    assert_parse_args(main, "-o=file.txt", output="file.txt")
    assert_parse_args(main, "--output=file.txt", output="file.txt")


def test_empty_string_value_attached(app, assert_parse_args):
    """Test edge case: can we have an empty attached value?"""

    @app.default
    def main(
        user: Annotated[str, Parameter(name=("-u", "--user"))],
        force: Annotated[bool, Parameter(name=("-f", "--force"))] = False,
    ):
        pass

    # -fu with no characters after should consume next token
    # This is actually the same as test_option_with_value_at_end_consumes_next_token
    assert_parse_args(main, "-fu root", force=True, user="root")


def test_counting_parameter_combined(app, assert_parse_args):
    """Test that counting parameters work in combinations."""

    @app.default
    def main(
        output: Annotated[str, Parameter(name=("-o", "--output"))],
        verbose: Annotated[int, Parameter(name=("-v", "--verbose"), count=True)] = 0,
    ):
        pass

    # Multiple v's for verbosity levels, then option with value
    assert_parse_args(main, "-vvvofile.txt", verbose=3, output="file.txt")
    assert_parse_args(main, "-vvofile.txt", verbose=2, output="file.txt")


def test_only_option_no_flags(app, assert_parse_args):
    """Test single option with attached value (simplest case)."""

    @app.default
    def main(
        user: Annotated[str, Parameter(name=("-u", "--user"))],
    ):
        pass

    assert_parse_args(main, "-uroot", user="root")
    assert_parse_args(main, "-u root", user="root")


def test_long_option_should_not_be_split(app, assert_parse_args):
    """Test that long options (--) are NOT affected by this feature."""

    @app.default
    def main(
        output: Annotated[str, Parameter(name=("--output",))],
    ):
        pass

    # Long options should still require space or equals
    assert_parse_args(main, "--output file.txt", output="file.txt")
    assert_parse_args(main, "--output=file.txt", output="file.txt")

    # --outputfile.txt should NOT be split into --output with value file.txt
    # It should be treated as an unknown option "--outputfile.txt"
    # (This maintains current behavior)


def test_unknown_short_option_not_split_into_varargs(app, assert_parse_args):
    """A short token whose characters match no known option should reach ``*args`` intact."""

    @app.default
    def main(
        *args: Annotated[str, Parameter(allow_leading_hyphen=True)],
    ):
        pass

    assert_parse_args(main, ["-c=blue", "build", "thing"], "-c=blue", "build", "thing")
    assert_parse_args(main, ["-xyz"], "-xyz")


def test_leading_hyphen_value_not_split_when_later_char_matches(app, assert_parse_args):
    """A leading-hyphen positional value must not be exploded into combined shorts.

    Regression test for issue #932: ``-ojson`` should reach ``*args`` intact even
    though its *last* character ``n`` happens to match the ``-n`` option. GNU-style
    combined shorts are parsed left-to-right and must begin with a known option;
    ``-o`` is unknown, so the whole token is a value, not ``-o -j -s -o -n``.
    """

    @app.default
    def main(
        *args: Annotated[str, Parameter(allow_leading_hyphen=True)],
        namespace: Annotated[str | None, Parameter(name=["--namespace", "-n"])] = None,
    ):
        pass

    assert_parse_args(
        main,
        ["get", "info", "-ojson", "-n", "name"],
        "get",
        "info",
        "-ojson",
        namespace="name",
    )


def test_leading_hyphen_value_not_split_when_later_char_is_flag(app, assert_parse_args):
    """The same protection as #932, but the later matching char is a boolean flag.

    ``-xf`` must reach ``*args`` intact rather than being read as unknown ``-x``
    plus the ``-f`` flag, because the *first* character ``-x`` is unknown.
    """

    @app.default
    def main(
        *args: Annotated[str, Parameter(allow_leading_hyphen=True)],
        force: Annotated[bool, Parameter(name=["-f", "--force"])] = False,
    ):
        pass

    assert_parse_args(main, ["-xf"], "-xf")


def test_combined_short_unknown_first_char_reported_intact(app):
    """A leading-hyphen token that is not a positional value is reported whole.

    Without a leading-hyphen positional to receive it, ``-ojson`` has nowhere to
    go, so it surfaces as ``Unknown option: -ojson`` -- the whole intact token --
    rather than the pre-fix ``-n requires an argument`` from a mid-string match.
    Regression guard for #932.
    """

    @app.default
    def main(
        pos: str = "",
        *,
        namespace: Annotated[str | None, Parameter(name=["-n", "--namespace"])] = None,
    ):
        pass

    with pytest.raises(UnknownOptionError, match=r"-ojson"):
        app.parse_args(["-ojson"], print_error=False, exit_on_error=False)


def test_combined_short_known_first_flag_then_unknown_char(app):
    """An unknown character *after* a known short is still reported individually.

    ``-fx`` matches the ``-f`` flag left-to-right, then hits unknown ``-x``; the
    ``position > 0`` unknown path is untouched by the #932 fix, so the error names
    the specific unknown ``-x`` (not the whole token).
    """

    @app.default
    def main(
        *,
        force: Annotated[bool, Parameter(name=["-f", "--force"])] = False,
    ):
        pass

    with pytest.raises(UnknownOptionError, match=r"-x"):
        app.parse_args(["-fx"], print_error=False, exit_on_error=False)


def test_combined_short_typo_first_flag_points_at_leading_char(app):
    """A typo in the first flag of a combined short (``-xvb``) names the leading ``-x``."""

    @app.command
    def build(
        *,
        all_: Annotated[bool, Parameter(name=["-a", "--all"])] = False,
        verbose: Annotated[bool, Parameter(name=["-v", "--verbose"])] = False,
        build_flag: Annotated[bool, Parameter(name=["-b", "--build"])] = False,
    ):
        pass

    with pytest.raises(UnknownOptionError) as exc_info:
        app.parse_args(["build", "-xvb"], print_error=False, exit_on_error=False)

    message = str(exc_info.value)
    assert message == "Unknown option: -xvb. -x is not a recognized option."
    assert "Did you mean" not in message


def test_combined_short_typo_first_flag_with_value_taking_short(app):
    """A value-taking short in the tail (``-xojson``) still names ``-x``, never leaking ``json``."""

    @app.command
    def build(
        output: Annotated[str, Parameter(name=["-o", "--output"])] = "",
        *,
        verbose: Annotated[bool, Parameter(name=["-v", "--verbose"])] = False,
    ):
        pass

    with pytest.raises(UnknownOptionError) as exc_info:
        app.parse_args(["build", "-xojson"], print_error=False, exit_on_error=False)

    message = str(exc_info.value)
    assert message == "Unknown option: -xojson. -x is not a recognized option."


def test_combined_short_typo_mid_flag_reports_isolated_char(app):
    """A typo after a known short (``-axb``) still reports just ``-x``, not the whole token."""

    @app.command
    def build(
        *,
        all_: Annotated[bool, Parameter(name=["-a", "--all"])] = False,
        build_flag: Annotated[bool, Parameter(name=["-b", "--build"])] = False,
    ):
        pass

    with pytest.raises(UnknownOptionError) as exc_info:
        app.parse_args(["build", "-axb"], print_error=False, exit_on_error=False)

    message = str(exc_info.value)
    assert message == "Unknown option: -x."
    assert "are valid" not in message


def test_hyphenated_value_attached(app, assert_parse_args):
    """Test that hyphenated values work when attached."""

    @app.default
    def main(
        output: Annotated[str, Parameter(name=("-o", "--output"))],
    ):
        pass

    # Value containing hyphens
    assert_parse_args(main, "-omy-file.txt", output="my-file.txt")
    assert_parse_args(main, "-o--weird-value", output="--weird-value")


def test_special_characters_in_attached_value(app, assert_parse_args):
    """Test special characters in attached values."""

    @app.default
    def main(
        pattern: Annotated[str, Parameter(name=("-p", "--pattern"))],
    ):
        pass

    # Special characters should be preserved
    assert_parse_args(main, "-p*.txt", pattern="*.txt")
    assert_parse_args(main, "-p[a-z]+", pattern="[a-z]+")
    # Note: For short options with GNU-style attachment, = is part of the value
    # Use -p "file=value" or --pattern=file for splitting on =
    assert_parse_args(main, "-pfile=value", pattern="file=value")


def test_multiple_options_only_first_gets_attached_value(app, assert_parse_args):
    """Test behavior when multiple value-taking options are combined.

    Only the first option can have an attached value. Once we hit a value-taking
    option, everything after is the value.
    """

    @app.default
    def main(
        user: Annotated[str, Parameter(name=("-u", "--user"))],
        password: Annotated[str | None, Parameter(name=("-p", "--password"))] = None,
    ):
        pass

    # -uprootpass should be: -u with value "prootpass"
    # The 'p' is NOT treated as another option, it's part of the value
    assert_parse_args(main, "-uprootpass", user="prootpass")

    # To set both, use separate options or space
    assert_parse_args(main, "-uroot -ppass", user="root", password="pass")


@pytest.mark.parametrize(
    "cmd,expected_output",
    [
        ("-o9", "9"),
        ("-o99", "99"),
        ("-o123abc", "123abc"),
        ("-oabc123", "abc123"),
    ],
)
def test_various_attached_values(app, assert_parse_args, cmd, expected_output):
    """Parametrized test for various value formats."""

    @app.default
    def main(output: Annotated[str, Parameter(name=("-o", "--output"))]):
        pass

    assert_parse_args(main, cmd, output=expected_output)


def test_single_char_option_with_negative_value(app, assert_parse_args):
    """Test that -o-5 treats -5 as the value for -o."""

    @app.default
    def main(
        offset: Annotated[int, Parameter(name=("-o", "--offset"))],
    ):
        pass

    # -o-5 should be: -o with value "-5"
    # This tests that the "-5" part is treated as a value, not as a separate option
    assert_parse_args(main, "-o-5", offset=-5)


def test_positional_only_list_interleaved_with_keywords_error(app):
    """Positional tokens after keyword args should not be consumed by a positional-only list.

    Regression test for issue #763.
    """

    @app.default
    def main(foo: list[str] | None = None, /, *, bar: int = 0, baz: int = 0):
        pass

    with pytest.raises(UnusedCliTokensError):
        app.parse_args("a b c --bar 8 --baz 10 d", print_error=False, exit_on_error=False)


@pytest.mark.parametrize("prefix", ["batch", "batch --verbose"])
def test_positional_only_list_after_scalar(app, prefix):
    @app.default
    def main(batch: str, files: list[str], /, *, verbose: bool = False, output: str):
        pass

    _, bound, _ = app.parse_args(f"{prefix} a b --output out", print_error=False, exit_on_error=False)
    assert bound.args == ("batch", ["a", "b"])

    with pytest.raises(UnusedCliTokensError):
        app.parse_args(f"{prefix} a --output out b", print_error=False, exit_on_error=False)


def test_positional_only_list_then_keywords(app):
    """Positional tokens before keywords should work fine.

    Regression test for issue #763.
    """

    @app.default
    def main(foo: list[str] | None = None, /, *, bar: int = 0, baz: int = 0):
        pass

    _, actual_bind, _ = app.parse_args("a b c d --bar 8 --baz 10", print_error=False, exit_on_error=False)
    assert actual_bind.args == (["a", "b", "c", "d"],)
    assert actual_bind.kwargs == {"bar": 8, "baz": 10}


def test_positional_only_list_keywords_first(app):
    """Keywords before positional tokens should work fine.

    Regression test for issue #763.
    """

    @app.default
    def main(foo: list[str] | None = None, /, *, bar: int = 0, baz: int = 0):
        pass

    _, actual_bind, _ = app.parse_args("--bar 8 --baz 10 a b c d", print_error=False, exit_on_error=False)
    assert actual_bind.args == (["a", "b", "c", "d"],)
    assert actual_bind.kwargs == {"bar": 8, "baz": 10}


def test_positional_only_list_interleaved_with_delimiter(app):
    """Tokens after -- should still be consumed even with interleaving before the delimiter.

    Regression test for issue #763.
    """

    @app.default
    def main(foo: list[str] | None = None, /, *, bar: int = 0):
        pass

    _, actual_bind, _ = app.parse_args("a b --bar 8 -- d e", print_error=False, exit_on_error=False)
    assert actual_bind.args == (["a", "b", "d", "e"],)
    assert actual_bind.kwargs == {"bar": 8}


def test_positional_only_list_and_scalar_interleaved_error(app):
    """Multiple positional-only params (list + scalar) should also reject interleaving.

    Regression test for issue #763.
    """
    from pathlib import Path

    @app.default
    def main(inputs: list[str], output: Path, /, *, verbose: bool = False):
        pass

    # Non-interleaved: should work
    _, actual_bind, _ = app.parse_args("a b c out.csv --verbose", print_error=False, exit_on_error=False)
    assert actual_bind.args == (["a", "b", "c"], Path("out.csv"))
    assert actual_bind.kwargs == {"verbose": True}

    # Interleaved: should error
    with pytest.raises(UnusedCliTokensError):
        app.parse_args("a b --verbose c out.csv", print_error=False, exit_on_error=False)


def test_parse_kw_and_flags_stop_at_first_unknown_preserves_end_of_options(app):
    """When ``stop_at_first_unknown=True`` encounters an unknown option appearing
    before the ``end_of_options_delimiter``, the delimiter and everything after
    it must still be returned in ``unused_tokens``. Tokens after ``--`` belong
    to the downstream parser and must not be dropped just because an unknown
    option preceded them.
    """
    from cyclopts.bind import _parse_kw_and_flags

    @app.default
    def main(*, known: bool = False):
        pass

    argument_collection = app.assemble_argument_collection()

    # Long unknown option followed by positional-only segment.
    tokens = ["--unknown", "--", "raw1", "raw2"]
    unused_tokens, unused_indices, _, _ = _parse_kw_and_flags(
        argument_collection,
        tokens,
        stop_at_first_unknown=True,
    )
    assert unused_tokens == ["--unknown", "--", "raw1", "raw2"]
    assert unused_indices == [0, 1, 2, 3]

    # Combined short unknown option followed by positional-only segment.
    argument_collection = app.assemble_argument_collection()
    tokens = ["-xyz", "--", "raw1", "raw2"]
    unused_tokens, unused_indices, _, _ = _parse_kw_and_flags(
        argument_collection,
        tokens,
        stop_at_first_unknown=True,
    )
    assert "--" in unused_tokens
    assert "raw1" in unused_tokens
    assert "raw2" in unused_tokens


def test_scope_tokens_combined_short_option_no_duplicate(console):
    """When the child collection doesn't recognize any flags in a combined
    short option (e.g. ``-vd``), the meta level must claim the original token
    exactly once, not once per exploded flag.
    """
    from cyclopts import App, Parameter
    from cyclopts.bind import _scope_tokens_for_meta

    # Meta recognizes -v/--verbose and -d/--debug
    meta_app = App(console=console)

    @meta_app.default
    def meta_cmd(
        *,
        verbose: Annotated[bool, Parameter(name=["-v", "--verbose"])] = False,
        debug: Annotated[bool, Parameter(name=["-d", "--debug"])] = False,
    ):
        pass

    meta_ac = meta_app.assemble_argument_collection()

    # Child recognizes -f/--force — neither -v nor -d
    child_app = App(console=console)

    @child_app.default
    def child_cmd(*, force: Annotated[bool, Parameter(name=["-f", "--force"])] = False):
        pass

    child_ac = child_app.assemble_argument_collection()

    meta_kw_tokens, positional_tokens, _ = _scope_tokens_for_meta(
        meta_ac,
        child_ac,
        ["cmd", "-vd", "pos1"],
        [0],
        parse_mode="fallthrough",
    )
    # Meta should claim -vd exactly once (it knows both -v and -d).
    assert meta_kw_tokens == ["-vd"]
    # The command token and pos1 are forwarded.
    assert positional_tokens == ["cmd", "pos1"]


def test_scope_tokens_combined_short_option_split_across_scopes(console):
    """A combined short-option token whose characters belong to different
    scopes (child ``-v``, meta ``-d``) must be split: the meta claims its
    residual and the child keeps its own flag.
    """
    from cyclopts import App, Parameter
    from cyclopts.bind import _scope_tokens_for_meta

    meta_app = App(console=console)

    @meta_app.default
    def meta_cmd(*, debug: Annotated[bool, Parameter(name=["-d", "--debug"])] = False):
        pass

    child_app = App(console=console)

    @child_app.default
    def child_cmd(*, verbose: Annotated[bool, Parameter(name=["-v", "--verbose"])] = False):
        pass

    meta_kw_tokens, positional_tokens, _ = _scope_tokens_for_meta(
        meta_app.assemble_argument_collection(),
        child_app.assemble_argument_collection(),
        ["cmd", "-vd"],
        [0],
        parse_mode="fallthrough",
    )
    assert meta_kw_tokens == ["-d"]
    assert positional_tokens == ["cmd", "-v"]


def test_negative_fraction_positional(app, assert_parse_args):
    @app.default
    def main(*values: Fraction):
        pass

    assert_parse_args(main, "-1/2 -3/4", Fraction(-1, 2), Fraction(-3, 4))


def test_negative_fraction_keyword(app, assert_parse_args):
    @app.default
    def main(*, value: Fraction):
        pass

    assert_parse_args(main, "--value -1/2", value=Fraction(-1, 2))


@pytest.mark.parametrize("cmd", ["-", "--path -", "--path=-"])
def test_lone_hyphen_is_a_value(app, assert_parse_args, cmd):
    """A lone ``-`` is the conventional spelling for stdin/stdout, not an option."""

    @app.default
    def default(path: str):
        pass

    assert_parse_args(default, cmd, "-")


def test_lone_hyphen_in_list(app, assert_parse_args):
    @app.default
    def default(*paths: str, verbose: bool = False):
        pass

    assert_parse_args(default, "a - b --verbose", "a", "-", "b", verbose=True)


def test_lone_hyphen_as_parameter_name(app, assert_parse_args):
    """An explicitly declared ``-`` name takes precedence over ``-`` as a value."""

    @app.default
    def default(path: str = "", *, stdin: Annotated[bool, Parameter(name="-")] = False):
        pass

    assert_parse_args(default, "-", stdin=True)


@pytest.mark.parametrize("token", ["-o=file.txt", "-vo=file.txt"])
def test_short_option_equals_after_combined_flag(app, assert_parse_args, token):
    """The ``=`` separator is not part of the value, with or without a preceding flag."""

    @app.default
    def main(
        verbose: Annotated[bool, Parameter(name="-v")] = False,
        output: Annotated[str, Parameter(name="-o")] = "",
    ):
        pass

    if token.startswith("-v"):
        assert_parse_args(main, token, verbose=True, output="file.txt")
    else:
        assert_parse_args(main, token, output="file.txt")
