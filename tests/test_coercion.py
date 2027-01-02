import inspect
import os
import re
import typing
from collections.abc import Collection as AbcCollection
from collections.abc import Container as AbcContainer
from collections.abc import Iterable, Sequence
from collections.abc import MutableSequence as AbcMutableSequence
from collections.abc import MutableSet as AbcMutableSet
from collections.abc import Reversible as AbcReversible
from collections.abc import Set as AbcSet
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from enum import Enum, StrEnum, auto
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Any, Final, Literal, LiteralString, Optional, TypeVar, Union
from unittest.mock import Mock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest

from cyclopts import CoercionError, Parameter, Token
from cyclopts._convert import convert, takes_scalar, token_count
from cyclopts.utils import default_name_transform

# Case variations of "none" and "null" strings that should be parsed as None
NONE_STRINGS = ["none", "null", "NONE", "NULL", "None", "Null"]


def _assert_tuple(expected, actual):
    assert type(actual) is tuple
    assert len(expected) == len(actual)
    for e, a in zip(expected, actual, strict=False):
        assert type(e) is type(a)
        assert e == a


def test_token_count_tuple_basic():
    assert (3, False) == token_count(tuple[int, int, int])


def test_token_count_tuple_no_inner_type():
    assert (1, True) == token_count(tuple)
    assert (1, True) == token_count(tuple)


def test_token_count_tuple_nested():
    assert (4, False) == token_count(tuple[tuple[int, int], int, int])


def test_token_count_tuple_ellipsis():
    assert (1, True) == token_count(tuple[int, ...])


def test_token_count_tuple_ellipsis_nested():
    assert (2, True) == token_count(tuple[tuple[int, int], ...])


def test_token_union():
    assert (1, False) == token_count(Union[None, int])


def test_token_count_standard():
    assert (1, False) == token_count(int)


def test_token_count_bool():
    assert (0, False) == token_count(bool)


def test_token_count_list():
    assert (1, True) == token_count(list[int])


def test_token_count_sequence():
    assert (1, True) == token_count(Sequence[int])
    assert (2, True) == token_count(Sequence[tuple[int, int]])


def test_token_count_list_generic():
    assert (1, True) == token_count(list)


def test_token_count_list_direct():
    assert (1, True) == token_count(list[int])  # pyright: ignore


def test_token_count_list_of_tuple():
    assert (3, True) == token_count(list[tuple[int, int, int]])


def test_token_count_list_of_tuple_nested():
    assert (4, True) == token_count(list[tuple[tuple[int, int], int, int]])


def test_token_count_iterable():
    assert (1, True) == token_count(Iterable[int])
    assert (2, True) == token_count(Iterable[tuple[int, int]])


def test_token_count_union():
    assert (1, False) == token_count(Union[int, str, float])


def test_token_count_union_multi_token():
    # Union with mixed token counts: first multi-token type (tc > 1) determines count
    # int has tc=1, tuple has tc=2. Tuple wins (left-to-right, stop at tc > 1).
    assert (2, False) == token_count(Union[int, tuple[int, int]])


def test_coerce_no_tokens():
    with pytest.raises(ValueError):
        convert(int, [])


def test_coerce_bool():
    assert True is convert(bool, ["true"])
    assert False is convert(bool, ["false"])


@pytest.mark.parametrize("input_string", [" true", "true ", "\ttrue\n"])
def test_coerce_bool_surrounding_whitespace(input_string):
    # Values sourced from env vars or config files may carry surrounding
    # whitespace, as already tolerated for date/time/timedelta.
    assert True is convert(bool, [input_string])
    assert False is convert(bool, [input_string.replace("true", "false")])


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_coerce_none(none_str):
    """Test that 'none' and 'null' strings are converted to None."""
    assert None is convert(type(None), [none_str])


@pytest.mark.parametrize("input_string", [" none", "null ", "\tnone\n"])
def test_coerce_none_surrounding_whitespace(input_string):
    assert None is convert(type(None), [input_string])
    assert None is convert(int | None, [input_string])


def test_coerce_none_error():
    """Test that invalid strings raise CoercionError for NoneType."""
    with pytest.raises(CoercionError):
        convert(type(None), ["foo"])
    with pytest.raises(CoercionError):
        convert(type(None), [""])


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_coerce_none_union_none_first(none_str):
    """Test that 'none'/'null' becomes None when None is before str in union."""
    assert None is convert(None | str, [none_str])
    assert None is convert(None | int | str, [none_str])


def test_coerce_none_union_str_first():
    """Test that 'none' stays as string when str is before None in union."""
    assert "none" == convert(str | None, ["none"])
    assert "none" == convert(int | str | None, ["none"])


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_coerce_none_union_int_none(none_str):
    """Test int | None: 'none'/'null' becomes None (int fails, None succeeds)."""
    assert None is convert(int | None, [none_str])


def test_coerce_error():
    with pytest.raises(CoercionError):
        convert(bool, ["foo"])


def test_coerce_int():
    assert 123 == convert(int, ["123"])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("30.0", 30),
        ("0.9", 1),
        ("1.49", 1),
        ("1.5", 2),
        ("2.5", 2),
        ("-0.5", 0),
        ("-1.5", -2),
    ],
)
def test_coerce_int_rounds_a_decimal(value, expected):
    assert expected == convert(int, [value])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("12345678901234567890.0", 12345678901234567890),
        ("9007199254740993.0e0", 9007199254740993),
    ],
)
def test_coerce_int_decimal_keeps_precision(value, expected):
    assert expected == convert(int, [value])


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("1e3", 1000),
        ("1E6", 1000000),
        ("-2e2", -200),
        ("+5e0", 5),
        ("15e-1", 2),
        ("12345678901234567890e0", 12345678901234567890),
    ],
)
def test_coerce_int_scientific_notation(value, expected):
    """An exponent without a decimal point is read like one with it ("1e3" like "1.0e3")."""
    assert expected == convert(int, [value])


