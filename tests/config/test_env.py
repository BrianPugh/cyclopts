from dataclasses import dataclass
from typing import Annotated

import pytest

from cyclopts import App, Parameter
from cyclopts.argument import ArgumentCollection
from cyclopts.config import Env
from cyclopts.token import Token


@pytest.fixture
def apps():
    return App()


def test_config_env_default(apps, monkeypatch):
    def foo(bar: int):
        pass

    argument_collection = ArgumentCollection._from_callable(foo)

    monkeypatch.setenv("CYCLOPTS_TEST_APP_BAR", "100")
    monkeypatch.setenv("CYCLOPTS_TEST_APP_SOMETHING_ELSE", "100")
    Env("CYCLOPTS_TEST_APP_", command=False)(apps, (), argument_collection)

    assert len(argument_collection[0].tokens) == 1
    assert argument_collection[0].tokens[0].keyword == "CYCLOPTS_TEST_APP_BAR"
    assert argument_collection[0].tokens[0].value == "100"
    assert argument_collection[0].tokens[0].source == "env"
    assert argument_collection[0].tokens[0].index == 0
    assert argument_collection[0].tokens[0].keys == ()


def test_config_env_default_already_populated(apps, monkeypatch):
    def foo(bar: int):
        pass

    argument_collection = ArgumentCollection._from_callable(foo)
    argument_collection[0].append(Token(keyword="--bar", value="500", source="cli"))

    monkeypatch.setenv("CYCLOPTS_TEST_APP_BAR", "100")
    monkeypatch.setenv("CYCLOPTS_TEST_APP_SOMETHING_ELSE", "100")
    Env("CYCLOPTS_TEST_APP_", command=False)(apps, (), argument_collection)

    assert len(argument_collection[0].tokens) == 1
    assert argument_collection[0].tokens[0].keyword == "--bar"
    assert argument_collection[0].tokens[0].value == "500"
    assert argument_collection[0].tokens[0].source == "cli"
    assert argument_collection[0].tokens[0].index == 0
    assert argument_collection[0].tokens[0].keys == ()


def test_config_env_command_true(apps, monkeypatch):
    def foo(bar: int):
        pass

    argument_collection = ArgumentCollection._from_callable(foo)

    monkeypatch.setenv("CYCLOPTS_TEST_APP_FOO_BAR", "100")
    Env("CYCLOPTS_TEST_APP_", command=True)(apps, ("foo",), argument_collection)

    assert len(argument_collection[0].tokens) == 1
    assert argument_collection[0].tokens[0].keyword == "CYCLOPTS_TEST_APP_FOO_BAR"
    assert argument_collection[0].tokens[0].value == "100"
    assert argument_collection[0].tokens[0].source == "env"
    assert argument_collection[0].tokens[0].index == 0
    assert argument_collection[0].tokens[0].keys == ()


def test_config_env_command_with_hyphen(apps, monkeypatch):
    """A hyphenated command name becomes underscores, so the variable can be set from a shell."""

    def foo(bar: int):
        pass

    argument_collection = ArgumentCollection._from_callable(foo)

    monkeypatch.setenv("CYCLOPTS_TEST_APP_MY_CMD_BAR", "100")
    Env("CYCLOPTS_TEST_APP_", command=True)(apps, ("my-cmd",), argument_collection)

    assert len(argument_collection[0].tokens) == 1
    assert argument_collection[0].tokens[0].keyword == "CYCLOPTS_TEST_APP_MY_CMD_BAR"
    assert argument_collection[0].tokens[0].value == "100"


def test_config_env_dict(apps, monkeypatch):
    def foo(bar_bar: dict):
        pass

    ac = ArgumentCollection._from_callable(foo)

    monkeypatch.setenv("CYCLOPTS_TEST_APP_BAR_BAR_BUZZ", "100")
    monkeypatch.setenv("CYCLOPTS_TEST_APP_BAR_BAR_FIZZ", "200")

    Env("CYCLOPTS_TEST_APP_", command=False)(apps, (), ac)

    assert len(ac[0].tokens) == 2

    assert ac[0].tokens[0].keyword == "CYCLOPTS_TEST_APP_BAR_BAR_BUZZ"
    assert ac[0].tokens[0].value == "100"
    assert ac[0].tokens[0].source == "env"
    assert ac[0].tokens[0].index == 0
    assert ac[0].tokens[0].keys == ("buzz",)

    assert ac[0].tokens[1].keyword == "CYCLOPTS_TEST_APP_BAR_BAR_FIZZ"
    assert ac[0].tokens[1].value == "200"
    assert ac[0].tokens[1].source == "env"
    assert ac[0].tokens[1].index == 0
    assert ac[0].tokens[1].keys == ("fizz",)


