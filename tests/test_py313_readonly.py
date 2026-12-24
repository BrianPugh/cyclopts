from typing import Annotated, NotRequired, ReadOnly, Required, TypedDict  # pyright: ignore[reportAttributeAccessIssue]

import pytest

from cyclopts import MissingArgumentError, Parameter


def test_coerce_readonly(convert):
    assert convert(ReadOnly[int], ["3"]) == 3


def test_typed_dict_readonly(app, assert_parse_args):
    class MyDict(TypedDict):
        a: ReadOnly[int]

    @app.default
    def default(d: MyDict):
        pass

    assert_parse_args(default, "--d.a 7", {"a": 7})


def test_typed_dict_readonly_not_required(app, assert_parse_args):
    class MyDict(TypedDict):
        a: ReadOnly[NotRequired[int]]
        b: NotRequired[ReadOnly[int]]
        c: int

    @app.default
    def default(d: MyDict):
        pass

    assert_parse_args(default, "--d.c 1", {"c": 1})


def test_typed_dict_readonly_required(app):
    class MyDict(TypedDict, total=False):
        a: ReadOnly[Required[int]]
        b: int

    @app.default
    def default(d: MyDict):
        pass

    with pytest.raises(MissingArgumentError):
        app("--d.b 1", exit_on_error=False)


def test_typed_dict_nested_qualifiers_wrapping_annotated(app, assert_parse_args):
    class MyDict(TypedDict):
        a: ReadOnly[NotRequired[Annotated[int, Parameter(name="renamed")]]]

    @app.default
    def default(d: MyDict):
        pass

    assert_parse_args(default, "--d.renamed 7", {"a": 7})