@pytest.mark.parametrize("value", ["1.0.0", "a.b", "inf.", "nan.", "1.0e999999999999", "1e999999999999", "e", "1e"])
def test_coerce_int_invalid_decimal(value):
    with pytest.raises(CoercionError):
        convert(int, [value])


@pytest.mark.parametrize(
    ("hint", "value"),
    [
        (int, "1.0e309"),
        (int, "-1.0e309"),
        (timedelta, "1000000000d"),
        (timedelta, "-1000000000d"),
    ],
)
def test_coerce_overflow(hint, value):
    with pytest.raises(CoercionError) as exc:
        convert(hint, [value])

    assert exc.value.target_type is hint
    assert exc.value.token is not None
    assert exc.value.token.value == value


@pytest.mark.parametrize(("hint", "value"), [(int, "1.0e309"), (timedelta, "1000000000d")])
def test_coerce_overflow_cli(app, hint, value):
    @app.default
    def main(*, limit: hint):  # pyright: ignore[reportInvalidTypeForm]
        pytest.fail("An overflowing value must not reach the command.")

    with pytest.raises(SystemExit) as exc:
        app([f"--limit={value}"], print_error=False)

    assert exc.value.code == 2


@pytest.mark.parametrize(("hint", "value"), [(Decimal, "abc"), (Decimal, "1/3"), (Decimal, ""), (Fraction, "3/0")])
def test_coerce_arithmetic_error(hint, value):
    # ``Decimal("abc")`` raises ``decimal.InvalidOperation`` and ``Fraction("3/0")`` raises ``ZeroDivisionError``,
    # neither of which is a ``ValueError``.
    with pytest.raises(CoercionError) as exc:
        convert(hint, [value])

    assert exc.value.target_type is hint
    assert exc.value.token is not None
    assert exc.value.token.value == value


@pytest.mark.parametrize(("hint", "value"), [(Decimal, "abc"), (Fraction, "3/0")])
def test_coerce_arithmetic_error_cli(app, hint, value):
    @app.default
    def main(*, price: hint):  # pyright: ignore[reportInvalidTypeForm]
        pytest.fail("An invalid value must not reach the command.")

    with pytest.raises(SystemExit) as exc:
        app([f"--price={value}"], print_error=False)

    assert exc.value.code == 2


@pytest.mark.parametrize(
    ("hint", "value", "expected"), [(Decimal, "1.50", Decimal("1.50")), (Fraction, "3/6", Fraction(1, 2))]
)
def test_coerce_decimal_fraction(hint, value, expected):
    assert convert(hint, [value]) == expected


def test_coerce_zoneinfo_surrounding_whitespace():
    try:
        expected = ZoneInfo("UTC")
    except ZoneInfoNotFoundError:
        pytest.skip("tzdata not available")
    assert expected == convert(ZoneInfo, [" UTC "])


def test_coerce_unknown_zoneinfo_key():
    with pytest.raises(CoercionError) as exc:
        convert(ZoneInfo, ["Not/AZone"])

    assert exc.value.target_type is ZoneInfo
    assert exc.value.token is not None
    assert exc.value.token.value == "Not/AZone"


def test_coerce_unknown_zoneinfo_key_cli(app):
    @app.default
    def main(*, tz: ZoneInfo):
        pytest.fail("An unknown time zone must not reach the command.")

    with pytest.raises(SystemExit) as exc:
        app(["--tz=Not/AZone"], print_error=False)

    assert exc.value.code == 2


@pytest.mark.parametrize("hint", [re.Pattern, re.Pattern[str], typing.Pattern, typing.Pattern[str]])
def test_coerce_re_pattern(hint):
    out = convert(hint, [r"v\d+"])
    assert out == re.compile(r"v\d+")


@pytest.mark.parametrize("hint", [re.Pattern[bytes], typing.Pattern[bytes]])
def test_coerce_re_pattern_bytes(hint):
    assert convert(hint, ["ab+"]) == re.compile(b"ab+")


@pytest.mark.parametrize("hint", [re.Pattern, re.Pattern[bytes], typing.Pattern, typing.Pattern[bytes]])
def test_coerce_re_pattern_invalid(hint):
    with pytest.raises(CoercionError) as exc:
        convert(hint, ["a("])

    assert exc.value.token is not None
    assert exc.value.token.value == "a("


@pytest.mark.parametrize("hint", [re.Pattern, typing.Pattern])
def test_coerce_re_pattern_cli(app, assert_parse_args, hint):
    @app.default
    def main(
        pattern: hint,  # pyright: ignore[reportInvalidTypeForm]
        *,
        only: Optional[hint] = None,  # pyright: ignore[reportInvalidTypeForm]
        exclude: list[hint] | None = None,  # pyright: ignore[reportInvalidTypeForm]
    ):
        pass

    assert_parse_args(
        main,
        "^a.*z$ --only=a --exclude=b+ --exclude=c?",
        re.compile("^a.*z$"),
        only=re.compile("a"),
        exclude=[re.compile("b+"), re.compile("c?")],
    )


def test_coerce_re_pattern_invalid_cli(app):
    @app.default
    def main(pattern: re.Pattern):
        pytest.fail("An invalid regex must not reach the command.")

    with pytest.raises(SystemExit) as exc:
        app(["a("], print_error=False)

    assert exc.value.code == 2


class _SubInt(int):
    pass


class _SubBytes(bytes):
    pass


class _SubBytearray(bytearray):
    pass


class _SubDate(date):
    pass


class _SubDatetime(datetime):
    pass


class _SubTimedelta(timedelta):
    pass


class _SubZoneInfo(ZoneInfo):
    pass


