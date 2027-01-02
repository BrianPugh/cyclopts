from collections.abc import MutableSet
from dataclasses import dataclass
from enum import Enum, Flag, StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, Optional

import pydantic
import pytest

from cyclopts import App, Parameter
from cyclopts.config import Dict
from cyclopts.exceptions import CoercionError, MissingArgumentError, ValidationError

# Case variations of "none" and "null" strings that should be parsed as None
NONE_STRINGS = ["none", "null", "NONE", "NULL", "None", "Null"]


def test_bind_negative_none(app, assert_parse_args):
    @app.default
    def default(path: Annotated[Path | None, Parameter(negative_none="default-")]):
        pass

    assert_parse_args(default, "--default-path", None)


def test_bind_negative_none_multi_token(app, assert_parse_args):
    """Test negative_none works with multi-token types like tuple[int, int]."""

    @app.default
    def default(value: Annotated[tuple[int, int] | None, Parameter(negative_none="no-")] = None):
        pass

    # With values
    assert_parse_args(default, "1 2", (1, 2))

    # Omitting uses default
    assert_parse_args(default, "")

    # Negative flag sets to None
    assert_parse_args(default, "--no-value", None)


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_string_int_or_none(app, assert_parse_args, none_str):
    """Test that 'none' and 'null' strings are converted to None for int | None."""

    @app.default
    def default(value: int | None = 2):
        pass

    assert_parse_args(default, f"--value={none_str}", None)


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_string_none_or_path(app, assert_parse_args, none_str):
    """Test that 'none' and 'null' strings are converted to None for None | Path.

    Union ordering matters: None comes before Path, so 'none' becomes None.
    """

    @app.default
    def default(path: None | Path):
        pass

    assert_parse_args(default, f"--path={none_str}", None)


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_string_path_or_none(app, assert_parse_args, none_str):
    """Test that 'none' and 'null' strings become Path for Path | None.

    Union ordering matters: Path comes before None, and Path("none") is valid.
    """

    @app.default
    def default(path: Path | None):
        pass

    assert_parse_args(default, f"--path={none_str}", Path(none_str))


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_string_none_first_in_union(app, assert_parse_args, none_str):
    """When None comes before str in union, 'none' should become None."""

    @app.default
    def default(value: None | str):
        pass

    assert_parse_args(default, f"--value={none_str}", None)


def test_bind_none_string_str_first_in_union(app, assert_parse_args):
    """When str comes before None in union, 'none' should stay as string 'none'."""

    @app.default
    def default(value: str | None):
        pass

    assert_parse_args(default, "--value=none", "none")


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_string_int_none_str_union(app, assert_parse_args, none_str):
    """For int | None | str, 'none' should become None (int fails, None succeeds)."""

    @app.default
    def default(value: int | None | str):
        pass

    assert_parse_args(default, f"--value={none_str}", None)


def test_bind_none_string_int_str_none_union(app, assert_parse_args):
    """For int | str | None, 'none' should become 'none' string (int fails, str succeeds)."""

    @app.default
    def default(value: int | str | None):
        pass

    assert_parse_args(default, "--value=none", "none")


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_string_positional(app, assert_parse_args, none_str):
    """Test that 'none' works for positional arguments too."""

    @app.default
    def default(value: int | None):
        pass

    assert_parse_args(default, none_str, None)


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_list_int_none_inner(app, assert_parse_args, none_str):
    """Test list[int | None]: elements can be int or None."""

    @app.default
    def default(values: list[int | None]):
        pass

    # Mixed int and None values
    assert_parse_args(default, f"1 {none_str} 3", [1, None, 3])


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_list_int_none_inner_and_outer(app, assert_parse_args, none_str):
    """Test list[int | None] | None: outer None for default, inner None for elements."""

    @app.default
    def default(values: list[int | None] | None = None):
        pass

    # No args uses default
    assert_parse_args(default, "")

    # Multiple int values
    assert_parse_args(default, "1 2 3", [1, 2, 3])

    # Mixed int and None values
    assert_parse_args(default, f"1 {none_str} 3", [1, None, 3])

    # Single "none" becomes [None] (element is None, not the whole list)
    assert_parse_args(default, none_str, [None])

    # Multiple "none" strings become list of Nones
    assert_parse_args(default, "none null", [None, None])


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_or_list_int_none(app, assert_parse_args, none_str):
    """Test None | list[int | None]: union ordering matters.

    When None comes first in the union, "none"/"null" tokens match the None type
    before the list is considered. To get a list with None elements, put list first.
    """

    @app.default
    def default(values: None | list[int | None] = None):
        pass

    # "none" matches the None type (comes first in union) -> None
    assert_parse_args(default, none_str, None)


