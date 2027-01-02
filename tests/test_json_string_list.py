import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Annotated, Any, NamedTuple, TypedDict

import pytest
from attrs import define

from cyclopts import CoercionError, CycloptsError, MissingArgumentError, Parameter, ValidationError, convert
from cyclopts.config import Dict

LIST_STR_LIKE_TYPES = [
    pytest.param(list, id="list"),
    pytest.param(list[str], id="list[str]"),
    pytest.param(list[str] | None, id="list[str]|None"),
    pytest.param(Sequence, id="Sequence"),
    pytest.param(Sequence[str], id="Sequence[str]"),
    pytest.param(Sequence[str] | None, id="Sequence[str]|None"),
    pytest.param(Iterable, id="Iterable"),
    pytest.param(Iterable[str], id="Iterable[str]"),
    pytest.param(Iterable[str] | None, id="Iterable[str]|None"),
]


@dataclass
class User:
    name: str
    age: int


@dataclass
class Record:
    name: str
    data: Any


class Point(NamedTuple):
    x: int
    y: int


class Line(NamedTuple):
    start: Point
    end: Point


@dataclass
class Box:
    corner: tuple[int, int]
    label: str
    note: str = ""


@dataclass
class Span:
    start: int
    stop: int
    step: int = 1


@dataclass
class Server:
    host: str
    port: int = 80
    tls: bool = False


def _json_lines(type_, tokens):
    points = [Point(*json.loads(token.value)) for token in tokens]
    return [Line(*points)]


def _json_complex(type_, tokens):
    return complex(*json.loads(tokens[0].value))


JsonComplex = Annotated[complex, Parameter(n_tokens=1, converter=_json_complex)]


@pytest.mark.parametrize(
    "cmd_str",
    [
        "--values=[1,2,3]",
        "--values [1,2,3]",
        "--values [1,2] --values [3]",
        "--values [1] --values '[2, 3]'",
        "--values 1 --values [2,3]",
        "--values [1] --values [2] --values [3]",
    ],
)
@pytest.mark.parametrize("json_list", [None, True])
def test_json_list_cli_str(app, assert_parse_args, cmd_str, json_list):
    @app.default
    def main(values: Annotated[list[int], Parameter(json_list=json_list)]):
        pass

    assert_parse_args(main, cmd_str, [1, 2, 3])


@pytest.mark.parametrize("annotation", LIST_STR_LIKE_TYPES)
def test_json_list_str_none(app, assert_parse_args, annotation):
    """A ``list`` or ``list[str]`` annotation should **not** be set-able via json-string by default.

    May change in v4.
    """

    @app.default
    def main(values: annotation):  # pyright: ignore
        pass

    assert_parse_args(main, ['["foo", "bar"]'], ['["foo", "bar"]'])


def test_json_list_optional_int(app, assert_parse_args):
    @app.default
    def main(values: list[int | None]):  # pyright: ignore
        pass

    assert_parse_args(main, ["[1, null, 2]"], [1, None, 2])


@pytest.mark.parametrize("annotation", LIST_STR_LIKE_TYPES)
def test_json_list_str_cli_str_true(app, assert_parse_args, annotation):
    @app.default
    def main(values: Annotated[annotation, Parameter(json_list=True)]):  # pyright: ignore
        pass

    assert_parse_args(main, ['["foo", "bar"]'], ["foo", "bar"])


@pytest.mark.parametrize("annotation", [list, list[str]])
def test_json_list_str_cli_str_false(app, assert_parse_args, annotation):
    @app.default
    def main(values: Annotated[annotation, Parameter(json_list=False)]):  # pyright: ignore
        pass

    assert_parse_args(main, ['["foo", "bar"]'], ['["foo", "bar"]'])


@pytest.mark.parametrize(
    "env_str",
    [
        "[1,2,3]",
        "[1, 2, 3]",
    ],
)
@pytest.mark.parametrize("json_list", [None, True])
def test_json_list_env_str(app, assert_parse_args, env_str, monkeypatch, json_list):
    monkeypatch.setenv("VALUES", env_str)

    @app.default
    def main(values: Annotated[list[int], Parameter(env_var="VALUES", json_list=json_list)]):
        pass

    assert_parse_args(main, "", [1, 2, 3])


def test_json_list_of_dataclass_array(app, assert_parse_args):
    """Test JSON array input for list of dataclasses."""

    @app.default
    def main(values: list[User]):
        pass

    assert_parse_args(
        main,
        ["--values", '[{"name": "Alice", "age": 30}, {"name": "Bob", "age": 40}]'],
        [User("Alice", 30), User("Bob", 40)],
    )


def test_json_list_of_dataclass_env_var(app, assert_parse_args, monkeypatch):
    """Test JSON array from environment variable for list of dataclasses."""
    monkeypatch.setenv("USERS", '[{"name": "Alice", "age": 30}, {"name": "Bob", "age": 40}]')

    @app.default
    def main(values: Annotated[list[User], Parameter(env_var="USERS")]):
        pass

    assert_parse_args(main, "", [User("Alice", 30), User("Bob", 40)])


def test_json_list_of_dataclass_individual(app, assert_parse_args):
    """Test multiple individual JSON objects for list of dataclasses."""

    @app.default
    def main(values: list[User]):
        pass

    assert_parse_args(
        main,
        ["--values", '{"name": "Alice", "age": 30}', "--values", '{"name": "Bob", "age": 40}'],
        [User("Alice", 30), User("Bob", 40)],
    )


def test_json_list_of_dataclass_mixed(app, assert_parse_args):
    """Test mixing individual JSON objects with JSON arrays."""

    @app.default
    def main(values: list[User]):
        pass

    assert_parse_args(
        main,
        [
            "--values",
            '{"name": "Alice", "age": 30}',
            "--values",
            '[{"name": "Bob", "age": 40}, {"name": "Charlie", "age": 50}]',
            "--values",
            '{"name": "David", "age": 60}',
        ],
        [User("Alice", 30), User("Bob", 40), User("Charlie", 50), User("David", 60)],
    )