@pytest.mark.parametrize(
    ("hint", "value", "expected"),
    [
        (_SubInt, "0x10", 16),
        (_SubInt, "3.0", 3),
        (_SubBytes, "ab", b"ab"),
        (_SubBytearray, "ab", bytearray(b"ab")),
        (_SubDate, "2024-01-02", date(2024, 1, 2)),
        (_SubDatetime, "2024-01-02 10:30", datetime(2024, 1, 2, 10, 30)),
        (_SubTimedelta, "1h30m", timedelta(hours=1, minutes=30)),
        (_SubTimedelta, "-1h30m", timedelta(hours=-1, minutes=-30)),
    ],
)
def test_coerce_subclass_of_builtin_converter(hint, value, expected):
    actual = convert(hint, [value])
    assert type(actual) is hint
    assert actual == expected


def test_coerce_subclass_of_zoneinfo():
    try:
        ZoneInfo("UTC")
    except ZoneInfoNotFoundError:
        pytest.skip("No time zone database available (e.g. Windows without tzdata).")
    actual = convert(_SubZoneInfo, ["UTC"])
    assert isinstance(actual, _SubZoneInfo)
    assert type(actual) is _SubZoneInfo
    assert actual.key == "UTC"


def test_coerce_subclass_of_builtin_converter_aware_datetime():
    actual = convert(_SubDatetime, ["2024-01-02T10:30:00+02:00"])
    assert isinstance(actual, _SubDatetime)
    assert type(actual) is _SubDatetime
    assert actual == datetime.fromisoformat("2024-01-02T10:30:00+02:00")
    assert actual.utcoffset() == timedelta(hours=2)


def test_coerce_subclass_of_builtin_converter_validating_constructor():
    class Port(int):
        def __new__(cls, value):
            if not 0 < value < 65536:
                raise ValueError("out of range")
            return super().__new__(cls, value)

    assert convert(Port, ["0x50"]) == 80
    assert type(convert(Port, ["0x50"])) is Port
    with pytest.raises(CoercionError):
        convert(Port, ["0x0"])


def test_coerce_subclass_of_builtin_converter_bad_value():
    with pytest.raises(CoercionError):
        convert(_SubDatetime, ["not-a-date"])
    with pytest.raises(CoercionError):
        convert(_SubTimedelta, ["5sfoo"])


def test_coerce_subclass_of_builtin_converter_cli(app, assert_parse_args):
    @app.default
    def main(*, delay: _SubTimedelta, count: _SubInt):
        pass

    assert_parse_args(main, "--delay -1h30m --count 0x10", delay=timedelta(hours=-1, minutes=-30), count=16)


def test_coerce_structured_str_enum_field():
    class Color(StrEnum):
        RED = "red"
        BLUE = "blue"

    @dataclass
    class Shirt:
        color: Color

    actual = convert(list[Shirt], ["red"])
    assert actual == [Shirt(color=Color.RED)]
    assert type(actual[0].color) is Color
    assert convert(Shirt, ["blue"]) == Shirt(color=Color.BLUE)
    with pytest.raises(CoercionError):
        convert(list[Shirt], ["not-a-color"])


def test_coerce_structured_str_subclass_field():
    class Slug(str):
        def __new__(cls, value):
            if not value.islower():
                raise ValueError("slug must be lowercase")
            return super().__new__(cls, value)

    @dataclass
    class Post:
        slug: Slug
        title: str

    actual = convert(list[Post], ["hello", "Hi"])
    assert actual == [Post(slug=Slug("hello"), title="Hi")]
    assert type(actual[0].slug) is Slug
    assert type(actual[0].title) is str
    with pytest.raises(CoercionError):
        convert(list[Post], ["Hello", "Hi"])


def test_custom_converter_overflow():
    def converter(type_, value):
        raise OverflowError

    with pytest.raises(CoercionError) as exc:
        convert(int, ["123"], converter=converter)

    assert exc.value.target_type is int
    assert exc.value.token is not None
    assert exc.value.token.value == "123"


def test_custom_converter_unexpected_error():
    error = RuntimeError("implementation failure")

    def converter(type_, value):
        raise error

    with pytest.raises(RuntimeError) as exc:
        convert(int, ["123"], converter=converter)

    assert exc.value is error


def test_coerce_int_based():
    assert 255 == convert(int, ["0xff"])
    assert 15 == convert(int, ["0o17"])
    assert 5 == convert(int, ["0b101"])


def test_coerce_int_based_signed():
    # A leading sign must not defeat base-prefix detection; decimal already
    # accepts "-255", so the based branches should be consistent.
    assert -255 == convert(int, ["-0xff"])
    assert -15 == convert(int, ["-0o17"])
    assert -5 == convert(int, ["-0b101"])
    assert 255 == convert(int, ["+0xff"])


def test_coerce_annotated_int():
    assert [123, 456] == convert(Annotated[int, "foo"], ["123", "456"])
    assert [123, 456] == convert(Annotated[list[int], "foo"], ["123", "456"])


def test_coerce_optional_annotated_int():
    assert [123, 456] == convert(Optional[Annotated[int, "foo"]], ["123", "456"])
    assert [123, 456] == convert(Optional[Annotated[list[int], "foo"]], ["123", "456"])


def test_coerce_annotated_union_str_secondary_choice():
    assert 123 == convert(Union[None, int, str], ["123"])
    assert "foo" == convert(Union[None, int, str], ["foo"])

    with pytest.raises(CoercionError):
        convert(Union[None, int, float], ["invalid-choice"])


def test_coerce_annotated_nested_union_str_secondary_choice():
    assert 123 == convert(Union[None, int | str], ["123"])
    assert "foo" == convert(Union[None, int | str], ["foo"])


