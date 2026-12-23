from dataclasses import dataclass
from typing import Annotated

import pytest

from cyclopts import Parameter
from cyclopts.config import Dict
from cyclopts.exceptions import RepeatArgumentError, UnknownOptionError


@pytest.mark.parametrize(
    "hint, cmd, expected",
    [
        (bool, "--no-cache", {"cache": False}),
        (bool, "--no_cache", {"cache": False}),
        (bool, "--no-cache=false", {"cache": True}),
        (bool, "--no-no-cache", {"no-cache": False}),
        (bool, "--no --notify", {"no": True, "notify": True}),
        (bool, "--no-", {"no-": True}),
        (bool, "-no-a", {"no-a": True}),
        (list[bool], "--a --no-a", {"a": [True, False]}),
        (int, "--no-a 3", {"no-a": 3}),
        (Annotated[bool, Parameter(negative=())], "--no-cache", {"no-cache": True}),
        (Annotated[bool, Parameter(negative_bool=())], "--no-cache", {"no-cache": True}),
        (Annotated[bool, Parameter(negative="--off")], "--off --no-a", {"off": True, "no-a": True}),
        (Annotated[bool, Parameter(negative_bool="disable-")], "--disable-a --no-b", {"a": False, "no-b": True}),
        (Annotated[bool, Parameter(negative_bool=("no-", "no-no-"))], "--no-no-a", {"a": False}),
    ],
)
def test_kwargs_negative_key(app, hint, cmd, expected):
    @app.default
    def main(**kwargs: hint):  # pyright: ignore
        return kwargs

    assert app(cmd, exit_on_error=False) == expected


@pytest.mark.parametrize(
    "hint, cmd, expected",
    [
        (dict[str, bool], "--d.no-a", {"a": False}),
        (dict[str, Annotated[bool, Parameter(negative=())]], "--d.no-a", {"no-a": True}),
        (Annotated[dict[str, bool], Parameter(negative=())], "--d.no-a", {"no-a": True}),
        (dict[str, Annotated[bool, Parameter(negative_bool="disable-")]], "--d.disable-a", {"a": False}),
        (
            Annotated[dict[str, Annotated[bool, Parameter(negative_bool="off-")]], Parameter(negative_bool="disable-")],
            "--d.off-a --d.disable-b",
            {"a": False, "disable-b": True},
        ),
    ],
)
def test_dict_negative_key(app, hint, cmd, expected):
    @app.default
    def main(*, d: hint):  # pyright: ignore
        return d

    assert app(cmd, exit_on_error=False) == expected


def test_negative_key_repeat(app):
    @app.default
    def main(**kwargs: bool):
        pass

    with pytest.raises(RepeatArgumentError):
        app("--cache --no-cache", exit_on_error=False, print_error=False)


@pytest.mark.parametrize("cmd", ["--no-count", "--no-use-cache", "--no-cache", "--use-cache --no-cache", "-n 5 --no-n"])
def test_negative_key_of_named_parameter(app, cmd):
    """``**kwargs`` must not set a named parameter via its CLI name or python name."""

    @app.default
    def main(
        *,
        count: int = 1,
        cache: Annotated[bool, Parameter(name="--use-cache", negative=())] = True,
        n: Annotated[int, Parameter(name="-n")] = 0,
        **kwargs: bool,
    ):
        pass

    with pytest.raises(UnknownOptionError):
        app(cmd, exit_on_error=False, print_error=False)


def test_negative_key_shared_with_nested_field(app):
    """Only root-level parameters share a namespace with ``**kwargs``."""

    @dataclass
    class Config:
        cache: bool = True

    @app.default
    def main(*, config: Config | None = None, **kwargs: bool):
        return config, kwargs

    assert app("--no-cache", exit_on_error=False) == (None, {"cache": False})


def test_negative_key_named_like_var_keyword(app):
    @app.default
    def main(**kwargs: bool):
        return kwargs

    assert app("--no-kwargs", exit_on_error=False) == {"kwargs": False}


def test_config_negative_key_is_literal(app):
    app.config = Dict({"no-cache": True})

    @app.default
    def main(**kwargs: bool):
        return kwargs

    assert app([], exit_on_error=False) == {"no-cache": True}


@pytest.mark.parametrize(
    "hint, expected",
    [
        (bool, ("--no-[KEYWORD]",)),
        (list[bool], ("--no-[KEYWORD]",)),
        (Annotated[bool, Parameter(negative_bool=("no-", "disable-"))], ("--no-[KEYWORD]", "--disable-[KEYWORD]")),
        (Annotated[bool, Parameter(negative_alias="-n")], ("--no-[KEYWORD]",)),
        (Annotated[bool, Parameter(name="--[FEATURE]")], ("--no-[FEATURE]",)),
        (Annotated[bool, Parameter(negative=())], ()),
        (Annotated[bool, Parameter(negative="--off")], ()),
        (bool | None, ()),
        (list[int], ()),
    ],
)
def test_kwargs_negatives(app, hint, expected):
    """The advertised negatives are the ones that parse."""

    @app.default
    def main(**kwargs: hint):  # pyright: ignore
        pass

    (argument,) = app.assemble_argument_collection()
    assert argument.negatives == expected