def test_json_list_of_dataclass_empty_array(app, assert_parse_args):
    """Test empty JSON array for list of dataclasses."""

    @app.default
    def main(values: list[User] | None = None):  # pyright: ignore
        pass

    assert_parse_args(main, ["--values", "[]"], [])


def test_json_list_of_dataclass_single_element_array(app, assert_parse_args):
    """Test single-element JSON array."""

    @app.default
    def main(values: list[User]):
        pass

    assert_parse_args(
        main,
        ["--values", '[{"name": "Alice", "age": 30}]'],
        [User("Alice", 30)],
    )


# =============================================================================
# Error Cases
# =============================================================================


def test_json_list_malformed_json_array(app):
    """Test that malformed JSON array raises appropriate error."""

    @app.default
    def main(values: list[User]):
        pass

    # Missing closing bracket
    with pytest.raises(CycloptsError):
        app(["--values", '[{"name": "Alice", "age": 30}'], exit_on_error=False)


def test_json_list_malformed_json_object(app):
    """Test that malformed JSON object raises appropriate error."""

    @app.default
    def main(values: list[User]):
        pass

    # Missing closing brace
    with pytest.raises(CycloptsError):
        app(["--values", '{"name": "Alice", "age": 30'], exit_on_error=False)


def test_json_list_malformed_json_array_env_var(app, monkeypatch):
    """Test that malformed JSON array from environment variable raises appropriate error."""
    # Missing closing bracket
    monkeypatch.setenv("USERS", '[{"name": "Alice", "age": 30}')

    @app.default
    def main(values: Annotated[list[User], Parameter(env_var="USERS")]):
        pass

    with pytest.raises(CycloptsError):
        app([], exit_on_error=False)


def test_json_list_malformed_json_object_env_var(app, monkeypatch):
    """Test that malformed JSON object from environment variable raises appropriate error."""
    # Missing closing brace
    monkeypatch.setenv("USER", '{"name": "Alice", "age": 30')

    @app.default
    def main(value: Annotated[User, Parameter(env_var="USER")]):
        pass

    with pytest.raises(CycloptsError):
        app([], exit_on_error=False)


def test_json_list_invalid_json_syntax(app):
    """Test that invalid JSON syntax raises appropriate error with helpful message."""

    @app.default
    def main(values: list[User]):
        pass

    # Invalid JSON - single quotes instead of double quotes
    with pytest.raises(CycloptsError) as exc_info:
        app(["--values", "{'name': 'Alice', 'age': 30}"], exit_on_error=False)

    # Should show it's invalid JSON with context
    error_str = str(exc_info.value)
    assert "Invalid JSON for User" in error_str
    assert "'" in error_str  # Should show the problematic quote
    assert "^" in error_str  # Should have error marker
    assert "Hint: JSON requires double quotes" in error_str  # Should provide hint


def test_json_invalid_syntax_env_var(app, monkeypatch):
    """Test that invalid JSON syntax from environment variable raises appropriate error."""
    # Invalid JSON - Python-style boolean
    monkeypatch.setenv("USER", '{"name": "Alice", "age": 30, "active": True}')

    @app.default
    def main(value: Annotated[User, Parameter(env_var="USER")]):
        pass

    with pytest.raises(CycloptsError) as exc_info:
        app([], exit_on_error=False)

    error_str = str(exc_info.value)
    # Environment variables have a different error message format
    assert "Invalid value for USER" in error_str
    assert "JSONDecodeError" in error_str
    assert "True" in error_str


def test_json_list_python_style_booleans(app):
    """Test that Python-style booleans (True/False) in JSON raise appropriate error.

    JSON requires lowercase 'true' and 'false', not Python's 'True' and 'False'.
    This test ensures we properly handle this common mistake with clear, specific error messages.
    """

    @dataclass
    class Item:
        enabled: bool
        disabled: bool
        name: str

    @app.default
    def main(values: list[Item]):
        pass

    # Test Python-style True - should fail with specific message
    with pytest.raises(CycloptsError) as exc_info:
        app(["--values", '{"enabled": True, "disabled": false, "name": "test"}'], exit_on_error=False)

    error_str = str(exc_info.value)
    assert "Invalid JSON for Item" in error_str
    assert "True" in error_str  # Should show the problematic part
    assert "^" in error_str  # Should have error marker
    assert "Hint: Use lowercase 'true' instead of Python's True" in error_str

    # Test Python-style False - should fail with specific message
    with pytest.raises(CycloptsError) as exc_info:
        app(["--values", '{"enabled": true, "disabled": False, "name": "test"}'], exit_on_error=False)

    error_str = str(exc_info.value)
    assert "Invalid JSON for Item" in error_str
    assert "False" in error_str  # Should show the problematic part
    assert "^" in error_str  # Should have error marker
    assert "Hint: Use lowercase 'false' instead of Python's False" in error_str

    # Valid JSON with lowercase booleans should work correctly
    _, bound, _ = app.parse_args(["--values", '{"enabled": true, "disabled": false, "name": "test"}'])
    assert bound.arguments["values"] == [Item(enabled=True, disabled=False, name="test")]