def test_coerce_annotated_union_int():
    assert 123 == convert(Annotated[None | int | float, "foo"], ["123"])
    assert [123, 456] == convert(Annotated[int, "foo"], ["123", "456"])
    assert [123, 456] == convert(Annotated[None | int | float, "foo"], ["123", "456"])


def test_coerce_enum():
    class SoftwareEnvironment(Enum):
        DEV = auto()
        STAGING = auto()
        PROD = auto()
        _PROD_OLD = (
            auto()
        )  # test that leading underscores are stripped and then hyphens can be used instead of underscores.

        DEVELOPMENT = DEV  # Tests that aliases resolve

    # tests case-insensitivity
    assert SoftwareEnvironment.STAGING == convert(SoftwareEnvironment, ["staging"])

    # tests underscore/hyphen support
    assert SoftwareEnvironment._PROD_OLD == convert(SoftwareEnvironment, ["prod_old"])
    assert SoftwareEnvironment._PROD_OLD == convert(SoftwareEnvironment, ["prod-old"])

    # Test aliases
    assert SoftwareEnvironment.DEV == convert(SoftwareEnvironment, ["development"])

    with pytest.raises(CoercionError):
        convert(SoftwareEnvironment, ["invalid-choice"])


def test_coerce_enum_surrounding_whitespace():
    class SoftwareEnvironment(Enum):
        DEV = auto()
        PROD = auto()

    assert SoftwareEnvironment.PROD == convert(SoftwareEnvironment, [" prod "])


def test_coerce_enum_invalid_choice():
    class GroupedConstants(Enum):
        FOO = auto()
        BAR = auto()

    assert_convert_coercion_error(
        GroupedConstants,
        ["invalid-choice"],
        msg='Invalid value "invalid-choice" for MOCKED_ARGUMENT_NAME. Choose from: "foo", "bar".',
    )


def test_coerce_enum_invalid_choice_name_transform():
    class SoftwareEnvironment(Enum):
        DEV_LOCAL = 1
        STAGING_US = 2
        PROD_WEST = 3

    assert_convert_coercion_error(
        SoftwareEnvironment,
        ["invalid"],
        msg='Invalid value "invalid" for MOCKED_ARGUMENT_NAME. Choose from: "dev-local", "staging-us", "prod-west".',
    )


def test_coerce_enum_invalid_choice_custom_name_transform():
    class SoftwareEnvironment(Enum):
        dev_local = 1
        staging_us = 2

    assert_convert_coercion_error(
        SoftwareEnvironment,
        ["invalid"],
        name_transform=str.upper,
        msg='Invalid value "invalid" for MOCKED_ARGUMENT_NAME. Choose from: "DEV_LOCAL", "STAGING_US".',
    )


def test_coerce_enum_names_differing_only_in_case():
    class Unit(Enum):
        min = "minute"
        MIN = "minimum"

    assert Unit.min == convert(Unit, ["min"])
    assert Unit.MIN == convert(Unit, ["MIN"])

    # Without an exact match, the first member is used.
    assert Unit.min == convert(Unit, ["Min"])


def test_coerce_tuple_basic_single():
    _assert_tuple((1,), convert(tuple[int], ["1"]))


def test_coerce_tuple_str_single():
    _assert_tuple(("foo",), convert(tuple[str], ["foo"]))


def test_coerce_tuple_basic_double():
    _assert_tuple((1, 2.0), convert(tuple[int, None | float | int], ["1", "2"]))


def test_coerce_tuple_typing_no_inner_types():
    _assert_tuple(("1", "2"), convert(tuple, ["1", "2"]))


def test_coerce_tuple_builtin_no_inner_types():
    _assert_tuple(("1", "2"), convert(tuple, ["1", "2"]))


def test_coerce_tuple_nested():
    _assert_tuple(
        (1, (2.0, "foo")),
        convert(tuple[int, tuple[float, None | str | int]], ["1", "2", "foo"]),
    )


def test_coerce_tuple_len_mismatch_underflow():
    with pytest.raises(CoercionError):
        convert(tuple[int, int], ["1"])


def test_coerce_tuple_len_mismatch_overflow():
    with pytest.raises(CoercionError):
        convert(tuple[int, int], ["1", "2", "3"])


def test_coerce_tuple_ellipsis_too_many_inner_types():
    with pytest.raises(ValueError):  # This is a ValueError because it happens prior to runtime.
        # Only 1 inner type annotation allowed
        convert(tuple[int, int, ...], ["1", "2"])  # pyright: ignore


def test_coerce_tuple_ellipsis_non_divisible():
    with pytest.raises(CoercionError):
        convert(tuple[tuple[int, int], ...], ["1", "2", "3"])


def test_coerce_list():
    assert [123, 456] == convert(int, ["123", "456"])
    assert [123, 456] == convert(list[int], ["123", "456"])
    assert [123] == convert(list[int], ["123"])


def test_coerce_list_of_tuple_str_single_1():
    res = convert(list[tuple[str]], ["foo"])
    assert isinstance(res, list)
    assert len(res) == 1
    _assert_tuple(("foo",), res[0])


def test_coerce_list_of_tuple_str_single_2():
    res = convert(list[tuple[str]], ["foo", "bar"])
    assert isinstance(res, list)
    assert len(res) == 2
    _assert_tuple(("foo",), res[0])
    _assert_tuple(("bar",), res[1])


@pytest.mark.parametrize("type_", [list[tuple[int, int]], set[tuple[int, int]], list[tuple[int, int]] | None])
def test_coerce_list_of_tuple_non_divisible(type_):
    """Leftover tokens are an error, like they are for ``tuple[tuple[int, int], ...]``."""
    with pytest.raises(CoercionError, match="expected multiple of 2 but got 3"):
        convert(type_, ["1", "2", "3"])