def test_config_env_dataclass(apps, monkeypatch):
    @dataclass
    class User:
        fizz_fizz: int
        buzz_buzz: int

    def foo(bar_bar: User):
        pass

    ac = ArgumentCollection._from_callable(foo)

    monkeypatch.setenv("CYCLOPTS_TEST_APP_BAR_BAR_BUZZ_BUZZ", "100")
    monkeypatch.setenv("CYCLOPTS_TEST_APP_BAR_BAR_FIZZ_FIZZ", "200")

    Env("CYCLOPTS_TEST_APP_", command=False)(apps, (), ac)

    assert len(ac) == 3
    assert len(ac[1].tokens) == 1
    assert len(ac[2].tokens) == 1

    assert ac[1].tokens[0].keyword == "CYCLOPTS_TEST_APP_BAR_BAR_FIZZ_FIZZ"
    assert ac[1].tokens[0].value == "200"
    assert ac[1].tokens[0].source == "env"
    assert ac[1].tokens[0].index == 0
    assert ac[1].tokens[0].keys == ()

    assert ac[2].tokens[0].keyword == "CYCLOPTS_TEST_APP_BAR_BAR_BUZZ_BUZZ"
    assert ac[2].tokens[0].value == "100"
    assert ac[2].tokens[0].source == "env"
    assert ac[2].tokens[0].index == 0
    assert ac[2].tokens[0].keys == ()


def test_config_env_kwargs(app, assert_parse_args, monkeypatch):
    @app.default
    def default(a: str, **kwargs):
        pass

    monkeypatch.setenv("CYCLOPTS_TEST_APP_TWO_WORDS", "test value")
    app.config = Env("CYCLOPTS_TEST_APP_")

    assert_parse_args(default, "a_value", a="a_value", two_words="test value")


def test_config_env_list_of_dataclass_error_names_parameter(app, monkeypatch):
    """An error inside an env-sourced list element names the real parameter, not a placeholder."""
    from cyclopts import MissingArgumentError

    @dataclass
    class Server:
        host: str
        port: int = 80

    app.config = Env("CYCLOPTS_TEST_APP_", command=False)

    @app.default
    def main(servers: list[Server]):
        return servers

    monkeypatch.setenv("CYCLOPTS_TEST_APP_SERVERS", '{"port":1}')
    with pytest.raises(MissingArgumentError) as e:
        app([], exit_on_error=False, print_error=False)

    assert e.value.argument is not None
    assert e.value.argument.name == "--servers.host"


@pytest.mark.parametrize(
    "env_value, expected",
    [
        ("[1, 2]", [1, 2]),
        ("1 2", [1, 2]),
    ],
)
def test_config_env_json_list_with_spaces(app, monkeypatch, env_value, expected):
    """A JSON value containing whitespace is one token, matching ``Parameter(env_var=...)``."""
    app.config = Env("CYCLOPTS_TEST_APP_", command=False)

    @app.default
    def main(bar: list[int]):
        return bar

    monkeypatch.setenv("CYCLOPTS_TEST_APP_BAR", env_value)
    assert app([], result_action="return_value") == expected


def test_config_env_json_dict_in_list_with_spaces(app, monkeypatch):
    @dataclass
    class Server:
        host: str
        port: int = 80

    app.config = Env("CYCLOPTS_TEST_APP_", command=False)

    @app.default
    def main(servers: list[Server]):
        return servers

    monkeypatch.setenv("CYCLOPTS_TEST_APP_SERVERS", '{"host": "a", "port": 1}')
    assert app([], result_action="return_value") == [Server("a", 1)]


def test_config_env_split_documented_signature(app, assert_parse_args, monkeypatch):
    """``config.Env`` calls a custom ``env_var_split`` with only the documented ``(type_, val)``."""

    def split_on_comma(type_, val):
        return val.split(",")

    @app.default
    def default(*, values: Annotated[list[str], Parameter(env_var_split=split_on_comma)]):
        pass

    monkeypatch.setenv("CYCLOPTS_TEST_APP_VALUES", "one,two")
    app.config = Env("CYCLOPTS_TEST_APP_")

    assert_parse_args(default, "", values=["one", "two"])


@pytest.mark.parametrize(
    "name, value, expected",
    [
        ("NO_COLOR", "1", (False, ["a"])),
        ("NO_COLOR", "true", (False, ["a"])),
        ("NO_COLOR", "false", (True, ["a"])),
        ("EMPTY_ITEMS", "true", (True, [])),
        ("EMPTY_ITEMS", "false", (True, ["a"])),
    ],
)
def test_config_env_negative_name(app, monkeypatch, name, value, expected):
    """A negative name's value has the same meaning as on the CLI, e.g. ``--no-color=true``."""

    @app.default
    def main(*, color: bool = True, items: list[str] = ["a"]):  # noqa: B006
        return color, items

    monkeypatch.setenv(f"CYCLOPTS_TEST_APP_{name}", value)
    app.config = Env("CYCLOPTS_TEST_APP_")

    assert app([], exit_on_error=False, result_action="return_value") == expected