def test_json_list_python_none(app):
    """Test that Python's None in JSON raises appropriate error with specific hint."""

    @dataclass
    class Config:
        name: str
        value: int | None

    @app.default
    def main(values: list[Config]):
        pass

    # Python-style None should fail (invalid JSON)
    with pytest.raises(CycloptsError) as exc_info:
        app(["--values", '{"name": "test", "value": None}'], exit_on_error=False)

    # The error message should provide specific hint for None
    error_str = str(exc_info.value)
    assert "Invalid JSON for Config" in error_str
    assert "None" in error_str  # Should show the problematic part
    assert "^" in error_str  # Should have error marker
    assert "Hint: Use 'null' instead of Python's None" in error_str

    # Valid JSON with null should work correctly
    _, bound, _ = app.parse_args(["--values", '{"name": "test", "value": null}'])
    assert bound.arguments["values"] == [Config(name="test", value=None)]


def test_json_list_type_mismatch_in_field(app):
    """Test that type mismatches in JSON fields now raise errors consistently.

    After the fix, both single dataclasses and lists of dataclasses
    perform type conversion and validation on JSON fields.
    """

    @app.default
    def main(values: list[User]):
        pass

    # Age should be int, "thirty" can't be converted
    with pytest.raises(CycloptsError):
        app(["--values", '{"name": "Alice", "age": "thirty"}'], exit_on_error=False)


def test_json_list_type_conversion_success(app, assert_parse_args):
    """Test that valid type conversions work for JSON fields in lists.

    String "25" should be converted to int 25.
    """

    @app.default
    def main(values: list[User]):
        pass

    # Age "25" should be converted to int 25
    assert_parse_args(
        main,
        ["--values", '{"name": "Alice", "age": "25"}'],
        [User("Alice", 25)],  # age is converted to int
    )


@pytest.mark.parametrize(
    "token, missing",
    [
        ('{"name": "Alice"}', "--values.age"),
        ('[{"name": "Alice"}]', "--values.age"),
        ("{}", "--values.name"),
    ],
)
def test_json_list_missing_required_field(app, token, missing):
    """A JSON element missing a required field raises ``MissingArgumentError`` naming the nested option."""

    @app.default
    def main(values: list[User]):
        pass

    with pytest.raises(MissingArgumentError) as exc_info:
        app(["--values", token], exit_on_error=False)

    assert missing in str(exc_info.value)


def test_json_list_missing_required_field_env_var(app, monkeypatch):
    monkeypatch.setenv("USERS", '[{"name": "Alice"}]')

    @app.default
    def main(values: Annotated[list[User], Parameter(env_var="USERS")]):
        pass

    with pytest.raises(MissingArgumentError):
        app([], exit_on_error=False)


def test_json_list_extra_field_rejected(app):
    """Test that extra fields in JSON are rejected.

    This ensures consistent validation between single dataclass and list[dataclass].
    Extra fields in JSON should raise an error to catch typos and invalid data.
    """

    @app.default
    def main(values: list[User]):
        pass

    # Extra field 'city' should be rejected
    with pytest.raises(CycloptsError) as exc_info:
        app(["--values", '{"name": "Alice", "age": 30, "city": "NYC"}'], exit_on_error=False)

    error_str = str(exc_info.value)
    assert 'Unknown field "city"' in error_str
    assert "User" in error_str


def test_json_list_null_value_in_array(app):
    """Test that null values in JSON array are handled appropriately."""

    @app.default
    def main(values: list[User]):
        pass

    # Null is not a valid User object
    with pytest.raises(CycloptsError):
        app(["--values", '[{"name": "Alice", "age": 30}, null]'], exit_on_error=False)


def test_json_list_wrong_type_in_array(app):
    """Test that wrong types in JSON array are caught."""

    @app.default
    def main(values: list[User]):
        pass

    # String instead of object
    with pytest.raises(CycloptsError):
        app(["--values", '["Alice", "Bob"]'], exit_on_error=False)


def test_json_list_nested_array_raises(app):
    """An array nested in the JSON array isn't a dataclass object, so it is an error rather than an empty list."""

    @app.default
    def main(values: list[User]):
        pass

    with pytest.raises(CoercionError, match="expected multiple of 2 but got 1"):
        app(["--values", '[[{"name": "Alice", "age": 30}]]'], exit_on_error=False, print_error=False)


@pytest.mark.parametrize(
    "annotation, value, expected",
    [
        (list[tuple[int, int]], "[[1, 2], [3, 4]]", [(1, 2), (3, 4)]),
        (tuple[tuple[int, int], ...], "[[1, 2], [3, 4]]", ((1, 2), (3, 4))),
        (set[tuple[str, int]], '[["[a", 1]]', {("[a", 1)}),
        (list[tuple[tuple[int, int], bool]], "[[[1, 2], true]]", [((1, 2), True)]),
        (list[tuple[str, Any]], '[["a", [1, 2]]]', [("a", "[1, 2]")]),
        (list[Record], '[["a", [1, 2]]]', [Record("a", "[1, 2]")]),
        (list[tuple[str, JsonComplex]], '[["a", [1, 2]]]', [("a", 1 + 2j)]),
        (list[tuple[JsonComplex, JsonComplex]], "[[[1, 2], [3, 4]]]", [(1 + 2j, 3 + 4j)]),
        (list[tuple[tuple[int, int], JsonComplex]], "[[[1, 2], [3, 4]]]", [((1, 2), 3 + 4j)]),
        (list[Line], "[[[1, 2], [3, 4]]]", [Line(Point(1, 2), Point(3, 4))]),
        (list[Box], '[[[1, 2], "a"]]', [Box((1, 2), "a")]),
        (
            list[tuple[tuple[int, int], Line]],
            "[[[1, 2], [[3, 4], [5, 6]]]]",
            [((1, 2), Line(Point(3, 4), Point(5, 6)))],
        ),
    ],
)
def test_json_list_of_tuples(app, assert_parse_args, monkeypatch, annotation, value, expected):
    """A list given to a member of a tuple or class is flattened only if that member takes several tokens."""

    @app.default
    def main(*, values: Annotated[annotation, Parameter(env_var="VALUES")]):  # pyright: ignore
        pass

    assert_parse_args(main, ["--values", value], values=expected)
    monkeypatch.setenv("VALUES", value)
    assert_parse_args(main, [], values=expected)
    monkeypatch.delenv("VALUES")
    app.config = Dict({"values": json.loads(value)})
    assert_parse_args(main, [], values=expected)