def test_coerce_bare_list():
    # Implicit element type: str
    assert ["123", "456"] == convert(list, ["123", "456"])


def test_coerce_iterable():
    assert [123, 456] == convert(Iterable[int], ["123", "456"])
    assert [123] == convert(Iterable[int], ["123"])


def test_coerce_set():
    assert {"123", "456"} == convert(set[str], ["123", "456"])
    assert {123, 456} == convert(set[int | str], ["123", "456"])


def test_coerce_frozenset():
    assert frozenset({"123", "456"}) == convert(frozenset[str], ["123", "456"])
    assert frozenset({123, 456}) == convert(frozenset[int | str], ["123", "456"])


@pytest.mark.parametrize(
    "hint,expected",
    [
        (AbcSet[str], {"123", "456"}),
        (AbcMutableSet[str], {"123", "456"}),
        (AbcMutableSequence[str], ["123", "456"]),
        (AbcCollection[str], ["123", "456"]),
        (AbcReversible[str], ["123", "456"]),
        (AbcSet, {"123", "456"}),
        (AbcMutableSet, {"123", "456"}),
        (AbcMutableSequence, ["123", "456"]),
        (AbcCollection, ["123", "456"]),
        (AbcReversible, ["123", "456"]),
    ],
)
def test_coerce_abstract_collection_types(hint, expected):
    """Test that collections.abc abstract types are supported (issue #702).

    Tests both parameterized types (e.g., Set[str]) and bare types (e.g., Set).
    Bare abstract types should default to [str] like bare concrete types do.
    """
    result = convert(hint, ["123", "456"])
    assert expected == result


@pytest.mark.parametrize("hint", [AbcContainer[str], AbcContainer])
def test_coerce_container_unsupported(hint):
    """``Container`` only promises ``__contains__``, not iteration, so it is not a supported CLI collection type.

    It falls through to the scalar-constructor path, which raises (the bind layer surfaces this as a
    ``CoercionError``); it must not silently coerce to a ``list`` like the iterable abstract collections do.
    """
    with pytest.raises((CoercionError, TypeError)):
        convert(hint, ["123", "456"])


def test_coerce_literal():
    assert "foo" == convert(Literal["foo", "bar", 3], ["foo"])
    assert "bar" == convert(Literal["foo", "bar", 3], ["bar"])
    assert 3 == convert(Literal["foo", "bar", 3], ["3"])


def test_coerce_literal_none_member():
    """A ``None`` Literal member must not break conversion of the other members.

    Regression test: pre-v5 the Literal loop raised an uncaught ``TypeError``
    (``NoneType takes no arguments``) when trying a ``None`` member against a token.
    In v5, ``None`` is an enterable choice via "none"/"null" strings.
    """
    assert "foo" == convert(Literal[None, "foo"], ["foo"])
    assert "foo" == convert(Literal["foo", None], ["foo"])
    assert 3 == convert(Literal[None, "foo", 3], ["3"])


@pytest.mark.parametrize("token", NONE_STRINGS)
def test_coerce_literal_none_member_none_strings(token):
    assert convert(Literal[None, "foo"], [token]) is None


def test_coerce_literal_none_member_invalid_choice():
    with pytest.raises(CoercionError):
        convert(Literal[None, "foo"], ["bogus"])


def assert_convert_coercion_error(*args, msg, name_transform=None, **kwargs):
    if name_transform is None:
        name_transform = default_name_transform
    mock_argument = Mock()
    mock_argument.name = "mocked_argument_name"
    mock_argument.parameter.name_transform = name_transform
    kwargs.setdefault("name_transform", name_transform)
    with pytest.raises(CoercionError) as e:
        try:
            convert(*args, **kwargs)
        except CoercionError as coercion_error:
            coercion_error.argument = mock_argument
            raise
    exception_message = str(e.value).split("\n", 1)[1]
    assert exception_message == msg


def test_coerce_literal_invalid_choice():
    assert_convert_coercion_error(
        Literal["foo", "bar", 3],
        ["invalid-choice"],
        msg='Invalid value "invalid-choice" for MOCKED_ARGUMENT_NAME. Choose from: "foo", "bar", 3.',
    )


def test_coerce_literal_invalid_choice_keyword():
    assert_convert_coercion_error(
        Literal["foo", "bar", 3],
        [Token(keyword="--MY_KEYWORD", value="invalid-choice")],
        msg='Invalid value "invalid-choice" for --MY_KEYWORD. Choose from: "foo", "bar", 3.',
    )


def test_coerce_literal_invalid_choice_non_cli_token():
    assert_convert_coercion_error(
        Literal["foo", "bar", 3],
        [Token(value="invalid-choice", source="TEST")],
        msg='Invalid value "invalid-choice" for MOCKED_ARGUMENT_NAME from TEST. Choose from: "foo", "bar", 3.',
    )


def test_coerce_literal_invalid_choice_keyword_non_cli_token():
    assert_convert_coercion_error(
        Literal["foo", "bar", 3],
        [Token(keyword="--MY-KEYWORD", value="invalid-choice", source="TEST")],
        msg='Invalid value "invalid-choice" for --MY-KEYWORD from TEST. Choose from: "foo", "bar", 3.',
    )


def test_coerce_literal_invalid_choice_did_you_mean():
    assert_convert_coercion_error(
        Literal["pishock", "openshock"],
        ["pisock"],
        msg='Invalid value "pisock" for MOCKED_ARGUMENT_NAME. Choose from: "pishock", "openshock". Did you mean "pishock"?',
    )


def test_coerce_literal_invalid_choice_no_did_you_mean():
    assert_convert_coercion_error(
        Literal["pishock", "openshock"],
        ["auth"],
        msg='Invalid value "auth" for MOCKED_ARGUMENT_NAME. Choose from: "pishock", "openshock".',
    )


