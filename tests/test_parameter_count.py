"""Tests for Parameter(count=True) functionality."""

from typing import Annotated, Optional

import pytest

from cyclopts import Parameter
from cyclopts.config import Dict, Env
from cyclopts.exceptions import CoercionError, MissingArgumentError, RepeatArgumentError, UnknownOptionError


@pytest.mark.parametrize(
    "tokens,expected",
    [
        ("-v", 1),
        ("-vv", 2),
        ("-vvv", 3),
        ("-v -v -v", 3),
        ("-v --verbose -v", 3),
        ("--verbose", 1),
        ("--verbose --verbose", 2),
        ("-v --verbose -vv --verbose", 5),
    ],
)
def test_count_various_inputs(app, assert_parse_args, tokens, expected):
    """Test count with various flag combinations."""

    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 0):
        pass

    app.default(cmd)
    assert_parse_args(cmd, tokens, expected)


@pytest.mark.parametrize(
    "tokens,expected",
    [
        ("--verbose=3", 3),
        ("-v=3", 3),
        ("--verbose=0", 0),
    ],
)
def test_count_equals_value(app, assert_parse_args, tokens, expected):
    """An attached ``=value`` explicitly sets the count."""

    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 0):
        pass

    app.default(cmd)
    assert_parse_args(cmd, tokens, expected)


@pytest.mark.parametrize(
    "tokens",
    [
        "-v --verbose=2",
        "--verbose=2 -v",
        "-vv --verbose=2",
        "--verbose=2 --verbose=3",
    ],
)
def test_count_equals_value_mixed_with_repeats(app, tokens):
    """An explicit ``=value`` must be the flag's only occurrence.

    ``=`` reads as assignment; silently summing it with repeats (or another
    assignment) would surprise, so mixing raises instead.
    """

    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 0):
        pass

    app.default(cmd)
    with pytest.raises(RepeatArgumentError):
        app.parse_args(tokens, exit_on_error=False)


def test_count_equals_value_mixed_error_message(app):
    """The mixed-occurrence error renders ONLY the count-specific message.

    Pins the ``RepeatArgumentError._segments`` msg-override fix: without it the
    custom message and the stock "specified multiple times" text rendered
    concatenated.
    """

    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 0):
        pass

    app.default(cmd)
    with pytest.raises(RepeatArgumentError) as exc_info:
        app.parse_args("-v --verbose=2", exit_on_error=False)
    message = str(exc_info.value)
    assert '"--verbose=2" sets the count explicitly' in message
    assert "specified multiple times" not in message


def test_count_allow_repeating_true_still_rejects_equals_mix(app):
    """``allow_repeating=True`` does not exempt an explicit ``=value`` from exclusivity."""

    def cmd(
        verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True, allow_repeating=True)] = 0,
    ):
        pass

    app.default(cmd)
    with pytest.raises(RepeatArgumentError):
        app.parse_args("-v --verbose=2", exit_on_error=False)


def test_count_allow_repeating_false_rejects_bare_repeats(app, assert_parse_args):
    """``allow_repeating=False`` still forbids plain repeats of a count flag."""

    def cmd(
        verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True, allow_repeating=False)] = 0,
    ):
        pass

    app.default(cmd)
    assert_parse_args(cmd, "-v", 1)
    with pytest.raises(RepeatArgumentError):
        app.parse_args("-v -v", exit_on_error=False)


@pytest.mark.parametrize("value", ["garbage", "true", "", "1.5", "2.0", "0x2", "-1"])
def test_count_equals_value_invalid(app, value):
    """A non-decimal-int or negative ``=value`` raises instead of being silently discarded.

    Fractional and negative values are rejected rather than rounded/honored: a
    count is a number of occurrences, so ``--verbose=1.5`` and ``--verbose=-1``
    are treated as user errors.
    """

    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 0):
        pass

    app.default(cmd)
    with pytest.raises(CoercionError):
        app.parse_args(f"--verbose={value}", exit_on_error=False)