@pytest.mark.parametrize(
    "annotation, value, expected",
    [
        (list[Span], "[[0, 10, 2], [5, 20, 3]]", [Span(0, 10, 2), Span(5, 20, 3)]),
        (list[Span], "[[0, 10], [5, 20, 3]]", [Span(0, 10), Span(5, 20, 3)]),
        (list[Span] | None, "[[0, 10, 2], [5, 20, 3]]", [Span(0, 10, 2), Span(5, 20, 3)]),
        (list[Span | None], "[[0, 10, 2], [5, 20]]", [Span(0, 10, 2), Span(5, 20)]),
        (tuple[Span, ...], "[[0, 10, 2], [5, 20]]", (Span(0, 10, 2), Span(5, 20))),
        (dict[str, list[Span]], '{"a": [[0, 10, 2], [5, 20]]}', {"a": [Span(0, 10, 2), Span(5, 20)]}),
        (
            list[Server],
            '[["web", 8080], ["db", 5432, true], ["cache"]]',
            [Server("web", 8080), Server("db", 5432, True), Server("cache")],
        ),
        (list[Box], '[[[1, 2], "a", "b"], [[3, 4], "c"]]', [Box((1, 2), "a", "b"), Box((3, 4), "c")]),
        (list[tuple[int, ...]], "[[1, 2], [3]]", [(1, 2), (3,)]),
        (list[list[int]], "[[1, 2], [3]]", [[1, 2], [3]]),
    ],
)
def test_json_list_of_elements_with_different_lengths(app, assert_parse_args, monkeypatch, annotation, value, expected):
    """Each nested list is one element, including the values of its optional fields."""

    @app.default
    def main(*, values: Annotated[annotation, Parameter(env_var="VALUES")]):  # pyright: ignore
        pass

    assert_parse_args(main, ["--values", value], values=expected)
    monkeypatch.setenv("VALUES", value)
    assert_parse_args(main, [], values=expected)
    monkeypatch.delenv("VALUES")
    app.config = Dict({"values": json.loads(value)})
    assert_parse_args(main, [], values=expected)


def test_json_list_of_elements_with_different_lengths_var_positional(app, assert_parse_args, monkeypatch):
    @app.default
    def main(*values: Annotated[Span, Parameter(env_var="VALUES")]):
        pass

    monkeypatch.setenv("VALUES", "[[0, 10, 2], [5, 20]]")
    assert_parse_args(main, [], Span(0, 10, 2), Span(5, 20))


def test_json_list_mixed_objects_and_lists(app, assert_parse_args):
    @app.default
    def main(*, values: list[Span]):
        pass

    app.config = Dict({"values": [[0, 10, 2], {"start": 5, "stop": 20}]})
    assert_parse_args(main, [], values=[Span(0, 10, 2), Span(5, 20)])


def test_json_variable_length_tuple_of_objects(app, assert_parse_args):
    @app.default
    def main(*, values: tuple[Span, ...]):
        pass

    value = '[{"start": 0, "stop": 10, "step": 2}, {"start": 5, "stop": 20}]'
    assert_parse_args(main, ["--values", value], values=(Span(0, 10, 2), Span(5, 20)))


def test_json_list_n_tokens_converter_receives_unflattened_fields(app, assert_parse_args):
    """An element that already has ``n_tokens`` values is passed to the converter as is."""

    @app.default
    def main(*, values: Annotated[list[Line], Parameter(n_tokens=2, converter=_json_lines)]):
        pass

    app.config = Dict({"values": [[[1, 2], [3, 4]]]})
    assert_parse_args(main, [], values=[Line(Point(1, 2), Point(3, 4))])


def test_json_list_flat_tuple_with_list_member(app, assert_parse_args):
    @app.default
    def main(*, values: list[tuple[str, JsonComplex]]):
        pass

    assert_parse_args(main, ["--values", '["a", [1, 2]]'], values=[("a", 1 + 2j)])


@pytest.mark.parametrize("annotation", [list[tuple[int, int]], list[tuple[str, str]]])
@pytest.mark.parametrize(
    "value", ["[[1, 2], [3]]", "[[1, 2], []]", "[[]]", "[[1, 2], [], []]", "[[1], [2]]", "[[1, 2, 3], [4]]"]
)
def test_json_list_of_incomplete_tuples_raises(app, annotation, value):
    @app.default
    def main(*, values: annotation):  # pyright: ignore
        pass

    with pytest.raises(CoercionError, match="expected multiple of 2"):
        app(["--values", value], exit_on_error=False, print_error=False)


def test_json_list_of_incomplete_tuples_var_positional_raises(app, monkeypatch):
    @app.default
    def main(*values: Annotated[tuple[int, int], Parameter(env_var="VALUES")]):
        pass

    monkeypatch.setenv("VALUES", "[[1, 2], [3]]")
    with pytest.raises(CoercionError, match="VALUES: .* expected multiple of 2 but got 1"):
        app([], exit_on_error=False, print_error=False)


# =============================================================================
# Single Dataclass JSON Error Cases
# =============================================================================


def test_json_single_dataclass_malformed(app):
    """Test that malformed JSON for single dataclass raises error."""

    @app.default
    def main(user: User):
        pass

    # Missing closing brace
    with pytest.raises(CycloptsError):
        app(["--user", '{"name": "Alice", "age": 30'], exit_on_error=False)


