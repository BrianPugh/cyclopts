from typing import Annotated

import pytest

from cyclopts import Parameter
from cyclopts.exceptions import CoercionError


class OneToken:
    def __init__(self, value: int):
        self.value = value

    def __eq__(self, other):
        return self.value == other.value


def test_custom_type_one_token_implicit_convert(app):
    @app.default
    def default(value: OneToken):
        return value

    res = app("5")
    assert res == OneToken(5)


def test_custom_type_one_token_explicit_convert(app):
    def converter(type_, tokens):
        assert len(tokens) == 1
        return type_(int(tokens[0].value) + 10)

    @app.default
    def default(value: Annotated[OneToken, Parameter(converter=converter)]):
        return value

    res = app("5")
    assert res == OneToken(15)


def test_type_hint_does_not_become_str(app):
    def default(value: type[int]):
        return value

    app.default(default)

    with pytest.raises(CoercionError):
        app("int", exit_on_error=False, print_error=False)


def test_bare_type_hint_does_not_become_str(app):
    def default(value: type):
        return value

    app.default(default)

    with pytest.raises(CoercionError):
        app("int", exit_on_error=False, print_error=False)


def test_type_hint_in_union_falls_back_to_str(app):
    def default(value: type[int] | str = "a"):
        return value

    app.default(default)

    assert app("abc") == "abc"


def test_optional_type_hint_none(app):
    def default(value: type[int] | None = None):
        return value

    app.default(default)

    assert app("--value=none") is None


def test_custom_converter_for_type_hint(app):
    def converter(type_, tokens):
        return {"int": int, "str": str}[tokens[0].value]

    def default(value: Annotated[type, Parameter(converter=converter)]):
        return value

    app.default(default)

    assert app("int") is int