def test_count_negative_disabled(app):
    """Ensure --no-verbose is NOT generated."""

    def cmd(verbose: Annotated[int, Parameter(name="--verbose", count=True)] = 0):
        pass

    app.default(cmd)
    with pytest.raises(UnknownOptionError):
        app.parse_args("--no-verbose", exit_on_error=False)


@pytest.mark.parametrize(
    "type_hint",
    [str, bool, list, dict],
)
def test_count_wrong_type_error(app, type_hint):
    """count=True with non-int type should error."""

    def cmd(verbose: Annotated[type_hint, Parameter(count=True)]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    app.default(cmd)
    with pytest.raises(ValueError, match="requires an int type hint"):
        app.parse_args("", exit_on_error=False)


def test_count_optional_int(app, assert_parse_args):
    """count=True with Optional[int] should work."""

    def cmd(verbose: Annotated[Optional[int], Parameter(name="-v", count=True)] = 0):
        pass

    app.default(cmd)
    assert_parse_args(cmd, "-vv", 2)


def test_count_multiple_parameters(app, assert_parse_args):
    """Multiple count parameters in same command."""

    def cmd(
        verbose: Annotated[int, Parameter(name="-v", count=True)] = 0,
        quiet: Annotated[int, Parameter(name="-q", count=True)] = 0,
    ):
        pass

    app.default(cmd)
    assert_parse_args(cmd, "")
    assert_parse_args(cmd, "-vvv", 3)
    assert_parse_args(cmd, "-qq", quiet=2)
    assert_parse_args(cmd, "-vv -qqq", 2, 3)


def test_count_with_other_parameters(app, assert_parse_args):
    """Count flag mixed with regular parameters."""

    def cmd(
        verbose: Annotated[int, Parameter(name="-v", count=True)] = 0,
        output: str = "default",
    ):
        pass

    app.default(cmd)
    assert_parse_args(cmd, "-vv --output test.txt", 2, "test.txt")
    assert_parse_args(cmd, "--output foo -vvv", 3, "foo")


def test_count_no_default(app):
    """Count without explicit default should be required."""

    def cmd(verbose: Annotated[int, Parameter(name="-v", count=True)]):
        pass

    app.default(cmd)
    with pytest.raises(MissingArgumentError):
        app.parse_args("", exit_on_error=False)


def test_count_help_text(app, console):
    """Verify help text includes user-provided description."""

    def cmd(verbose: Annotated[int, Parameter(name=("-v", "--verbose"), count=True, help="Increase verbosity")] = 0):
        """Command with count flag."""
        pass

    app.default(cmd)

    with console.capture() as capture:
        app.help_print([], console=console)
    help_text = capture.get()

    assert "increase verbosity" in help_text.lower()
    assert "verbose" in help_text.lower()


def test_count_absent_keeps_function_default(app):
    """An absent count flag leaves the function default alone, like any other parameter."""

    def cmd(verbose: Annotated[int, Parameter(name="-v", count=True)] = 2):
        return verbose

    app.default(cmd)
    assert app([]) == 2
    assert app("-vvv") == 3
    assert app("-v") == 1


def test_count_absent_with_zero_default(app):
    """With the usual ``= 0`` default an absent flag still gives 0."""

    def cmd(verbose: Annotated[int, Parameter(name="-v", count=True)] = 0):
        return verbose

    app.default(cmd)
    assert app([]) == 0


def test_count_absent_keeps_none_default(app):
    """``Optional[int] = None`` can come back as ``None`` when the flag is absent."""

    def cmd(verbose: Annotated[Optional[int], Parameter(name="-v", count=True)] = None):
        return verbose

    app.default(cmd)
    assert app([]) is None
    assert app("-vv") == 2


def test_count_absent_keeps_positional_default(app):
    def cmd(verbose: Annotated[int, Parameter(count=True)] = 5, /):
        return verbose

    app.default(cmd)
    assert app([]) == 5


@pytest.mark.parametrize("value", [3, "3"])
def test_count_from_config(app, value):
    """A config value is converted as an int, like ``--verbose=3``."""

    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 2):
        return verbose

    app.config = Dict({"verbose": value})
    app.default(cmd)
    assert app([]) == 3
    assert app("-v") == 1  # The CLI wins over config.