def test_json_single_dataclass_type_mismatch(app):
    """Test that type mismatches in single dataclass JSON raise errors.

    Cyclopts attempts to convert dataclass field values to their proper types
    after JSON parsing. If a value can't be converted (e.g., "thirty" to int),
    an error is raised.
    """

    @app.default
    def main(user: User):
        pass

    # Age should be int, "thirty" can't be converted
    with pytest.raises(CycloptsError):
        app(["--user", '{"name": "Alice", "age": "thirty"}'], exit_on_error=False)


def test_json_single_dataclass_type_conversion_success(app, assert_parse_args):
    """Test that valid type conversions work for JSON fields in single dataclass.

    String "25" should be converted to int 25, matching list behavior.
    """

    @app.default
    def main(user: User):
        pass

    # Age "25" should be converted to int 25
    assert_parse_args(
        main,
        ["--user", '{"name": "Bob", "age": "25"}'],
        User("Bob", 25),  # age is converted to int
    )


def test_json_single_dataclass_missing_field(app):
    """Test that missing required fields in single dataclass JSON raise errors."""

    @app.default
    def main(user: User):
        pass

    # Missing required 'age' field
    with pytest.raises(CycloptsError):
        app(["--user", '{"name": "Alice"}'], exit_on_error=False)


# =============================================================================
# Edge Cases for Type Conversion Consistency
# =============================================================================


def test_json_list_with_float_to_int_conversion(app, assert_parse_args):
    """Test that float values in JSON are handled properly for int fields."""

    @app.default
    def main(values: list[User]):
        pass

    # 30.0 should work (converts to 30)
    assert_parse_args(
        main,
        ["--values", '{"name": "Alice", "age": 30.0}'],
        [User("Alice", 30)],
    )


def test_json_list_with_bool_field(app, assert_parse_args):
    """Test dataclass with boolean field conversion."""

    @dataclass
    class Config:
        enabled: bool
        count: int

    @app.default
    def main(configs: list[Config]):
        pass

    # Test various boolean representations
    assert_parse_args(
        main,
        ["--configs", '[{"enabled": true, "count": 5}, {"enabled": false, "count": 10}]'],
        [Config(True, 5), Config(False, 10)],
    )


def test_json_mixed_list_and_single_objects(app, assert_parse_args):
    """Test that mixed JSON arrays and objects work correctly with type conversion."""

    @app.default
    def main(values: list[User]):
        pass

    # Mix of array and individual objects with string ages that need conversion
    assert_parse_args(
        main,
        [
            "--values",
            '[{"name": "Alice", "age": "30"}]',
            "--values",
            '{"name": "Bob", "age": "25"}',
        ],
        [User("Alice", 30), User("Bob", 25)],
    )


@dataclass
class Inner:
    a: str


@dataclass
class Outer:
    inner: list[Inner]
    tags: list[str]
    pt: tuple[int, int]
    meta: dict[str, int]


OUTER_JSON = '{"inner": [{"a": "x"}], "tags": ["t"], "pt": [1, 2], "meta": {"k": 3}}'
OUTER = Outer(inner=[Inner(a="x")], tags=["t"], pt=(1, 2), meta={"k": 3})


@pytest.mark.parametrize("token", [f"[{OUTER_JSON}]", OUTER_JSON], ids=["array", "object"])
def test_json_list_of_dataclass_with_nested_collections(app, assert_parse_args, token):
    """Regression test for https://github.com/BrianPugh/cyclopts/issues/953

    Collection-typed fields inside a ``list[dataclass]`` element bound from a single
    JSON token must be converted element-wise rather than dropped or stringified.
    """

    @app.default
    def main(*, xs: list[Outer] | None = None):
        pass

    assert_parse_args(main, ["--xs", token], xs=[OUTER])


def test_json_list_of_dataclass_with_nested_collections_env_var(app, assert_parse_args, monkeypatch):
    """The env-var source carries a non-option keyword, exercising the fallback root name."""
    monkeypatch.setenv("XS", f"[{OUTER_JSON}]")

    @app.default
    def main(*, xs: Annotated[list[Outer], Parameter(env_var="XS")] | None = None):
        pass

    assert_parse_args(main, "", xs=[OUTER])


def test_json_single_and_list_of_dataclass_agree(app, assert_parse_args):
    """The same JSON object must convert identically whether bound to ``T`` or an element of ``list[T]``."""

    @app.default
    def main(*, single: Outer | None = None, many: list[Outer] | None = None):
        pass

    assert_parse_args(main, ["--single", OUTER_JSON, "--many", f"[{OUTER_JSON}]"], single=OUTER, many=[OUTER])

    with pytest.raises(CoercionError) as single_exc:
        app(["--single", '{"inner": [], "tags": [], "pt": [1, "x"], "meta": {}}'], exit_on_error=False)
    with pytest.raises(CoercionError) as many_exc:
        app(["--many", '[{"inner": [], "tags": [], "pt": [1, "x"], "meta": {}}]'], exit_on_error=False)

    assert "[single][pt]" in str(single_exc.value)
    assert "[many][pt]" in str(many_exc.value)


def test_json_list_deeply_nested_missing_required_field(app):
    """A required field missing two levels down (inside a ``list[Inner]`` field of an element) is not silently accepted."""

    @app.default
    def main(*, xs: list[Outer] | None = None):
        pass

    with pytest.raises(MissingArgumentError):
        app(["--xs", '[{"inner": [{}], "tags": [], "pt": [1, 2], "meta": {}}]'], exit_on_error=False)


@dataclass(frozen=True)
class FrozenInner:
    a: str


@dataclass(frozen=True)
class FrozenOuter:
    inner: tuple[FrozenInner, ...]