def test_coerce_literal_enum_member_invalid_choice():
    class Color(Enum):
        DARK_RED = 1

    assert_convert_coercion_error(
        Literal[Color.DARK_RED, "Other"],
        ["dark-reed"],
        msg='Invalid value "dark-reed" for MOCKED_ARGUMENT_NAME. Choose from: "dark-red", "Other". Did you mean "dark-red"?',
    )


def test_coerce_enum_invalid_choice_did_you_mean_uses_name_transform():
    class SoftwareEnvironment(Enum):
        DEV_LOCAL = 1
        STAGING_US = 2
        PROD_WEST = 3

    assert_convert_coercion_error(
        SoftwareEnvironment,
        ["staging-uss"],
        msg='Invalid value "staging-uss" for MOCKED_ARGUMENT_NAME. Choose from: "dev-local", "staging-us", "prod-west". Did you mean "staging-us"?',
    )


def test_coerce_path():
    assert Path("foo") == convert(Path, ["foo"])


@pytest.mark.parametrize(
    "type_, expected",
    [
        (os.PathLike, Path("foo")),
        (os.PathLike[str], Path("foo")),
        (Optional[os.PathLike[str]], Path("foo")),
        (list[os.PathLike], [Path("foo")]),
        (list[os.PathLike[str]], [Path("foo")]),
    ],
)
def test_coerce_pathlike(type_, expected):
    assert convert(type_, ["foo"]) == expected


def test_coerce_pathlike_tuple():
    assert convert(tuple[os.PathLike[str], int], ["foo", "3"]) == (Path("foo"), 3)


def test_coerce_any():
    assert "foo" == convert(Any, ["foo"])


def test_coerce_bytes():
    assert b"foo" == convert(bytes, ["foo"])
    assert [b"foo", b"bar"] == convert(bytes, ["foo", "bar"])


def test_coerce_bytearray():
    res = convert(bytearray, ["foo"])
    assert isinstance(res, bytearray)
    assert bytearray(b"foo") == res

    assert [bytearray(b"foo"), bytearray(b"bar")] == convert(bytearray, ["foo", "bar"])


def test_coerce_parameter_kind_empty():
    assert "foo" == convert(inspect.Parameter.empty, ["foo"])


def test_coerce_date():
    expected = date(year=1956, month=1, day=31)
    assert expected == convert(date, ["1956-01-31"])


def test_coerce_date_other_iso_formats():
    expected = date(year=2021, month=1, day=4)
    assert expected == convert(date, ["2021-W01-1"])


@pytest.mark.parametrize("input_string", [" 1956-01-31", "1956-01-31 ", "\t1956-01-31\n"])
def test_coerce_date_surrounding_whitespace(input_string):
    assert date(1956, 1, 31) == convert(date, [input_string])


@pytest.mark.parametrize(
    "input_string, format_str",
    [
        ("1956-01-31", "%Y-%m-%d"),  # ISO 8601 date only
        ("1956-01-31T10:00:00", "%Y-%m-%dT%H:%M:%S"),  # ISO 8601 with time
        ("1956-01-31 10:00:00", "%Y-%m-%d %H:%M:%S"),  # Space separator
        ("1956-01-31T10:00:00.123456", "%Y-%m-%dT%H:%M:%S.%f"),  # With microseconds
    ],
)
def test_coerce_datetime(input_string, format_str):
    """Test that various datetime formats are supported."""
    expected = datetime.strptime(input_string, format_str)
    assert expected == convert(datetime, [input_string])


@pytest.mark.parametrize(
    "input_string, expected_output",
    [
        # Basic single unit tests
        ("30s", timedelta(seconds=30)),
        ("5m", timedelta(minutes=5)),
        ("2h", timedelta(hours=2)),
        ("1d", timedelta(days=1)),
        ("3w", timedelta(weeks=3)),
        ("6M", timedelta(days=30 * 6)),  # Approximation: 1 month = 30 days
        ("1y", timedelta(days=365)),  # Approximation: 1 year = 365 days
        # Combined duration tests
        ("1h30m", timedelta(hours=1, minutes=30)),
        ("1d12h", timedelta(days=1, hours=12)),
        ("2d5h30m", timedelta(days=2, hours=5, minutes=30)),
        ("1w2d", timedelta(weeks=1, days=2)),
        ("3h45m20s", timedelta(hours=3, minutes=45, seconds=20)),
        # Zero and small values
        ("0s", timedelta(seconds=0)),
        ("1s", timedelta(seconds=1)),
        # Large values
        ("100d", timedelta(days=100)),
        ("10000s", timedelta(seconds=10000)),
        ("100000d0.000001s", timedelta(days=100000, microseconds=1)),
        ("999999999d23h59m59.999999s", timedelta.max),
        # Mixed order (should still work)
        ("30m1h", timedelta(hours=1, minutes=30)),
        ("45s2h", timedelta(hours=2, seconds=45)),
        # Repeated units (should add them)
        ("1h1h", timedelta(hours=2)),
        ("1d1d1d", timedelta(days=3)),
        # Negative duration
        ("-1h", timedelta(hours=-1)),
        # Explicitly-positive duration, mirroring int("+5")
        ("+1h", timedelta(hours=1)),
        ("+1h30m", timedelta(hours=1, minutes=30)),
        ("+1.5h", timedelta(hours=1.5)),
        # Decimal duration
        ("1.5h", timedelta(hours=1.5)),
    ],
)
def test_parse_timedelta_valid(input_string, expected_output):
    """Test that valid duration strings are parsed correctly."""
    assert convert(timedelta, [input_string]) == expected_output


