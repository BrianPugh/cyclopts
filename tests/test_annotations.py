import collections.abc
import inspect
import typing
from collections import deque, namedtuple
from collections.abc import Iterable, Sequence
from enum import Enum, IntEnum
from pathlib import Path
from typing import Annotated, Any, Literal, NewType, Optional, Union

import pytest

from cyclopts import Parameter
from cyclopts._convert import convert
from cyclopts.annotations import (
    contains_hint,
    get_choices_from_hint,
    get_hint_name,
    is_bool_flag,
    is_iterable_type,
    resolve,
)
from cyclopts.utils import default_name_transform


def test_resolve_annotated():
    type_ = Annotated[Literal["foo", "bar"], "fizz"]
    res = resolve(type_)
    assert res == Literal["foo", "bar"]


def test_resolve_empty():
    res = resolve(inspect.Parameter.empty)
    assert res is str


def test_get_hint_name_string():
    assert get_hint_name("str") == "str"


def test_get_hint_name_any():
    assert get_hint_name(Any) == "Any"


def test_get_hint_name_union():
    assert get_hint_name(Union[int, str]) == "int|str"


def test_get_hint_name_class_with_name():
    class TestClass:
        pass

    assert get_hint_name(TestClass) == "TestClass"


def test_get_hint_name_typing_with_name():
    assert get_hint_name(list) == "list"


def test_get_hint_name_generic_type():
    assert get_hint_name(list[int]) == "list[int]"


def test_get_hint_name_nested_generic_type():
    assert get_hint_name(dict[str, list[int]]) == "dict[str, list[int]]"


def test_get_hint_name_optional_type():
    assert get_hint_name(Optional[int]) == "int|None"


def test_get_hint_name_namedtuple():
    TestTuple = namedtuple("TestTuple", ["field1", "field2"])
    assert get_hint_name(TestTuple) == "TestTuple"


def test_get_hint_name_complex_union():
    complex_type = Union[int, str, list[dict[str, Any]]]
    assert get_hint_name(complex_type) == "int|str|list[dict[str, Any]]"


def test_get_hint_name_fallback_str():
    class NoNameClass:
        def __str__(self):
            return "NoNameClass"

    assert get_hint_name(NoNameClass()) == "NoNameClass"


class CustomStr(str):
    """Dummy subclass of ``str``."""


@pytest.mark.parametrize(
    "hint,target_type,expected",
    [
        (str, str, True),
        (CustomStr, str, True),
        (Union[int, str], str, True),
        (Annotated[int | str, 1], str, True),
        (Annotated[Annotated[int, 1] | Annotated[str, 1], 1], str, True),
        (int, str, False),
    ],
)
def test_contains_hint(hint, target_type, expected):
    assert contains_hint(hint, target_type) == expected


@pytest.mark.parametrize(
    "hint,expected",
    [
        # Basic collection types
        (list[str], True),
        (set[int], True),
        (tuple[str, ...], True),
        (frozenset[str], True),
        # Abstract collection types
        (Sequence[str], True),
        (Iterable[str], True),
        # Annotated wrappers
        (Annotated[list[str], "metadata"], True),
        # Optional wrappers
        (Optional[list[str]], True),
        # Nested Annotated inside collection
        (list[Annotated[Path, "metadata"]], True),
        # Non-iterable types
        (str, False),
        (int, False),
        (Path, False),
        (dict[str, str], True),
        (Annotated[str, "metadata"], False),
        (Optional[str], False),
    ],
)
def test_is_iterable_type(hint, expected):
    assert is_iterable_type(hint) == expected


_FlagBool = NewType("_FlagBool", bool)


@pytest.mark.parametrize(
    "hint,expected",
    [
        (bool, True),
        (Annotated[bool, "meta"], True),
        (_FlagBool, True),
        (list[bool], True),
        (typing.List[bool], True),  # noqa: UP006
        (tuple[bool, ...], True),
        (typing.Tuple[bool, ...], True),  # noqa: UP006
        (deque[bool], True),
        (typing.Deque[bool], True),  # noqa: UP006
        (collections.abc.Iterable[bool], True),
        (typing.Iterable[bool], True),
        (collections.abc.Sequence[bool], True),
        (typing.Sequence[bool], True),
        (collections.abc.MutableSequence[bool], True),
        (typing.MutableSequence[bool], True),
        (collections.abc.Collection[bool], True),
        (typing.Collection[bool], True),
        (collections.abc.Reversible[bool], True),
        (typing.Reversible[bool], True),
        (set[bool], True),
        (typing.Set[bool], True),  # noqa: UP006
        (frozenset[bool], True),
        (typing.FrozenSet[bool], True),  # noqa: UP006
        (collections.abc.Set[bool], True),
        (typing.AbstractSet[bool], True),
        (collections.abc.MutableSet[bool], True),
        (typing.MutableSet[bool], True),
        (list[Annotated[bool, "meta"]], True),
        (list[_FlagBool], True),
        (list[Annotated[bool, Parameter(n_tokens=0)]], True),
        (list[Annotated[bool, Parameter(n_tokens=1)]], False),
        (tuple[Annotated[bool, Parameter(n_tokens=1)], ...], False),
        (str, False),
        (int, False),
        (float, False),
        (None, False),
        (type(None), False),
        (bool | None, False),
        (list[bool | None], False),
        (tuple[bool], False),
        (tuple[bool, bool], False),
        (tuple[bool, int], False),
        (list[int], False),
        (list, False),
        (typing.List, False),  # noqa: UP006
        (Sequence, False),
        (typing.Sequence, False),
        (dict[str, bool], False),
        (collections.abc.Mapping[str, bool], False),
    ],
)
def test_is_bool_flag(hint, expected):
    assert is_bool_flag(hint) == expected


def test_get_annotated_discriminator_rejects_non_annotated():
    from cyclopts.annotations import get_annotated_discriminator

    class Decoy:
        discriminator = "type"

    assert get_annotated_discriminator(list[Decoy]) is None
    assert get_annotated_discriminator(int) is None


def test_get_annotated_discriminator_positive():
    from types import SimpleNamespace

    from cyclopts.annotations import get_annotated_discriminator

    assert get_annotated_discriminator(Annotated[int, SimpleNamespace(discriminator="type")]) == "type"


def test_get_choices_from_hint_abstract_collections():
    """Abstract collections normalize to concrete containers, so their ``Literal`` element's choices must survive."""
    from collections.abc import Collection, MutableSequence, MutableSet, Set

    choice = Literal["fizz", "buzz"]
    hints = [
        list[choice],
        set[choice],
        Collection[choice],
        MutableSequence[choice],
        Set[choice],
        MutableSet[choice],
    ]
    for hint in hints:
        assert get_choices_from_hint(hint, name_transform=lambda x: x) == ["fizz", "buzz"], hint


def test_get_choices_from_hint_literal_enum_member():
    """An enum member inside a ``Literal`` is listed by its transformed name, the spelling the converter accepts."""

    class Color(Enum):
        DARK_RED = 1

    class Level(IntEnum):
        HIGH = 20

    hint = Literal[Color.DARK_RED, Level.HIGH, "Off"]
    choices = get_choices_from_hint(hint, name_transform=default_name_transform)
    assert choices == ["dark-red", "high", "Off"]
    assert [convert(hint, [choice]) for choice in choices] == [Color.DARK_RED, Level.HIGH, "Off"]
