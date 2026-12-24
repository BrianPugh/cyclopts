"""User-defined generic classes (``typing.Generic``) as parameter types."""

from dataclasses import dataclass, field
from typing import IO, Annotated, Generic, NamedTuple, NotRequired, Required, TypedDict, TypeVar

import attrs
import pytest

from cyclopts import Parameter
from cyclopts.argument import ArgumentCollection
from cyclopts.config import Dict
from cyclopts.exceptions import CoercionError, MissingArgumentError

T = TypeVar("T")
K = TypeVar("K")


@dataclass
class DataclassBox(Generic[T]):
    item: T
    items: list[T] = field(default_factory=list)
    size: int = 0


@attrs.define
class AttrsBox(Generic[T]):
    item: T
    items: list[T] = attrs.field(factory=list)
    size: int = 0


class NamedTupleBox(NamedTuple, Generic[T]):
    item: T
    items: list[T] = []
    size: int = 0


class PlainBox(Generic[T]):
    def __init__(self, item: T, items: list[T] | None = None, size: int = 0):
        self.item = item
        self.items = items or []
        self.size = size

    def __eq__(self, other):
        return (self.item, self.items, self.size) == (other.item, other.items, other.size)


class TypedDictBox(TypedDict, Generic[T]):
    item: Required[T]
    items: NotRequired[list[T]]


class IntBox(DataclassBox[int]):
    pass


@dataclass
class ListBox(DataclassBox[list[T]], Generic[T]):
    """Binds the base's ``T`` to a type that uses its own, different ``T``."""

    extra: T | None = None


@dataclass
class Pair(Generic[T, K]):
    first: T
    second: K


@dataclass
class SwappedPair(Pair[K, T], Generic[T, K]):
    pass


@dataclass
class StrOverride(DataclassBox[int]):
    item: str  # pyright: ignore[reportIncompatibleVariableOverride]


BOXES = [DataclassBox, AttrsBox, NamedTupleBox, PlainBox]


@pytest.mark.parametrize("box", BOXES)
@pytest.mark.parametrize(
    "tokens",
    [
        "--box.item 1 --box.items 2 --box.items 3 --box.size 4",
        """--box '{"item": 1, "items": [2, 3], "size": 4}'""",
    ],
)
def test_generic_class(app, box, tokens):
    @app.default
    def main(*, box: box[int]):  # pyright: ignore
        return box

    assert app(tokens, exit_on_error=False, result_action="return_value") == box(1, [2, 3], 4)


@pytest.mark.parametrize("box", BOXES)
def test_generic_class_positional(app, box):
    @app.default
    def main(box: box[int]):  # pyright: ignore
        return box

    assert app("1", exit_on_error=False, result_action="return_value") == box(1)


def test_generic_typed_dict(app):
    @app.default
    def main(*, box: TypedDictBox[int]):
        return box

    assert app("--box.item 1 --box.items 2", exit_on_error=False, result_action="return_value") == {
        "item": 1,
        "items": [2],
    }
    with pytest.raises(MissingArgumentError):
        app("--box.items 2", exit_on_error=False, print_error=False)


@pytest.mark.parametrize(
    "hint, tokens, expected",
    [
        (IntBox, "--x.item 1 --x.items 2", IntBox(1, [2])),
        (ListBox[int], "--x.item 1 --x.item 2 --x.extra 3", ListBox([1, 2], extra=3)),
        (SwappedPair[int, str], "--x.first 1 --x.second 2", SwappedPair("1", 2)),
        (StrOverride, "--x.item 1 --x.items 2", StrOverride("1", [2])),
        (DataclassBox[DataclassBox[int]], "--x.item.item 1", DataclassBox(DataclassBox(1))),
        (DataclassBox[int] | None, "--x.item 1", DataclassBox(1)),
        (Annotated[DataclassBox[int], Parameter(name="--y")], "--y.item 1", DataclassBox(1)),
        (Annotated[DataclassBox[int], Parameter(accepts_keys=True)], "--x.item 1", DataclassBox(1)),
        (list[DataclassBox[int]], """--x '{"item": 1}' --x '{"item": 2}'""", [DataclassBox(1), DataclassBox(2)]),
        (DataclassBox, "--x.item 1", DataclassBox("1")),
    ],
)
def test_generic_class_type_arguments(app, hint, tokens, expected):
    @app.default
    def main(*, x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app(tokens, exit_on_error=False, result_action="return_value") == expected


def test_generic_class_invalid_value(app):
    @app.default
    def main(*, box: DataclassBox[int]):
        pass

    with pytest.raises(CoercionError) as e:
        app("--box.item foo", exit_on_error=False, print_error=False)
    assert str(e.value) == 'Invalid value for --box.item: unable to convert "foo" into int.'


def test_generic_class_missing_argument(app):
    @app.default
    def main(*, box: DataclassBox[int]):
        pass

    with pytest.raises(MissingArgumentError) as e:
        app("--box.size 1", exit_on_error=False, print_error=False)
    assert e.value.argument is not None
    assert e.value.argument.name == "--box.item"


def test_generic_class_config(app):
    app.config = Dict({"box": {"item": 1, "items": [2]}})

    @app.default
    def main(*, box: DataclassBox[int]):
        return box

    assert app([], exit_on_error=False, result_action="return_value") == DataclassBox(1, [2])


def test_stdlib_generic_class_has_no_fields():
    def main(*, x: IO[str]):
        pass

    assert [a.name for a in ArgumentCollection._from_callable(main)] == ["--x"]


def test_generic_class_unused_base_hints_are_not_resolved(app):
    """A base ``__init__`` with unresolvable hints doesn't matter if the subclass overrides it."""

    class Base(Generic[T]):
        def __init__(self, item: "Undefined"):  # pyright: ignore  # noqa: F821
            pass

    class Child(Base[int]):
        def __init__(self, value: int):
            self.value = value

    @app.default
    def main(*, x: Child):
        return x.value

    assert app("--x.value 1", exit_on_error=False, result_action="return_value") == 1