@pytest.mark.parametrize(
    "invalid_input",
    [
        "",  # Empty string
        "abc",  # No numbers or units
        "1",  # Number without unit
        "1x",  # Invalid unit
        "h1",  # Unit before number
        "3 days",  # Full unit names with spaces not supported
        "5sfoo",  # Trailing garbage after a valid token
        "garbage1h",  # Leading garbage before a valid token
        "1h!!30m",  # Garbage between valid tokens
        "1h-30m",  # Stray sign between valid tokens
        "+",  # Sign with no duration
        "++1h",  # Doubled sign
        "+-1h",  # Conflicting signs
        "-+1h",  # Conflicting signs, other order
    ],
)
def test_parse_timedelta_invalid(invalid_input):
    with pytest.raises(CoercionError):
        convert(timedelta, [invalid_input])


@pytest.mark.parametrize(
    "input_string, expected",
    [
        ("10:30", time(10, 30)),
        ("10:30:15", time(10, 30, 15)),
        ("10:30:15.500000", time(10, 30, 15, 500000)),
        ("10:30:15+02:00", time(10, 30, 15, tzinfo=timezone(timedelta(hours=2)))),
        ("00:00", time(0, 0)),
    ],
)
def test_coerce_time(input_string, expected):
    assert expected == convert(time, [input_string])


@pytest.mark.parametrize("input_string", [" 10:30", "10:30 ", "\t10:30\n"])
def test_coerce_time_surrounding_whitespace(input_string):
    assert time(10, 30) == convert(time, [input_string])


@pytest.mark.parametrize("input_string", ["25:00", "10:61", "noon", "", "10:30:15 PM"])
def test_coerce_time_invalid_format(input_string):
    with pytest.raises(CoercionError):
        convert(time, [input_string])


def test_coerce_subclass_of_time():
    class Alarm(time):
        pass

    result = convert(Alarm, ["07:15"])
    assert type(result) is Alarm
    assert result == time(7, 15)


@pytest.mark.parametrize(
    "input_string, expected",
    [
        ("+02:00", timezone(timedelta(hours=2))),
        ("-0530", timezone(-timedelta(hours=5, minutes=30))),
        ("+05", timezone(timedelta(hours=5))),
        ("+00:00", UTC),
        ("UTC", UTC),
        ("utc", UTC),
        ("Z", UTC),
        (" +01:00 ", timezone(timedelta(hours=1))),
        ("-00:00", UTC),
        ("+23:59", timezone(timedelta(hours=23, minutes=59))),
        ("+02:00:30", timezone(timedelta(hours=2, seconds=30))),
        ("-020030", timezone(-timedelta(hours=2, seconds=30))),
        ("+02:00:30.5", timezone(timedelta(hours=2, seconds=30, milliseconds=500))),
    ],
)
def test_coerce_timezone(input_string, expected):
    assert expected == convert(timezone, [input_string])


@pytest.mark.parametrize(
    "input_string",
    [
        "",
        "2",
        "+24:00",
        "+25:00",
        "+02:00x",
        ".5+02:00",
        "Europe/Berlin",
        "+02:60",
        "+0260",
        "+00:99",
        "+02:00:60",
        "+02:0030",
        "+0200:30",
        "+0200.5",
        "+02:00:00.1234567",
        "+\u0660\u0662:00",
    ],
)
def test_coerce_timezone_invalid_format(input_string):
    with pytest.raises(CoercionError):
        convert(timezone, [input_string])


def test_coerce_literal_string():
    assert convert(LiteralString, ["hello"]) == "hello"
    assert convert(list[LiteralString], ["a", "b"]) == ["a", "b"]
    assert convert(Optional[LiteralString], ["a"]) == "a"
    assert convert(Annotated[LiteralString, Parameter(name="--y")], ["a"]) == "a"


def test_coerce_final():
    assert convert(Final[int], ["3"]) == 3
    assert convert(Annotated[Final[int], Parameter(name="--y")], ["3"]) == 3


def test_final_dataclass_field(app, assert_parse_args):
    @dataclass
    class User:
        age: Final[int] = 1

    @app.default
    def default(user: User):
        pass

    assert_parse_args(default, "--user.age 7", User(age=7))


def test_bare_final_dataclass_field(app, assert_parse_args):
    @dataclass
    class User:
        age: Final = 1
        name: Final = "a"
        admin: Final = False

    @app.default
    def default(user: User):
        pass

    assert_parse_args(default, "--user.age 7 --user.name x --user.admin", User(age=7, name="x", admin=True))  # pyright: ignore[reportArgumentType]


Bounded = TypeVar("Bounded", bound=int)
Constrained = TypeVar("Constrained", int, str)
Unbounded = TypeVar("Unbounded")


@pytest.mark.parametrize(
    "hint,token,expected",
    [
        (Bounded, "7", 7),
        (Constrained, "7", 7),
        (Constrained, "a", "a"),
        (Unbounded, "7", "7"),
        (list[Bounded], "7", [7]),  # pyright: ignore[reportGeneralTypeIssues]
    ],
)
def test_type_var(app, assert_parse_args, hint, token, expected):
    @app.default
    def default(value: hint):  # pyright: ignore
        pass

    assert_parse_args(default, token, expected)


def test_coerce_date_invalid_format():
    """Test that invalid date format raises CoercionError."""
    with pytest.raises(CoercionError):
        convert(date, ["not-a-date"])


def test_coerce_datetime_invalid_format():
    """Test that invalid datetime format raises CoercionError."""
    with pytest.raises(CoercionError):
        convert(datetime, ["not-a-date"])


@pytest.mark.parametrize(
    "input_string, expected_output",
    [
        ("0:3", slice(0, 3)),
        (":10", slice(None, 10)),
        ("0:100:5", slice(0, 100, 5)),
        ("-10:", slice(-10, None)),
        ("5:-5", slice(5, -5)),
        ("::2", slice(None, None, 2)),
        ("::-1", slice(None, None, -1)),
        (":", slice(None, None)),
        ("::", slice(None, None, None)),
        (" 1 : 2 ", slice(1, 2)),  # int() tolerates surrounding whitespace
    ],
)
def test_coerce_slice_valid(input_string, expected_output):
    assert convert(slice, [input_string]) == expected_output


