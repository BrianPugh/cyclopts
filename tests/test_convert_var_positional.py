"""Opaque classes (no field-infos) whose ``__init__`` takes ``*args`` are built from a single token."""

import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Any, NewType, Optional, TypeVar, Union, Unpack

import pytest

from cyclopts import CoercionError, Parameter
from cyclopts._convert import convert


def _make_class(annotation):
    class VarArgs:
        def __init__(self, *args):
            self.args = args

    VarArgs.__init__.__annotations__["args"] = annotation
    return VarArgs


@pytest.mark.parametrize(
    "annotation, token, expected",
    [
        (int, "5", 5),
        (Unpack[tuple[int, ...]], "5", 5),
        (Optional[int], "5", 5),  # noqa: UP045
        (Annotated[int, "meta"], "5", 5),
        (NewType("UserId", int), "5", 5),
        (TypeVar("BoundInt", bound=int), "5", 5),
        (bool, "false", False),
        (float, "1.5", 1.5),
        (Decimal, "1.5", Decimal("1.5")),
        (complex, "1+2j", 1 + 2j),
        (bytes, "abc", b"abc"),
        (bytearray, "abc", bytearray(b"abc")),
        (date, "2026-01-02", date(2026, 1, 2)),
        (datetime, "2026-01-02T03:04:05", datetime(2026, 1, 2, 3, 4, 5)),
        (time, "03:04:05", time(3, 4, 5)),
        (timedelta, "1h30m", timedelta(hours=1, minutes=30)),
        (timezone, "+01:00", timezone(timedelta(hours=1))),
    ],
)
def test_var_positional_scalar_annotation(annotation, token, expected):
    cls = _make_class(annotation)
    res = convert(cls, [token])
    assert isinstance(res, cls)
    assert res.args == (expected,)
    assert type(res.args[0]) is type(expected)


def test_var_positional_star_tuple_syntax():
    class StarTuple:
        def __init__(self, *args: *tuple[int, ...]):
            self.args = args

    res = convert(StarTuple, ["5"])
    assert isinstance(res, StarTuple)
    assert res.args == (5,)


@pytest.mark.parametrize(
    "annotation",
    [
        Unpack[tuple[int, str]],
        list[int],
        tuple[int, int],
        Iterable[str],
        Union[Sequence[str], str],  # noqa: UP007
        Union[int, str],  # noqa: UP007
        os.PathLike[str],
        Union[os.PathLike[str], str],  # noqa: UP007
        Any,
        str,
    ],
)
def test_var_positional_other_annotation_receives_str(annotation):
    """Only simple scalar annotations are applied; anything else receives the token unchanged."""
    cls = _make_class(annotation)
    res = convert(cls, ["s3://bucket/key"])
    assert isinstance(res, cls)
    assert res.args == ("s3://bucket/key",)


def test_var_positional_unannotated_receives_str():
    class Unannotated:
        def __init__(self, *args):
            self.args = args

    res = convert(Unannotated, ["5"])
    assert isinstance(res, Unannotated)
    assert res.args == ("5",)


@pytest.mark.parametrize("annotation", ["LocalVarArgs", "list[", "1/0"])
def test_var_positional_unresolvable_annotation_receives_str(annotation):
    """A fieldless dataclass doesn't resolve ``__init__``'s annotations up front, so failures surface here."""

    @dataclass(init=False)
    class LocalVarArgs:
        def __init__(self, *args):
            self.args = args

    LocalVarArgs.__init__.__annotations__["args"] = annotation

    res = convert(LocalVarArgs, ["5"])
    assert isinstance(res, LocalVarArgs)
    assert res.args == ("5",)


def test_var_positional_after_positional_parameter_receives_str():
    """The token goes to the leading parameter, so the ``*args`` annotation doesn't apply to it."""

    @dataclass(init=False)
    class Leading:
        def __init__(self, name: str, *rest: int):
            self.name = name
            self.rest = rest

    res = convert(Leading, ["abc"])
    assert isinstance(res, Leading)
    assert res.name == "abc"
    assert res.rest == ()


def test_var_positional_inherited_init():
    class Base:
        def __init__(self, *args: int):
            self.args = args

    class Child(Base):
        pass

    res = convert(Child, ["5"])
    assert isinstance(res, Child)
    assert res.args == (5,)


@pytest.mark.parametrize("scalar", [int, Decimal])
def test_var_positional_invalid_value_names_class(app, scalar):
    cls = _make_class(scalar)

    @app.default
    def main(x: cls):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CoercionError) as e:
        app(["abc"], exit_on_error=False)

    assert e.value.target_type is cls


def test_var_positional_union_falls_through(app):
    """A token the ``*args`` scalar rejects moves on to the next union member."""
    cls = _make_class(int)

    @app.default
    def main(x: cls | str):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app(["abc"]) == "abc"
    res = app(["5"])
    assert isinstance(res, cls)
    assert res.args == (5,)


def test_var_positional_explicit_converter_receives_token(app):
    cls = _make_class(int)

    def converter(type_, tokens):
        return type_(tokens[0].value)

    @app.default
    def main(x: Annotated[cls, Parameter(converter=converter)]):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app(["5"]).args == ("5",)


def test_var_positional_init_error_propagates():
    """A ``TypeError`` raised by the class itself isn't converted into a ``CoercionError``."""

    class Strict:
        def __init__(self, *args: int):
            raise TypeError("boom")

    with pytest.raises(TypeError, match="boom"):
        convert(Strict, ["5"])