@pytest.mark.parametrize(
    "annotation, expected",
    [
        (list[FrozenOuter], [FrozenOuter((FrozenInner("x"),))]),
        (tuple[FrozenOuter, ...], (FrozenOuter((FrozenInner("x"),)),)),
        (set[FrozenOuter], {FrozenOuter((FrozenInner("x"),))}),
    ],
    ids=["list", "tuple", "set"],
)
def test_json_iterable_of_dataclass_with_nested_collections(app, assert_parse_args, annotation, expected):
    @app.default
    def main(*, xs: annotation | None = None):  # pyright: ignore
        pass

    assert_parse_args(main, ["--xs", '[{"inner": [{"a": "x"}]}]'], xs=expected)


@define
class AttrsInner:
    a: str


@define
class AttrsOuter:
    inner: list[AttrsInner]


class TypedDictOuter(TypedDict):
    nums: list[int]


@pytest.mark.parametrize(
    "annotation, token, expected",
    [
        (list[AttrsOuter], '[{"inner": [{"a": "x"}]}]', [AttrsOuter(inner=[AttrsInner(a="x")])]),
        (list[TypedDictOuter], '[{"nums": [1, 2]}]', [{"nums": [1, 2]}]),
    ],
    ids=["attrs", "TypedDict"],
)
def test_json_list_of_structured_element_with_nested_collections(app, assert_parse_args, annotation, token, expected):
    @app.default
    def main(*, xs: annotation | None = None):  # pyright: ignore
        pass

    assert_parse_args(main, ["--xs", token], xs=expected)


def test_json_list_element_class_level_validator_runs(app):
    """A ``@Parameter(validator=...)`` on the element type runs for JSON-object elements."""

    def reject(type_, value):
        raise ValueError("rejected")

    @Parameter(validator=reject)
    @dataclass
    class Item:
        a: str

    @app.default
    def main(*, xs: list[Item] | None = None):
        pass

    with pytest.raises(ValidationError, match="rejected"):
        app(["--xs", '[{"a": "x"}]'], exit_on_error=False)


def test_json_list_element_positional_only_init_field(app, assert_parse_args):
    class Item:
        def __init__(self, a: str, /, b: int = 0):
            self.a, self.b = a, b

        def __eq__(self, other):
            return (self.a, self.b) == (other.a, other.b)

    @app.default
    def main(*, xs: list[Item] | None = None):
        pass

    assert_parse_args(main, ["--xs", '[{"a": "x", "b": 2}]'], xs=[Item("x", b=2)])


@pytest.mark.parametrize("as_list", [False, True], ids=["single", "list"])
def test_json_null_for_nested_model_and_collection_fields(app, assert_parse_args, as_list):
    """A JSON ``null`` for an optional nested model or collection field yields ``None``,
    both for a top-level model and for elements of a list of models.
    """

    @dataclass
    class Inner:
        a: str

    @dataclass
    class Outer:
        inner: Inner | None
        tags: list[str] | None = None

    annotation = list[Outer] if as_list else Outer

    @app.default
    def main(*, xs: annotation | None = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    payload = '{"inner": null, "tags": null}'
    expected = Outer(inner=None, tags=None)
    if as_list:
        assert_parse_args(main, ["--xs", f"[{payload}]"], xs=[expected])
    else:
        assert_parse_args(main, ["--xs", payload], xs=expected)


class Color(str, Enum):
    RED = "red"
    DARK_BLUE = "dark-blue"


@pytest.mark.parametrize("annotation", [list[Color], list[Color] | None, list[Color | None]])
def test_json_list_str_enum(app, assert_parse_args, annotation, monkeypatch):
    """An enum with ``str`` members doesn't accept arbitrary text, so it's parsed like any other enum."""

    @app.default
    def main(colors: Annotated[annotation, Parameter(env_var="COLORS")]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    expected = [Color.RED, Color.DARK_BLUE]
    assert_parse_args(main, ["--colors", '["red", "dark-blue"]'], expected)
    assert_parse_args(main, "--colors red --colors dark-blue", expected)
    monkeypatch.setenv("COLORS", '["red", "dark-blue"]')
    assert_parse_args(main, "", expected)


def test_json_list_str_enum_or_str(app, assert_parse_args):
    """Any text is a valid ``str``, so it's not parsed as JSON."""

    @app.default
    def main(colors: list[Color | str]):
        pass

    assert_parse_args(main, ["--colors", '["red"]'], ['["red"]'])


def test_json_dict_env_var_union_with_str_enum(app, assert_parse_args, monkeypatch):
    @dataclass
    class User:
        name: str
        age: int

    @app.default
    def main(*, user: Annotated[User | Color, Parameter(env_var="USER_JSON")]):
        pass

    monkeypatch.setenv("USER_JSON", '{"name": "Bob", "age": 5}')
    assert_parse_args(main, "", user=User("Bob", 5))
    monkeypatch.setenv("USER_JSON", "red")
    assert_parse_args(main, "", user=Color.RED)


@pytest.mark.parametrize(
    "annotation, payload, expected",
    [
        (dict[str, list[tuple[int, int]]], '{"a": [[1, 2], [3, 4]]}', {"a": [(1, 2), (3, 4)]}),
        (dict[str, set[tuple[int, int]]], '{"a": [[1, 2], [3, 4]]}', {"a": {(1, 2), (3, 4)}}),
        (dict[str, tuple[tuple[int, int], ...]], '{"a": [[1, 2], [3, 4]]}', {"a": ((1, 2), (3, 4))}),
        (
            dict[str, list[tuple[tuple[int, int], int]]],
            '{"a": [[[1, 2], 3], [[4, 5], 6]]}',
            {"a": [((1, 2), 3), ((4, 5), 6)]},
        ),
        (
            dict[str, list[tuple[int, int]] | None],
            '{"a": [[1, 2], [3, 4]], "b": null}',
            {"a": [(1, 2), (3, 4)], "b": None},
        ),
    ],
    ids=["list", "set", "tuple", "nested_tuple", "optional_value"],
)
def test_dict_value_json_list_of_tuples(app, assert_parse_args, monkeypatch, annotation, payload, expected):
    @app.default
    def main(*, items: Annotated[annotation, Parameter(env_var="ITEMS")]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(main, ["--items", payload], items=expected)

    monkeypatch.setenv("ITEMS", payload)
    assert_parse_args(main, [], items=expected)


@pytest.mark.parametrize(
    "annotation, payload, expected",
    [
        (dict[str, list[tuple[int, int]]], '{"a": [[1, 2], [3, 4]]}', {"a": [(1, 2), (3, 4)]}),
        (dict[str, set[tuple[int, int]]], '{"a": [[1, 2], [3, 4]]}', {"a": {(1, 2), (3, 4)}}),
        (
            dict[str, list[tuple[tuple[int, int], int]]],
            '{"a": [[[1, 2], 3], [[4, 5], 6]]}',
            {"a": [((1, 2), 3), ((4, 5), 6)]},
        ),
    ],
    ids=["list", "set", "nested_tuple"],
)
def test_dict_value_config_and_keyed_list_of_tuples(app, assert_parse_args, tmp_path, annotation, payload, expected):
    import json

    from cyclopts import App, config

    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"items": json.loads(payload)}))

    @app.default
    def main(*, items: annotation):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(main, ["--items.a", payload.split('"a": ', 1)[1].rstrip("}")], items=expected)

    app_cfg = App(config=config.Json(cfg))
    app_cfg.default(main)
    _, bound, _ = app_cfg.parse_args([])
    assert bound.arguments["items"] == expected