@pytest.mark.parametrize(
    "type_hint,expected_single,expected_multi",
    [
        # When list comes first: str accepts "none" as a valid string -> ["none"]
        (list[str] | None, lambda s: [s], ["a", "b"]),
        # When list comes first: Path accepts "none" as a valid path -> [Path("none")]
        (list[Path] | None, lambda s: [Path(s)], [Path("a"), Path("b")]),
    ],
    ids=["list[str]|None", "list[Path]|None"],
)
@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_list_first_optional(app, assert_parse_args, type_hint, expected_single, expected_multi, none_str):
    """Test list[T] | None: list comes first, so it gets the tokens."""

    @app.default
    def default(values: type_hint = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    # Single "none" becomes a list with one element (the element type determines the value)
    expected = expected_single(none_str) if callable(expected_single) else expected_single
    assert_parse_args(default, none_str, expected)

    # Multiple values work
    assert_parse_args(default, "a b", expected_multi)


@pytest.mark.parametrize(
    "type_hint,expected_multi",
    [
        # When None comes first: "none" matches None, not the list
        (None | list[str], ["a", "b"]),
        (None | list[Path], [Path("a"), Path("b")]),
    ],
    ids=["None|list[str]", "None|list[Path]"],
)
@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_first_optional_list(app, assert_parse_args, type_hint, expected_multi, none_str):
    """Test None | list[T]: None comes first, so 'none' matches None type."""

    @app.default
    def default(values: type_hint = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    # "none" matches the None type (comes first in union) -> None
    assert_parse_args(default, none_str, None)

    # Non-none values still work with the list
    assert_parse_args(default, "a b", expected_multi)


@pytest.mark.parametrize("none_str", NONE_STRINGS)
def test_bind_none_string_multi_token_none_first(app, assert_parse_args, none_str):
    """Test None | tuple[int, int]: 'none' works because None comes first in union.

    Token-aware token_count detects the none-string and returns 1 instead of 2.
    """

    @app.default
    def default(value: None | tuple[int, int] = None):
        pass

    # Normal tuple parsing still works
    assert_parse_args(default, "1 2", (1, 2))

    # Omitting uses default
    assert_parse_args(default, "")

    # "none" string becomes None (token-aware handling)
    assert_parse_args(default, none_str, None)


def test_bind_none_string_multi_token_tuple_first(app, assert_parse_args):
    """Test tuple[int, int] | None: 'none' works because None can handle it.

    Even though tuple comes first, it needs 2 tokens and we only have 1.
    The algorithm skips tuple and finds that None can convert 'none'.
    """

    @app.default
    def default(value: tuple[int, int] | None = None):
        pass

    # Normal tuple parsing still works
    assert_parse_args(default, "1 2", (1, 2))

    # "none" works - tuple needs 2 tokens but we have 1, so skip to None which handles it
    assert_parse_args(default, "none", None)


# Tests for Literal + multi-token type unions


@pytest.mark.parametrize(
    "type_hint,literal_values",
    [
        # Literal must come before multi-token types for matching to work
        (Literal["preset1", "preset2"] | tuple[int, int], ["preset1", "preset2"]),
        (Literal["a", "b"] | Literal["c", "d"] | tuple[int, int], ["a", "b", "c", "d"]),
    ],
    ids=["Literal|tuple", "Literal|Literal|tuple"],
)
def test_bind_literal_or_tuple(app, assert_parse_args, type_hint, literal_values):
    """Test Literal + multi-token unions. Literal must come first for matching to work."""

    @app.default
    def default(config: type_hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    # All literal values work
    for val in literal_values:
        assert_parse_args(default, val, val)

    # Tuple fallback works
    assert_parse_args(default, "10 20", (10, 20))


def test_bind_tuple_or_literal_order_matters(app, assert_parse_args):
    """Test tuple[int, int] | Literal["preset"]: both work based on token availability.

    Tuple needs 2 tokens, Literal needs 1. If only 1 token is provided and it
    matches the Literal, the Literal is used (tuple is skipped due to insufficient tokens).
    """

    @app.default
    def default(config: tuple[int, int] | Literal["preset"]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    # Tuple works with 2 tokens
    assert_parse_args(default, "10 20", (10, 20))

    # Literal works - tuple needs 2 tokens but we have 1, so skip to Literal which matches
    assert_parse_args(default, "preset", "preset")


def test_bind_literal_none_or_tuple(app, assert_parse_args):
    """Test Literal["auto"] | None | tuple[int, int]: combines Literal, None, and multi-token."""

    @app.default
    def default(config: Literal["auto"] | None | tuple[int, int] = None):
        pass

    assert_parse_args(default, "auto", "auto")  # Literal
    assert_parse_args(default, "none", None)  # None sentinel
    assert_parse_args(default, "10 20", (10, 20))  # Tuple fallback
    assert_parse_args(default, "")  # Default


def test_bind_literal_case_sensitive(app, assert_parse_args):
    """Test that Literal matching is case-sensitive."""
    from cyclopts.exceptions import CoercionError

    @app.default
    def default(config: Literal["Preset"] | tuple[int, int]):
        pass

    assert_parse_args(default, "Preset", "Preset")

    # Wrong case fails - Literal doesn't match (case-sensitive), tuple needs 2 tokens
    # but we have 1, so no type can handle the input → CoercionError
    with pytest.raises(CoercionError):
        app.parse_args(["preset"], exit_on_error=False)


def test_bind_int_or_tuple_coercion(app, assert_parse_args):
    """Test int | tuple[str, int]: first token coercion determines token count.

    When first token can be coerced to int, consume 1 token.
    When first token cannot be coerced to int, fall back to tuple (2 tokens).
    """

    @app.default
    def default(value: int | tuple[str, int] = 5):
        pass

    # Int works - single token
    assert_parse_args(default, "42", 42)

    # Non-int first token triggers tuple fallback - two tokens
    assert_parse_args(default, "foo 10", ("foo", 10))

    # Default works
    assert_parse_args(default, "")


def test_bind_str_or_tuple(app, assert_parse_args):
    """Test str | tuple[int, int]: str can accept any string, so always uses 1 token."""

    @app.default
    def default(value: str | tuple[int, int]):
        pass

    # str accepts "foo" - single token
    assert_parse_args(default, "foo", "foo")

    # str also accepts "10" - single token (str comes first)
    assert_parse_args(default, "10", "10")


# Tests for multi-token type unions with different token counts


def test_bind_tuple_different_sizes(app, assert_parse_args):
    """Test tuple[int, int] | tuple[str, int, int]: left-to-right priority."""
    from cyclopts.exceptions import UnusedCliTokensError

    @app.default
    def default(values: tuple[int, int] | tuple[str, int, int] = (1, 2)):
        pass

    # 2 int tokens → tuple[int, int] (first type succeeds)
    assert_parse_args(default, "1 2", (1, 2))

    # 3 tokens with non-int first → tuple[str, int, int]
    # tuple[int, int] fails because "foo" can't convert to int
    assert_parse_args(default, "foo 3 4", ("foo", 3, 4))

    # 3 int tokens → tuple[int, int] takes first 2, leaves "5" unused
    # Left-to-right priority: first successful type wins
    with pytest.raises(UnusedCliTokensError):
        app.parse_args(["3", "4", "5"], exit_on_error=False)

    # Default works
    assert_parse_args(default, "")


def test_bind_tuple_sizes_order_matters(app, assert_parse_args):
    """Test tuple[str, int, int] | tuple[int, int]: larger tuple first."""

    @app.default
    def default(values: tuple[str, int, int] | tuple[int, int]):
        pass

    # 3 tokens → tuple[str, int, int] (comes first, can consume all)
    assert_parse_args(default, "foo 3 4", ("foo", 3, 4))

    # 2 int tokens → tuple[str, int, int] fails (needs 3), tuple[int, int] succeeds
    assert_parse_args(default, "1 2", (1, 2))


def test_bind_list_or_tuple(app, assert_parse_args):
    """Test list[int] | tuple[str, int]: consume_all vs fixed-count."""

    @app.default
    def default(values: list[int] | tuple[str, int]):
        pass

    # All ints → list[int] (consume_all)
    assert_parse_args(default, "1 2 3", [1, 2, 3])

    # Non-int first → list[int] fails, tuple[str, int] succeeds
    assert_parse_args(default, "foo 42", ("foo", 42))


def test_bind_tuple_or_list(app, assert_parse_args):
    """Test tuple[str, int] | list[int]: left-to-right priority."""
    from cyclopts.exceptions import UnusedCliTokensError

    @app.default
    def default(values: tuple[str, int] | list[int]):
        pass

    # 2 tokens with non-int first → tuple[str, int]
    assert_parse_args(default, "foo 42", ("foo", 42))

    # 2 int tokens → tuple[str, int] succeeds (left-to-right priority)
    # "1" converts to str, "2" converts to int
    assert_parse_args(default, "1 2", ("1", 2))

    # 3 ints → tuple[str, int] takes first 2, leaves "3" unused
    # Left-to-right priority: first successful type wins
    with pytest.raises(UnusedCliTokensError):
        app.parse_args(["1", "2", "3"], exit_on_error=False)


def test_bind_nested_union(app, assert_parse_args):
    """Test (int | str) | tuple[int, int]: nested union handling with left-to-right priority."""
    from cyclopts.exceptions import UnusedCliTokensError

    @app.default
    def default(value: (int | str) | tuple[int, int]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    # Single int token → int (from inner union)
    assert_parse_args(default, "42", 42)

    # Single non-int token → str (from inner union)
    assert_parse_args(default, "foo", "foo")

    # Two int tokens → int succeeds on first token, leaves second unused
    # Left-to-right priority: int comes first in the flattened union
    with pytest.raises(UnusedCliTokensError):
        app.parse_args(["1", "2"], exit_on_error=False)


def test_bind_same_count_tuples(app, assert_parse_args):
    """Test tuple[int, int] | tuple[str, str]: left-to-right tiebreaker for same token count."""

    @app.default
    def default(value: tuple[int, int] | tuple[str, str]):
        pass

    # Both tuples need 2 tokens. "1 2" can convert to both.
    # Left-to-right priority: tuple[int, int] wins
    assert_parse_args(default, "1 2", (1, 2))

    # "foo bar" can only convert to tuple[str, str]
    assert_parse_args(default, "foo bar", ("foo", "bar"))

    # "1 foo" - tuple[int, int] fails (can't convert "foo" to int)
    # tuple[str, str] succeeds
    assert_parse_args(default, "1 foo", ("1", "foo"))


def test_bind_not_enough_tokens_for_any_type(app):
    """Test union where no type has enough tokens."""
    from cyclopts.exceptions import CoercionError

    @app.default
    def default(value: tuple[int, int, int] | tuple[str, int, int]):
        pass

    # Only 1 token provided, both types need 3
    # Results in CoercionError since no type can handle the input
    with pytest.raises(CoercionError):
        app.parse_args(["1"], exit_on_error=False)


def test_bind_validation_error_in_union(app, assert_parse_args):
    """Test validator behavior on inner union members.

    Validators on inner union members (like Annotated[int, Parameter(validator=...)])
    do not run during union type resolution. The union picks the first type that
    can CONVERT successfully, regardless of whether validators would pass.
    """
    from cyclopts import Parameter, validators

    @app.default
    def default(value: Annotated[int, Parameter(validator=validators.Number(gt=10))] | str):
        pass

    # "5" converts to int successfully - validator doesn't block union resolution
    # This documents current behavior: validators on inner union members
    # don't participate in union type selection
    assert_parse_args(default, "5", 5)

    # "foo" can't convert to int, falls through to str
    assert_parse_args(default, "foo", "foo")


def test_bind_union_with_annotated_parameter(app, assert_parse_args):
    """Test union types with Annotated and Parameter."""

    @app.default
    def default(value: Annotated[tuple[int, int] | None, Parameter(negative_none="no-")] = None):
        pass

    # Normal tuple parsing
    assert_parse_args(default, "1 2", (1, 2))

    # "none" string
    assert_parse_args(default, "none", None)

    # Negative flag
    assert_parse_args(default, "--no-value", None)

    # Default
    assert_parse_args(default, "")


def test_bind_enum_in_union(app, assert_parse_args):
    """Test enum type in union with other types."""
    from enum import Enum

    class Color(Enum):
        RED = "red"
        GREEN = "green"
        BLUE = "blue"

    @app.default
    def default(value: Color | int):
        pass

    # Enum value matches
    assert_parse_args(default, "red", Color.RED)
    assert_parse_args(default, "GREEN", Color.GREEN)

    # Not an enum value, falls through to int
    assert_parse_args(default, "42", 42)


@pytest.mark.parametrize(
    "cli_input,expected_result",
    [
        ("21", 42),
        ("hello", "HELLO"),
        ("none", "NONE"),  # Custom converter handles everything, including "none"
    ],
)
def test_bind_union_custom_converter(app, assert_parse_args, mocker, cli_input, expected_result):
    """Test custom converter with union type including None.

    When a custom converter is provided, it takes full responsibility for conversion.
    The converter receives the resolved type (int | str, with None stripped).
    """

    def _my_converter(type_, tokens):
        token = tokens[0] if isinstance(tokens, (list, tuple)) else tokens
        value = token.value if hasattr(token, "value") else str(token)
        # Try int conversion, fall back to uppercase string
        try:
            return int(value) * 2
        except ValueError:
            return value.upper()

    my_converter = mocker.Mock(side_effect=_my_converter)

    @app.default
    def default(value: Annotated[int | None | str, Parameter(converter=my_converter)]):
        pass

    assert_parse_args(default, cli_input, expected_result)
    my_converter.assert_called_once()


def test_bind_optional_custom_converter_receives_resolved_type(app, assert_parse_args, mocker):
    """Test that custom converters receive the resolved Optional type.

    For `int | None`, the converter should receive `int`, not `int | None`.
    This keeps user converters simple - they don't need to handle None.
    """

    def _my_converter(type_, tokens):
        token = tokens[0] if isinstance(tokens, (list, tuple)) else tokens
        value = token.value if hasattr(token, "value") else str(token)
        return int(value) * 2

    my_converter = mocker.Mock(side_effect=_my_converter)

    @app.default
    def default(value: Annotated[int | None, Parameter(converter=my_converter)]):
        pass

    assert_parse_args(default, "21", 42)

    # Converter should receive `int`, not `int | None`
    my_converter.assert_called_once_with(int, mocker.ANY)


def test_bind_optional_validator_receives_resolved_type(app, mocker):
    """Validators, like custom converters, receive ``int`` rather than ``int | None``."""
    my_validator = mocker.Mock()

    @app.default
    def default(value: Annotated[int | None, Parameter(validator=my_validator)] = None):
        pass

    app.parse_args(["5"], exit_on_error=False)
    my_validator.assert_called_once_with(int, 5)


def test_bind_optional_validator_var_positional_receives_resolved_type(app, mocker):
    my_validator = mocker.Mock()

    @app.default
    def default(*values: Annotated[int | None, Parameter(validator=my_validator)]):
        pass

    app.parse_args(["1", "2"], exit_on_error=False)
    assert my_validator.call_args_list == [mocker.call(int, 1), mocker.call(int, 2)]


def test_bind_optional_validator_var_keyword_receives_resolved_type(app, mocker):
    my_validator = mocker.Mock()

    @app.default
    def default(**values: Annotated[int | None, Parameter(validator=my_validator)]):
        pass

    app.parse_args(["--a", "1", "--b", "2"], exit_on_error=False)
    assert my_validator.call_args_list == [mocker.call(int, 1), mocker.call(int, 2)]


def test_bind_validation_error_propagation_in_union(app):
    """Test that ValidationError is properly propagated during union probing.

    When a union member successfully converts but fails validation,
    the ValidationError should be raised (not swallowed).
    """
    from cyclopts import validators
    from cyclopts.exceptions import ValidationError

    @app.default
    def default(value: Annotated[int, Parameter(validator=validators.Number(gt=100))] | None):
        pass

    # Value 50 converts to int but fails validation (not > 100)
    # ValidationError should propagate
    with pytest.raises(ValidationError):
        app.parse_args(["50"], exit_on_error=False)


@pytest.mark.parametrize("none_str", NONE_STRINGS)
@pytest.mark.parametrize("type_hint", [bool | None, None | bool, Optional[Annotated[bool, Parameter(negative="")]]])
def test_bind_none_string_optional_bool_flag(app, assert_parse_args, type_hint, none_str):
    @app.default
    def default(*, flag: type_hint = True):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(default, f"--flag={none_str}", flag=None)


@pytest.mark.parametrize(
    "cmd",
    [
        "--no-flag=none",
        "--none-flag=none",
    ],
)
def test_bind_none_string_optional_bool_negated_flag_errors(app, cmd):
    from cyclopts.exceptions import CoercionError

    @app.default
    def default(*, flag: Annotated[bool | None, Parameter(negative_none="none-")] = True):
        pass

    with pytest.raises(CoercionError):
        app.parse_args(cmd.split(), exit_on_error=False)


def test_bind_none_string_plain_bool_flag_errors(app):
    from cyclopts.exceptions import CoercionError

    @app.default
    def default(*, flag: bool = True):
        pass

    with pytest.raises(CoercionError):
        app.parse_args(["--flag=none"], exit_on_error=False)


def test_bind_none_string_optional_list_bool_flag_errors(app):
    from cyclopts.exceptions import CoercionError

    @app.default
    def default(*, flag: list[bool] | None = None):
        pass

    with pytest.raises(CoercionError):
        app.parse_args(["--flag", "--flag=none"], exit_on_error=False)


def _count_tokens(type_, tokens):
    return {"count": len(tokens)}


@dataclass
class Options:
    mapping: dict[str, int] | None = None


class Model(pydantic.BaseModel):
    a: int = 1


class OtherModel(pydantic.BaseModel):
    b: int


class TextModel(pydantic.RootModel[str]):
    pass


class Container(pydantic.BaseModel):
    model: Model | None = None
    mapping: dict[str, int] | None = None


@pytest.mark.parametrize("none_str", NONE_STRINGS)
@pytest.mark.parametrize(
    "hint",
    [
        dict[str, int] | None,
        None | dict[str, int],
        dict | None,
        Model | None,
        Model | OtherModel | None,
        Model | dict[str, int] | None,
        dict[str, int] | Model | None,
    ],
)
def test_bind_none_string_optional_dict_or_model(app, assert_parse_args, none_str, hint):
    """Test that 'none' and 'null' strings are converted to None for an optional dict or Pydantic model."""

    @app.default
    def default(value: hint = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(default, f"--value={none_str}", None)
    assert_parse_args(default, [f"--value= {none_str} "], None)


@pytest.mark.parametrize(
    "hint, value, error",
    [
        (dict[str, int] | None, "abc", CoercionError),
        (dict[str, int], "none", CoercionError),
        (Model | None, "abc", ValidationError),
    ],
)
def test_bind_none_string_dict_or_model_rejects_string(app, hint, value, error):
    @app.default
    def default(value: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(error):
        app.parse_args(["--value", value], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, expected",
    [
        (dict[str, int] | str | None, "none"),
        (TextModel | None, TextModel("none")),
        (Annotated[dict[str, int] | None, Parameter(converter=_count_tokens)], {"count": 1}),
        (Annotated[dict[str, int] | None, Parameter(converter=_count_tokens, accepts_keys=False)], {"count": 1}),
        (
            Annotated[
                Model | None,
                Parameter(converter=lambda type_, tokens: type_(a=len(tokens[0].value)), accepts_keys=False),
            ],
            Model(a=4),
        ),
    ],
)
def test_bind_none_string_accepted_as_string(app, assert_parse_args, hint, expected):
    """A union member, model, or custom converter that accepts the string wins over None."""

    @app.default
    def default(value: hint = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(default, "--value=none", expected)


@pytest.mark.parametrize(
    "hint, cmd, expected",
    [
        (Options | None, "--value.mapping=none", Options(mapping=None)),
        (Container, "--value.model=none --value.mapping=null", Container(model=None, mapping=None)),
        (dict[str, dict[str, int] | None], "--value.a=none --value.b.c=1", {"a": None, "b": {"c": 1}}),
        (
            dict[str, Annotated[dict[str, int] | None, Parameter(converter=_count_tokens)]],
            "--value.a=none",
            {"a": {"count": 1}},
        ),
    ],
)
def test_bind_none_string_nested(app, assert_parse_args, hint, cmd, expected):
    @app.default
    def default(value: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(default, cmd, expected)


def test_bind_none_string_optional_dict_from_config():
    app = App(config=Dict({"value": "none"}))

    @app.default
    def default(value: dict[str, int] | None = None):
        pass

    _, bound, _ = app.parse_args([], exit_on_error=False)
    assert bound.arguments["value"] is None


def test_bind_none_string_optional_dict_value_validator(app, assert_parse_args):
    validated = []

    def validator(type_, value):
        validated.append(value)

    @app.default
    def default(value: dict[str, Annotated[dict[str, int] | None, Parameter(validator=validator)]]):
        pass

    assert_parse_args(default, "--value.a=none", {"a": None})
    assert None in validated


class NoneMember(Enum):
    NONE = "none"


class NoneTextMember(StrEnum):
    NONE = "none"


@pytest.mark.parametrize(
    "hint, expected",
    [
        (str, "none"),
        (Any, "none"),
        (Literal["none"], "none"),
        (NoneMember, NoneMember.NONE),
        (NoneTextMember, NoneTextMember.NONE),
        (pydantic.SecretStr, pydantic.SecretStr("none")),
        (Model | NoneMember, NoneMember.NONE),
    ],
)
def test_bind_none_string_pydantic_scalar_field_keeps_string(app, assert_parse_args, hint, expected):
    """A scalar field that accepts the string keeps it, even if another field needs None."""
    Fields = pydantic.create_model("Fields", scalar=(hint | None, None), mapping=(dict[str, int] | None, {}))  # pyright: ignore[reportArgumentType]

    @app.default
    def default(value: Fields):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(default, "--value.scalar=none --value.mapping=none", Fields(scalar=expected, mapping=None))


class Permission(Flag):
    READ = 1
    WRITE = 2


@pytest.mark.parametrize(
    "hint", [int, Literal["a"], Permission, list[int], tuple[int, int], dict[str, int], Model, Model | int]
)
def test_bind_none_string_pydantic_field(app, assert_parse_args, hint):
    """Like for a dataclass, "none" is None if the field's type doesn't accept the string."""
    Fields = pydantic.create_model("Fields", x=(hint | None, "default"))  # pyright: ignore[reportArgumentType]

    @app.default
    def default(value: Fields):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(default, "--value.x=none", Fields(x=None))


@pytest.mark.parametrize("field", ["text", "anything", "items"])
def test_bind_none_string_pydantic_rejected_text_is_an_error(app, field):
    """A text field whose validator rejects the string doesn't silently become None."""

    class Reserved(pydantic.BaseModel):
        text: str | None = None
        anything: Any = None
        items: list[str] | None = None

        @pydantic.field_validator("text", "anything", "items")
        @classmethod
        def not_reserved(cls, value):
            if value in ("none", ["none"]):
                raise ValueError("reserved")
            return value

    @app.default
    def default(value: Reserved):
        pass

    with pytest.raises(ValidationError, match="reserved"):
        app.parse_args(f"--value.{field}=none", exit_on_error=False)


def test_bind_none_string_pydantic_reports_remaining_error(app):
    """Only the actual problem is reported, not the "none" that became None."""

    class Incomplete(pydantic.BaseModel):
        mapping: dict[str, int] | None = None
        required: int

    @app.default
    def default(value: Incomplete):
        pass

    with pytest.raises(MissingArgumentError) as e:
        app.parse_args("--value.mapping=none", exit_on_error=False)
    assert e.value.argument is not None
    assert e.value.argument.name == "--value.required"


def test_bind_none_string_pydantic_discriminator_named_like_field(app, assert_parse_args):
    class First(pydantic.BaseModel):
        kind: Literal["first"] = "first"
        first: dict[str, int] | None = {}
        other: dict[str, int] | None = {}

    class Second(pydantic.BaseModel):
        kind: Literal["second"] = "second"

    class Parent(pydantic.BaseModel):
        child: Annotated[First | Second, pydantic.Field(discriminator="kind")]

    @app.default
    def default(value: Parent):
        pass

    assert_parse_args(
        default,
        "--value.child.kind=first --value.child.first=none --value.child.other=none",
        Parent(child=First(first=None, other=None)),
    )


def test_bind_none_string_pydantic_aliased_before_validator(app, assert_parse_args):
    class Aliased(pydantic.BaseModel):
        name: str = pydantic.Field(alias="fullName")

        @pydantic.model_validator(mode="before")
        @classmethod
        def from_string(cls, value):
            return {"name": value} if isinstance(value, str) else value

    @app.default
    def default(value: Aliased | None = None):
        pass

    assert_parse_args(default, "--value=none", Aliased(fullName="none"))


class Arbitrary:
    pass


def test_bind_none_string_pydantic_arbitrary_types(app, assert_parse_args):
    class Permissive(pydantic.BaseModel):
        model_config = pydantic.ConfigDict(arbitrary_types_allowed=True)
        mapping: dict[str, Arbitrary] | None = {}

    @app.default
    def default(value: Permissive):
        pass

    assert_parse_args(default, "--value.mapping=none", Permissive(mapping=None))


def test_bind_none_string_pydantic_field_before_validator(app, assert_parse_args):
    class Validated(pydantic.BaseModel):
        mapping: dict[str, int] | None = None

        @pydantic.field_validator("mapping", mode="before")
        @classmethod
        def from_string(cls, value):
            return {value: 1} if isinstance(value, str) else value

    @app.default
    def default(value: Validated):
        pass

    assert_parse_args(default, "--value.mapping=none", Validated(mapping={"none": 1}))


def test_bind_none_string_pydantic_before_validator_rejects_none(app):
    """The error for the string is reported if the validator can't handle None either."""

    class Strict(pydantic.BaseModel):
        mapping: dict[str, int] | None = None

        @pydantic.field_validator("mapping", mode="before")
        @classmethod
        def from_string(cls, value):
            return dict([value.split("=")])

    @app.default
    def default(value: Strict):
        pass

    with pytest.raises(ValidationError, match="none"):
        app.parse_args("--value.mapping=none", exit_on_error=False)


def test_bind_none_string_pydantic_mutating_before_validator(app, assert_parse_args):
    class Mutating(pydantic.BaseModel):
        text: str = ""
        mapping: dict[str, int] | None = {}

        @pydantic.model_validator(mode="before")
        @classmethod
        def pop_text(cls, value):
            return {"text": value.pop("text"), **value}

    @app.default
    def default(value: Mutating):
        pass

    assert_parse_args(default, "--value.text=a --value.mapping=none", Mutating.model_construct(text="a", mapping=None))


@pytest.mark.parametrize(
    "type_hint", [dict[str, int] | None, dict[str, int] | int, dict[str, int] | int | None, list[dict[str, int]]]
)
def test_bind_empty_string_dict_union_raises(app, type_hint):
    """An empty string isn't an empty dict."""

    @app.default
    def default(*, value: type_hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CoercionError):
        app(["--value", ""], exit_on_error=False)


def test_bind_dict_subclass_parses_string(app, assert_parse_args):
    """Unlike ``dict``, a subclass may accept a string."""

    class Pairs(dict):
        def __init__(self, *args):
            super().__init__(pair.split("=") for pair in args[0].split(","))

    @app.default
    def default(*, value: Pairs | None):
        pass

    assert_parse_args(default, "--value a=1,b=2", value=Pairs("a=1,b=2"))
    assert_parse_args(default, "--value none", value=None)


def test_bind_none_string_pydantic_fields_are_independent(app, assert_parse_args):
    """A field that accepts the string keeps it, even if another field needs None."""

    class Text(pydantic.RootModel[str]):
        pass

    class Fields(pydantic.BaseModel):
        text: Text | None = None
        texts: list[str] | None = None
        text_set: MutableSet[str] | None = None
        mapping: dict[str, int] | None = {}

    @app.default
    def default(value: Fields):
        pass

    assert_parse_args(
        default,
        "--value.text=none --value.texts=none --value.text-set=none --value.mapping=none",
        Fields(text=Text("none"), texts=["none"], text_set={"none"}, mapping=None),
    )


class Lenient(pydantic.BaseModel):
    """Expects a mapping, but also accepts None."""

    a: int = 1

    @pydantic.model_validator(mode="before")
    @classmethod
    def from_none(cls, value):
        return {} if value is None else {"a": value.get("a", 1)}


def test_bind_none_string_pydantic_before_validator_expects_mapping(app, assert_parse_args):
    """A validator that crashes on a string doesn't prevent None."""

    @app.default
    def default(value: Lenient | None):
        pass

    assert_parse_args(default, "--value=none", None)


def test_bind_none_string_pydantic_non_optional(app):
    """A validator that accepts None doesn't make a non-optional model optional."""

    @app.default
    def default(value: Lenient):
        pass

    with pytest.raises(AttributeError):
        app.parse_args("--value=none", exit_on_error=False)


class Opaque:
    pass


def _not_none_string(value):
    if value == "none":
        raise ValueError("reserved")
    return value


@pytest.mark.parametrize(
    "hint, default, match",
    [
        (Annotated[str | None, pydantic.AfterValidator(_not_none_string)], None, "reserved"),
        (Annotated[str, pydantic.Field(min_length=9)] | None, None, "at least 9 characters"),  # pyright: ignore[reportOperatorIssue]
        (str | None, pydantic.Field(None, min_length=9), "at least 9 characters"),
    ],
)
def test_bind_none_string_pydantic_constrained_text_is_an_error(app, hint, default, match):
    """Text that fails a constraint is an error rather than None."""
    Fields = pydantic.create_model("Fields", x=(hint, default))

    @app.default
    def default_command(value: Fields):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(ValidationError, match=match):
        app.parse_args("--value.x=none", exit_on_error=False)


def test_bind_none_string_pydantic_text_depends_on_model(app):
    """Text keeps "none" even if its type can't be validated without the rest of the model."""

    def add_prefix(value, info: pydantic.ValidationInfo):
        return info.data["prefix"] + value

    class Fields(pydantic.BaseModel):
        model_config = pydantic.ConfigDict(arbitrary_types_allowed=True)

        prefix: str = "p-"
        prefixed: Annotated[str | None, pydantic.AfterValidator(add_prefix)] = None
        arbitrary: Opaque | str | None = None
        mapping: dict[str, int] | None = {}

    @app.default
    def default(value: Fields):
        return value

    result = app("--value.prefixed=none --value.arbitrary=none --value.mapping=none", exit_on_error=False)
    assert (result.prefixed, result.arbitrary, result.mapping) == ("p-none", "none", None)