@pytest.mark.parametrize("value", ["garbage", "-1", "1.5"])
def test_count_from_config_invalid(app, value):
    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 2):
        return verbose

    app.config = Dict({"verbose": value})
    app.default(cmd)
    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_count_from_env_var(app, monkeypatch):
    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True, env_var="MY_VERBOSE")] = 2):
        return verbose

    app.default(cmd)
    monkeypatch.setenv("MY_VERBOSE", "3")
    assert app([]) == 3
    monkeypatch.setenv("MY_VERBOSE", "garbage")
    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_count_from_env_config(app, monkeypatch):
    def cmd(verbose: Annotated[int, Parameter(name=("--verbose", "-v"), count=True)] = 2):
        return verbose

    app.config = Env("APP_")
    app.default(cmd)
    monkeypatch.setenv("APP_VERBOSE", "3")
    assert app([]) == 3


def test_count_on_pydantic_model(app):
    """Repeated count flags and config/env counts work on Pydantic BaseModel fields."""
    from pydantic import BaseModel

    class Config(BaseModel):
        verbose: Annotated[int, Parameter(alias="-v", count=True)] = 0

    @app.default
    def cmd(cfg: Config):
        return cfg

    assert app(["-vvv"], exit_on_error=False) == Config(verbose=3)
    assert app(["--cfg.verbose", "--cfg.verbose"], exit_on_error=False) == Config(verbose=2)
    assert app(["-v=4"], exit_on_error=False) == Config(verbose=4)

    app.config = Dict({"cfg": {"verbose": 3}})
    assert app([], exit_on_error=False) == Config(verbose=3)

    app.config = Dict({"cfg": {"verbose": -1}})
    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_count_optional_explicit_none_from_config(app):
    """Explicit null from config returns None for Optional count parameters and raises CoercionError for int."""
    from pydantic import BaseModel

    from cyclopts import App

    # Top-level optional count parameter with explicit null from config
    @app.default
    def cmd_top(verbose: Annotated[int | None, Parameter(alias="-v", count=True)] = 0):
        return verbose

    app.config = Dict({"verbose": None})
    assert app([], exit_on_error=False) is None

    # Pydantic optional count parameter with explicit null from config
    class OptionalConfig(BaseModel):
        verbose: Annotated[int | None, Parameter(alias="-v", count=True)] = 0

    app_opt = App(result_action="return_value", config=Dict({"cfg": {"verbose": None}}))

    @app_opt.default
    def cmd_opt(cfg: OptionalConfig):
        return cfg

    assert app_opt([], exit_on_error=False) == OptionalConfig(verbose=None)

    class StrictConfig(BaseModel):
        verbose: Annotated[int, Parameter(alias="-v", count=True)] = 0

    app_strict = App(result_action="return_value", config=Dict({"cfg": {"verbose": None}}))

    @app_strict.default
    def cmd_strict(cfg: StrictConfig):
        return cfg

    with pytest.raises(CoercionError):
        app_strict([], exit_on_error=False)


@pytest.mark.parametrize("value", [[], {}])
def test_count_rejects_empty_container_from_config(app, value):
    """An empty list/dict from config raises CoercionError on both conversion paths."""
    from pydantic import BaseModel

    from cyclopts import App

    class Config(BaseModel):
        verbose: Annotated[int, Parameter(alias="-v", count=True)] = 0

    @app.default
    def cmd(verbose: Annotated[int, Parameter(alias="-v", count=True)] = 0):
        return verbose

    app.config = Dict({"verbose": value})
    with pytest.raises(CoercionError):
        app([], exit_on_error=False)

    app_model = App(result_action="return_value", config=Dict({"cfg": {"verbose": value}}))

    @app_model.default
    def cmd_model(cfg: Config):
        return cfg

    with pytest.raises(CoercionError):
        app_model([], exit_on_error=False)