@pytest.mark.parametrize(
    "annotation, payload",
    [
        (dict[str, list[tuple[int, int]]], '{"a": [[]]}'),
        (dict[str, list[tuple[int, int]]], '{"a": [[1]]}'),
        (dict[str, list[tuple[tuple[int, int], tuple[int, int]]]], '{"a": [[[1, 2, 3], [4]]]}'),
        (dict[str, list[int]], '{"a": [[1, 2]]}'),
    ],
    ids=["empty_tuple", "incomplete_tuple", "uneven_nested_tuples", "nested_list_for_scalar"],
)
def test_dict_value_invalid_nested_json_list_raises(app, tmp_path, annotation, payload):
    import json

    from cyclopts import App, config

    @app.default
    def main(*, items: annotation):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CycloptsError):
        app(["--items", payload], exit_on_error=False)

    cfg = tmp_path / "cfg.json"
    cfg.write_text(json.dumps({"items": json.loads(payload)}))
    app_cfg = App(config=config.Json(cfg))
    app_cfg.default(main)
    with pytest.raises(CycloptsError):
        app_cfg([], exit_on_error=False)


@pytest.mark.parametrize("args", [["--items", '{"a": [[1, 2]]}'], ["--items.a", "[[1, 2]]"]])
def test_dict_value_json_list_of_tuples_annotated(app, assert_parse_args, args):
    @app.default
    def main(*, items: dict[str, Annotated[list[tuple[int, int]], Parameter(help="Pairs.")]]):
        pass

    assert_parse_args(main, args, items={"a": [(1, 2)]})


def test_dict_value_annotated_list_of_str_keeps_json_text(app, assert_parse_args):
    @app.default
    def main(*, items: dict[str, Annotated[list[str], Parameter(help="Names.")]]):
        pass

    assert_parse_args(main, ["--items.a", "[1]"], items={"a": ["[1]"]})


def test_dict_value_json_list_of_paths(app, assert_parse_args):
    """A JSON list is split like for a plain ``list[Path]``; other text is a file name."""

    @app.default
    def main(*, items: dict[str, list[Path]]):
        pass

    assert_parse_args(main, ["--items.a", '["x", "y"]'], items={"a": [Path("x"), Path("y")]})
    assert_parse_args(main, ["--items.a", "[id].tsx"], items={"a": [Path("[id].tsx")]})


def test_dict_value_empty_json_list_of_tuples(app, assert_parse_args):
    @app.default
    def main(*, items: dict[str, list[tuple[int, int]]]):
        pass

    assert_parse_args(main, ["--items.a", "[]"], items={"a": []})


@pytest.mark.parametrize(
    "annotation, value, expected",
    [
        (list[tuple[int, int]], "[1, 2, 3, 4]", [(1, 2), (3, 4)]),
        (list[tuple[int, int]], "[]", []),
        (list[tuple[tuple[int, int], tuple[int, int]]], [[0, 0], [1, 1]], [((0, 0), (1, 1))]),
    ],
    ids=["string", "empty_string", "flat_nested_tuple"],
)
def test_config_list_of_tuples_lenient_shapes(annotation, value, expected):
    from cyclopts import App, config

    app = App(config=config.Dict({"items": value}), result_action="return_value")

    @app.default
    def main(*, items: annotation):  # pyright: ignore[reportInvalidTypeForm]
        return items

    assert app([]) == expected


def test_config_dict_of_pydantic_models_list_of_tuples():
    """The fields of a model below a dict key get whole config elements."""
    pydantic = pytest.importorskip("pydantic")
    from cyclopts import App, config

    class Shape(pydantic.BaseModel):
        points: list[tuple[int, int]]
        named: dict[str, list[tuple[int, int]]]

    shape = {"points": [[1, 2], [3, 4]], "named": {"a": [[5, 6]]}}
    app = App(config=config.Dict({"shapes": {"x": shape}}), result_action="return_value")

    @app.default
    def main(*, shapes: dict[str, Shape]):
        return shapes

    assert app([]) == {"x": Shape(points=[(1, 2), (3, 4)], named={"a": [(5, 6)]})}