@pytest.mark.parametrize(
    "invalid_input",
    [
        "",  # Empty string
        "5",  # No colon
        "1:2:3:4",  # Too many fields
        "a:3",  # Non-integer field
        "1.5:2",  # Floats are not valid slice fields
        "1:2:c",  # Non-integer step
        # A zero step builds a slice() fine, but every use of it raises
        # "slice step cannot be zero", so reject it at parse time.
        "0:10:0",
        "::0",
        "1:2:0",
    ],
)
def test_coerce_slice_invalid(invalid_input):
    with pytest.raises(CoercionError):
        convert(slice, [invalid_input])


def test_coerce_slice_zero_step_message():
    """A zero step is reported as such, not as a malformed slice."""
    with pytest.raises(CoercionError, match="step cannot be zero"):
        convert(slice, ["0:10:0"])


@pytest.mark.parametrize(
    "cmd_str, expected",
    [
        ("foo 0:3", slice(0, 3)),
        ("foo -10:", slice(-10, None)),
        ("foo --time :10", slice(None, 10)),
        ("foo --time=0:100:5", slice(0, 100, 5)),
        ("foo --time=-10:", slice(-10, None)),
        ("foo --time -10:-2:-1", slice(-10, -2, -1)),
    ],
)
def test_bind_slice(app, cmd_str, expected, assert_parse_args):
    @app.command
    def foo(time: slice):
        pass

    assert_parse_args(foo, cmd_str, expected)


def test_parse_timedelta_equivalence():
    """Test that equivalent timedelta formats produce the same result."""
    assert convert(timedelta, ["1h"]) == convert(timedelta, ["60m"])
    assert convert(timedelta, ["1d"]) == convert(timedelta, ["24h"])
    assert convert(timedelta, ["1w"]) == convert(timedelta, ["7d"])
    assert convert(timedelta, ["1h30m"]) == convert(timedelta, ["90m"])
    assert convert(timedelta, ["1d12h"]) == convert(timedelta, ["36h"])


def test_token_count_union_with_upcoming_tokens():
    """Test token_count for union types with upcoming_tokens probing.

    This tests the core union probing mechanism that enables multi-token
    type unions like `tuple[int, int] | None`.
    """
    # When upcoming_tokens is provided, token_count tries conversion-based probing
    tokens = [Token(value="1"), Token(value="2")]

    # tuple[int, int] | None - should return (2, False) based on token probing
    hint = tuple[int, int] | None
    tc, consume_all = token_count(hint, upcoming_tokens=tokens)
    assert tc == 2
    assert consume_all is False


def test_token_count_union_with_upcoming_tokens_no_match():
    """Test token_count for union when no type matches upcoming tokens.

    When conversion-based probing fails for all union members, should
    fall back to structural analysis.
    """
    # Provide tokens that don't match any union member
    tokens = [Token(value="hello")]

    # tuple[int, int] | float - neither can convert "hello"
    hint = tuple[int, int] | float
    tc, consume_all = token_count(hint, upcoming_tokens=tokens)
    # Should fall back to structural (1, False) for non-Optional
    assert tc == 1
    assert consume_all is False


def test_union_conversion_validation_error_returns_token_count():
    """Test that ValidationError during union probing returns token count.

    When a validator fails on a union member during probing, _union_conversion
    catches the ValidationError and returns (None, tc, consume_all). This
    signals that the type matched structurally but failed validation.
    """
    from typing import get_args

    from cyclopts import Parameter, validators
    from cyclopts._convert import _union_conversion

    # Type with validator on inner union member
    hint = Annotated[int, Parameter(validator=validators.Number(gt=10))] | str
    union_args = get_args(hint)

    # Create tokens for probing
    tokens = [Token(value="5")]

    # Call _union_conversion directly to test the ValidationError path
    result, tc, consume_all = _union_conversion(union_args, tokens)

    # ValidationError was caught, returning None for result but valid tc/consume_all
    # This is the behavior from line 1035 when validation fails
    assert result is None  # Validation failed
    assert tc == 1  # int takes 1 token
    assert consume_all is False  # int doesn't consume all


def test_convert_json_object_for_type_whose_fields_consume_all_tokens():
    """A structured type whose only field is a collection receives its tokens as a
    sequence rather than a single token; a JSON object must still be recognized.
    """

    @dataclass
    class Inner:
        a: str

    @dataclass
    class Outer:
        inner: list[Inner]

    assert convert(Outer, ['{"inner": [{"a": "x"}]}']) == Outer(inner=[Inner(a="x")])
    assert convert(Outer, [Token(value='{"inner": [{"a": "x"}]}')]) == Outer(inner=[Inner(a="x")])


@pytest.mark.parametrize("container", [set, frozenset])
def test_coerce_set_of_unhashable_elements_error(container):
    @dataclass
    class Item:
        a: str

    with pytest.raises(
        CoercionError,
        match=rf"{container.__name__}\[Item\] requires hashable elements, but Item is not hashable\. Use a list",
    ):
        convert(container[Item], ['{"a": "x"}'])


@pytest.mark.parametrize(
    "hint, expected",
    [
        (int, True),
        (int | None, True),
        (list[int], False),
        (tuple[int], False),
        (int | list[int], False),
        (Any, False),
        (Annotated[int, Parameter(n_tokens=2)], False),
        (Optional[Annotated[int, Parameter(n_tokens=2)]], False),
    ],
)
def test_takes_scalar(hint, expected):
    assert takes_scalar(hint) is expected
