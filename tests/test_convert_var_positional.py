"""Opaque classes (no field-infos) whose ``__init__`` takes ``*args`` are built from a single token."""

import os
from collections.abc import Hashable, Iterable, Sequence
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Optional, Protocol, Self, Union, Unpack

import pytest

from cyclopts import CoercionError, Parameter
from cyclopts._convert import convert


def _make_class(annotation):
    class VarArgs:
        def __init__(self, *args):
            self.args = args

    VarArgs.__init__.__annotations__["args"] = annotation
    return VarArgs


class SelfRefOrStr:
    def __init__(self, *args: Union["SelfRefOrStr", str]):  # noqa: UP007
        self.args = args


class OptionalSelfRef:
    def __init__(self, *args: Optional["OptionalSelfRef"]):  # noqa: UP045
        self.args = args


class TypingSelfRef:
    def __init__(self, *args: Self):
        self.args = args


class MutualRefA:
    def __init__(self, *args: "MutualRefB"):
        self.args = args


class MutualRefB:
    def __init__(self, *args: MutualRefA):
        self.args = args


class NotRuntimeCheckable(Protocol):
    def method(self) -> None: ...


@pytest.mark.parametrize(
    "annotation, token, expected",
    [
        (int, "5", 5),
        (Unpack[tuple[int, ...]], "5", 5),
        (Optional[int], "5", 5),  # noqa: UP045
        (Annotated[int, "meta"], "5", 5),
        (bool, "false", False),
        (float, "1.5", 1.5),
        (Decimal, "1.5", Decimal("1.5")),
        (date, "2026-01-02", date(2026, 1, 2)),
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
        Hashable,
        NotRuntimeCheckable,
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


@pytest.mark.parametrize("cls", [SelfRefOrStr, OptionalSelfRef, TypingSelfRef, MutualRefA])
def test_var_positional_class_reference_receives_str(cls):
    res = convert(cls, ["5"])
    assert isinstance(res, cls)
    assert vars(res) == {"args": ("5",)}


def test_var_positional_unannotated_receives_str():
    class Unannotated:
        def __init__(self, *args):
            self.args = args

    res = convert(Unannotated, ["5"])
    assert isinstance(res, Unannotated)
    assert res.args == ("5",)


def test_var_positional_invalid_value_names_class(app):
    cls = _make_class(int)

    @app.default
    def main(x: cls):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CoercionError) as e:
        app(["abc"], exit_on_error=False)

    assert e.value.target_type is cls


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