@pytest.mark.parametrize(
    "hint, cmd, expected",
    [
        (list[int], "--x [] --x 1", [1]),
        (list[int], "--x 1 --x []", [1]),
        (list[int], "1 []", [1]),
        (list[int], "--x [] --x []", []),
        (set[int], "--x [] --x 1", {1}),
        (list[tuple[int, int]], "--x [] --x 1 2", [(1, 2)]),
        (dict[str, list[int]], "--x.a [] --x.a 1 --x.b []", {"a": [1], "b": []}),
    ],
)
def test_empty_json_list_beside_other_values(app, hint, cmd, expected):
    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app(cmd, exit_on_error=False) == expected


def test_empty_json_list_var_positional(app):
    """Each token of ``*args: list[int]`` is its own list."""

    @app.default
    def main(*args: list[int]):
        return args

    assert app("[] 1 []", exit_on_error=False) == ([], [1], [])


@pytest.mark.parametrize(
    "annotation, args, expected",
    [
        (list[dict[str, int]], ["--values", '[{"a": 1}, {"b": 2}]'], [{"a": 1}, {"b": 2}]),
        (list[dict[str, int]], ["--values", '{"a": 1}', "--values", '{"b": 2}'], [{"a": 1}, {"b": 2}]),
        (list[dict[str, dict[str, int]]], ["--values", '[{"a": {"b": 1}}]'], [{"a": {"b": 1}}]),
        (dict[str, list[dict[str, int]]], ["--values", '{"a": [{"b": 1}]}'], {"a": [{"b": 1}]}),
        (list[Mapping[str, int]], ["--values", '[{"a": 1}]'], [{"a": 1}]),
    ],
)
def test_json_list_of_dicts(app, assert_parse_args, annotation, args, expected):
    """A dict element of a JSON list converts like a top-level dict parameter."""

    @app.default
    def main(values: annotation):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(main, args, expected)


def test_json_list_of_dicts_env_var(app, assert_parse_args, monkeypatch):
    monkeypatch.setenv("VALUES", '[{"a": 1}, {"b": 2}]')

    @app.default
    def main(values: Annotated[list[dict[str, int]], Parameter(env_var="VALUES")]):
        pass

    assert_parse_args(main, "", [{"a": 1}, {"b": 2}])


def test_json_list_of_dicts_json_dict_false(app):
    """``Parameter(json_dict=False)`` still turns off JSON-object parsing for dict elements."""

    @app.default
    def main(values: Annotated[list[dict[str, int]], Parameter(json_dict=False)]):
        pass

    with pytest.raises(CoercionError):
        app(["--values", '[{"a": 1}]'], exit_on_error=False, print_error=False)


@pytest.mark.parametrize(
    "annotation, json_dict, value, expected",
    [
        (dict[str, int] | Path, None, '{"a": 1}', {"a": 1}),
        (Path | dict[str, float], None, '{"a": 1}', Path('{"a": 1}')),
        (list[dict[str, int] | None], None, '[{"a": 1}, null]', [{"a": 1}, None]),
        (list[dict[str, int] | User], None, '[{"name": 1, "age": 2}]', [{"name": 1, "age": 2}]),
        (list[User | dict[str, float]], None, '[{"name": "Bob", "age": 2}, {"a": 1}]', [User("Bob", 2), {"a": 1}]),
        (dict[str, int] | str, None, '{"a": 1}', '{"a": 1}'),
        (dict[str, int] | str, True, '{"a": 1}', {"a": 1}),
        (list[dict[str, int]] | str, None, '{"a": 1}', '{"a": 1}'),
        (list[dict[str, int]] | str, True, '{"a": 1}', [{"a": 1}]),
        (list[dict[str, int] | str], None, '{"a": 1}', ['{"a": 1}']),
        (list[dict[str, int] | str], True, '{"a": 1}', [{"a": 1}]),
        (list[dict[str, int] | Path], False, '{"a": 1}', [Path('{"a": 1}')]),
    ],
)
def test_json_object_dict_union(app, assert_parse_args, annotation, json_dict, value, expected):
    """The first matching member wins, but by default a union with ``str`` doesn't parse JSON for a ``dict``."""

    @app.default
    def main(values: Annotated[annotation, Parameter(json_dict=json_dict)]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(main, ["--values", value], expected)


def test_json_object_element_json_dict_false(app, assert_parse_args):
    """An element's own ``Parameter(json_dict=False)`` is respected."""

    @app.default
    def main(values: list[Annotated[dict[str, int] | Path, Parameter(json_dict=False)]]):
        pass

    assert_parse_args(main, ["--values", '[{"a": 1}, "x"]'], [Path('{"a": 1}'), Path("x")])


def test_json_object_str_before_dict_json_dict_true(app, assert_parse_args):
    # ``typing`` caches ``Annotated`` by equality, ignoring a union's order; ``bytes`` keeps this hint unique.
    @app.default
    def main(values: Annotated[str | dict[str, bytes], Parameter(json_dict=True)]):
        pass

    assert_parse_args(main, ["--values", '{"a": 1}'], '{"a": 1}')


@pytest.mark.parametrize("json_dict, expected", [(None, ("x", {"a": 1})), (False, ("", ('{"a": 1}', "x")))])
def test_json_object_dict_union_token_count(app, json_dict, expected):
    """Counting a union's tokens follows ``json_dict`` like the conversion does."""

    @app.default
    def main(rest: str = "", *, values: Annotated[dict[str, int] | tuple[str, str], Parameter(json_dict=json_dict)]):
        return rest, values

    assert app(["--values", '{"a": 1}', "x"], exit_on_error=False) == expected


def test_convert_json_object_dict_union():
    assert convert(dict[str, int] | str, ['{"a": 1}']) == '{"a": 1}'
    assert convert(dict[str, int] | int, ['{"a": 1}']) == {"a": 1}
