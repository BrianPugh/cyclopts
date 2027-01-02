from collections.abc import Mapping, MutableMapping
from typing import Annotated, Any

import pytest

from cyclopts import Parameter
from cyclopts.exceptions import CoercionError, RepeatArgumentError


@pytest.mark.parametrize(
    "type_",
    [
        dict[str, str],
        dict,
        dict,
    ],
)
def test_bind_dict_str_to_str(app, assert_parse_args, type_):
    @app.command
    def foo(d: type_):  # pyright: ignore
        pass

    assert_parse_args(foo, "foo --d.key_1='val1' --d.key-2='val2'", d={"key_1": "val1", "key-2": "val2"})


def test_bind_dict_str_to_int_typing(app, assert_parse_args):
    @app.command
    def foo(d: dict[str, int]):
        pass

    assert_parse_args(foo, "foo --d.key1=7 --d.key2=42", d={"key1": 7, "key2": 42})


def test_bind_dict_str_to_int_builtin(app, assert_parse_args):
    @app.command
    def foo(d: dict[str, int]):
        pass

    assert_parse_args(foo, "foo --d.key1=7 --d.key2=42", d={"key1": 7, "key2": 42})


@pytest.mark.parametrize(
    "hint, cmd_str, expected",
    [
        (dict[str, bool], "--d.a --d.b=true --d.c=no", {"a": True, "b": True, "c": False}),
        (dict[str, bool] | None, "--d.a", {"a": True}),
        (dict[str, list[bool]], "--d.a --d.a=false --d.b", {"a": [True, False], "b": [True]}),
        # These values take a token.
        (dict[str, bool | None], "--d.a true --d.b=none", {"a": True, "b": None}),
        (dict[str, Annotated[bool, Parameter(n_tokens=1)]], "--d.a true --d.b no", {"a": True, "b": False}),
        (dict[str, dict[str, bool]], "--d.a.b true --d.a.c=no", {"a": {"b": True, "c": False}}),
    ],
)
def test_bind_dict_str_to_bool(app, assert_parse_args, hint, cmd_str, expected):
    @app.default
    def foo(d: hint):  # pyright: ignore
        pass

    assert_parse_args(foo, cmd_str, expected)


def test_bind_dict_str_to_bool_does_not_consume_next_token(app, assert_parse_args):
    @app.default
    def foo(name: str, *, d: dict[str, bool]):
        pass

    assert_parse_args(foo, "--d.a true", "true", d={"a": True})


def test_bind_dict_str_to_bool_errors(app):
    @app.default
    def foo(d: dict[str, bool]):
        pass

    with pytest.raises(CoercionError):
        app("--d.a=5", exit_on_error=False, print_error=False)

    with pytest.raises(RepeatArgumentError):
        app("--d.a --d.a=false", exit_on_error=False, print_error=False)


@pytest.mark.parametrize(
    "hint, cmd_str, expected",
    [
        (dict[str, dict[str, tuple[int, int]]], "--d.a.b 1 2 --d.a.c 3 4", {"a": {"b": (1, 2), "c": (3, 4)}}),
        (dict[str, dict[str, list[int]]], "--d.a.b 1 --d.a.b 2", {"a": {"b": [1, 2]}}),
        (dict[str, dict[str, list[bool]]], "--d.a.b true --d.a.b no", {"a": {"b": [True, False]}}),
        (
            Annotated[dict[str, dict[str, list[int]]], Parameter(n_tokens=2)],
            "--d.a.b 1 2 --d.a.b 3 4",
            {"a": {"b": [1, 2, 3, 4]}},
        ),
    ],
)
def test_bind_nested_dict_token_count(app, assert_parse_args, hint, cmd_str, expected):
    """A value below nested keys takes the tokens which its own type needs."""

    @app.default
    def foo(d: hint):  # pyright: ignore
        pass

    assert_parse_args(foo, cmd_str, expected)


@pytest.mark.parametrize("hint", [dict, dict[str, Any]])
def test_bind_nested_dict_untyped_values(app, assert_parse_args, hint):
    """Dotted keys nest below a ``dict`` with untyped values."""

    @app.default
    def main(*, d: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(main, "--d.a 1 --d.b.c 2 --d.b.e.f 3", d={"a": "1", "b": {"c": "2", "e": {"f": "3"}}})


@pytest.mark.parametrize("hint", [dict, dict[str, Any]])
def test_bind_json_dict_untyped_one_element_list(app, assert_parse_args, hint):
    """A JSON list with one element stays a list, like a longer one."""

    @app.default
    def main(*, d: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(
        main, ["--d", '{"a": ["b"], "c": ["d", "e"], "f": "g"}'], d={"a": ["b"], "c": ["d", "e"], "f": "g"}
    )


def test_bind_dict_with_mixed_keys_and_regular_params(app, assert_parse_args):
    """Test that dict parameters with keys work alongside regular parameters."""

    @app.command
    def foo(name: str, config: dict[str, int], count: int):
        pass

    assert_parse_args(
        foo,
        "foo --name=test --config.key1=7 --config.key2=42 --count=3",
        name="test",
        config={"key1": 7, "key2": 42},
        count=3,
    )


def test_bind_dict_value_type_validator(app):
    """A ``dict`` value type's ``Parameter`` validator is honored.

    Every other container honors element-level ``Parameter`` metadata; ``dict``
    used to silently discard it.
    """
    from cyclopts.exceptions import ValidationError
    from cyclopts.types import PositiveInt

    @app.command
    def foo(d: dict[str, PositiveInt]):
        return d

    assert app("foo --d.a=5", exit_on_error=False, result_action="return_value") == {"a": 5}

    with pytest.raises(ValidationError):
        app("foo --d.a=-5", exit_on_error=False, result_action="return_value")


def test_bind_dict_value_type_converter(app):
    """A ``dict`` value type's ``Parameter`` converter is honored."""
    from typing import Annotated

    from cyclopts import Parameter

    def upper_converter(type_, tokens):
        return tokens[0].value.upper()

    @app.command
    def foo(d: dict[str, Annotated[str, Parameter(converter=upper_converter)]]):
        return d

    assert app("foo --d.a=xyz", exit_on_error=False, result_action="return_value") == {"a": "XYZ"}


def test_bind_dict_value_type_validator_nested_in_dataclass(app):
    from dataclasses import dataclass

    from cyclopts.exceptions import ValidationError
    from cyclopts.types import PositiveInt

    @dataclass
    class Config:
        d: dict[str, PositiveInt]

    @app.command
    def foo(config: Config):
        return config

    with pytest.raises(ValidationError):
        app("foo --config.d.a=-5", exit_on_error=False, result_action="return_value")


@pytest.mark.parametrize(
    "cmd_str, expected",
    [
        ('--d=\'{"a": 1, "b": 2}\'', {"a": 1, "b": 2}),
        ("--d={}", {}),
    ],
)
def test_bind_dict_from_cli_json(app, assert_parse_args, cmd_str, expected):
    @app.default
    def main(d: dict[str, int]):
        pass

    assert_parse_args(main, cmd_str, d=expected)


@pytest.mark.parametrize(
    "hint, cmd_str, expected",
    [
        (dict[str, list[int]], '--d=\'{"k": [1, 2], "j": []}\'', {"k": [1, 2], "j": []}),
        (dict[str, dict[str, int]], '--d=\'{"k": {"a": 1}, "j": {}}\'', {"k": {"a": 1}, "j": {}}),
    ],
)
def test_bind_dict_from_cli_json_nested_values(app, assert_parse_args, hint, cmd_str, expected):
    @app.default
    def main(d: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    assert_parse_args(main, cmd_str, d=expected)


def test_bind_dict_of_dataclass_from_cli_json(app, assert_parse_args):
    from dataclasses import dataclass

    @dataclass
    class Options:
        a: int = 1

    @app.default
    def main(d: dict[str, Options]):
        pass

    assert_parse_args(main, '--d=\'{"k": {"a": 2}, "j": {}}\'', d={"k": Options(a=2), "j": Options()})


def test_bind_dict_field_from_cli_json(app, assert_parse_args):
    from dataclasses import dataclass, field

    @dataclass
    class Options:
        mapping: dict[str, int] = field(default_factory=dict)

    @app.default
    def main(options: Options):
        pass

    assert_parse_args(main, "--options.mapping='{\"a\": 1}'", options=Options(mapping={"a": 1}))


def test_bind_dict_from_env_json(app, assert_parse_args, monkeypatch):
    from typing import Annotated

    from cyclopts import Parameter

    @app.default
    def main(d: Annotated[dict[str, int], Parameter(env_var="D")]):
        pass

    monkeypatch.setenv("D", '{"a": 1}')
    assert_parse_args(main, "", d={"a": 1})


@pytest.mark.parametrize("value", ['{"k": {"z": 1}}', '{"k": {}}'])
@pytest.mark.parametrize("source", ["cli", "env"])
def test_bind_dict_of_dataclass_json_missing_field_names_key(app, monkeypatch, value, source):
    """A required field missing under a JSON-object key is reported as ``--d.k.t``, like ``--d.k.z=1`` does."""
    from dataclasses import dataclass
    from typing import Annotated

    from cyclopts import MissingArgumentError, Parameter

    @dataclass
    class Options:
        t: int
        z: int = 0

    @app.default
    def main(d: Annotated[dict[str, Options], Parameter(env_var="D")]):
        pass

    if source == "env":
        monkeypatch.setenv("D", value)
    with pytest.raises(MissingArgumentError, match=r"--d\.k\.t"):
        app(["--d", value] if source == "cli" else [], exit_on_error=False)


def test_bind_dict_json_coercion_error_names_key(app):
    """A bad value under a JSON-object key names that key."""
    from cyclopts import CoercionError

    @app.default
    def main(d: dict[str, int]):
        pass

    with pytest.raises(CoercionError, match=r"--d\.k"):
        app(["--d", '{"k": "abc"}'], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value",
    [
        (dict[str, int], '{"k": [1]}'),
        (dict[str, int], '{"k": [1, 2]}'),
        (dict[str, int | None], '{"k": [1]}'),
        (dict[str, dict[str, int]], '{"k": {"a": [1]}}'),
    ],
)
@pytest.mark.parametrize("source", ["cli", "env"])
def test_bind_dict_json_array_for_scalar_value(app, monkeypatch, hint, value, source):
    """A JSON array for a value type that takes a single value is an error, like from a config file."""
    from typing import Annotated

    from cyclopts import CoercionError, Parameter

    @app.default
    def main(d: Annotated[hint, Parameter(env_var="D")]):  # pyright: ignore[reportInvalidTypeForm]
        pass

    if source == "env":
        monkeypatch.setenv("D", value)
    with pytest.raises(CoercionError, match=r"--d\.k" if source == "cli" else "from env"):
        app(["--d", value] if source == "cli" else [], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (dict[str, list[int]], '{"k": [1, 2]}', {"k": [1, 2]}),
        (dict[str, int | list[int]], '{"k": [1, 2]}', {"k": [1, 2]}),
        (dict[str, tuple[int, int]], '{"k": [1, 2]}', {"k": (1, 2)}),
        (dict[str, Any], '{"k": [1, 2]}', {"k": ["1", "2"]}),
        (dict, '{"k": [1, 2]}', {"k": ["1", "2"]}),
    ],
)
def test_bind_dict_json_array_for_sequence_value(app, hint, value, expected):
    """A JSON array still binds for value types that take a sequence (and for ``Any``)."""

    @app.default
    def main(d: hint):  # pyright: ignore[reportInvalidTypeForm]
        return d

    assert app(["--d", value], exit_on_error=False) == expected


def test_bind_dict_json_null_for_non_nullable_value(app):
    """A JSON ``null`` for a value type that doesn't allow ``None`` is an error, like from a config file."""
    from cyclopts import CoercionError

    @app.default
    def main(d: dict[str, int]):
        pass

    with pytest.raises(CoercionError, match=r"--d\.k"):
        app(["--d", '{"k": null}'], exit_on_error=False)


def test_bind_dict_json_dict_false(app):
    """``Parameter(json_dict=False)`` turns off parsing a JSON object for a dict parameter."""
    from typing import Annotated

    from cyclopts import CoercionError, Parameter

    @app.default
    def main(d: Annotated[dict[str, str], Parameter(json_dict=False)]):
        pass

    with pytest.raises(CoercionError):
        app(["--d", '{"a": "b"}'], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value",
    [
        (dict[str, str], '{"k": {"a": 1}}'),
        (dict[str, int], '{"k": {"a": 1}}'),
        (dict[str, str | None], '{"k": {"a": 1}}'),
    ],
)
def test_bind_dict_json_object_for_scalar_value(app, hint, value):
    """A JSON object for a value type that takes a single value is an error, like ``{}`` is."""
    from cyclopts import CoercionError

    @app.default
    def main(d: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CoercionError, match=r"--d\.k"):
        app(["--d", value], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (dict[str, dict[str, int]], '{"k": {"a": 1}}', {"k": {"a": 1}}),
        (dict[str, Any], '{"k": {"a": 1}}', {"k": '{"a": 1}'}),
    ],
)
def test_bind_dict_json_object_for_mapping_value(app, hint, value, expected):
    """A JSON object still binds for value types that take a mapping (and as text for ``Any``)."""

    @app.default
    def main(d: hint):  # pyright: ignore[reportInvalidTypeForm]
        return d

    assert app(["--d", value], exit_on_error=False) == expected


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (Mapping[str, int] | None, '{"a": 1}', {"a": 1}),
        (Mapping[str, int] | None, "{}", {}),
        (Mapping[str, int] | None, "none", None),
        (MutableMapping[str, list[int]] | None, '{"a": [1, 2]}', {"a": [1, 2]}),
        (Mapping | None, '{"a": "b"}', {"a": "b"}),
        (dict[str, Mapping[str, int] | None], '{"k": {"a": 1}}', {"k": {"a": 1}}),
    ],
)
def test_bind_optional_abstract_mapping_json(app, hint, value, expected):
    """A JSON object binds to an optional abstract mapping, like it does to ``Mapping[str, int]``."""

    @app.default
    def main(d: hint):  # pyright: ignore[reportInvalidTypeForm]
        return d

    assert app(["--d", value], exit_on_error=False, result_action="return_value") == expected


@pytest.mark.parametrize(
    "cmd_str, expected",
    [
        ("--d.k.a=2 --d.k.user-name=bob --d.j.a=3", {"k": (2, "bob", []), "j": (3, "", [])}),
        ("--d.k.inner.x=1 --d.k.inner.y=2", {"k": (1, "", [("x", 1), ("y", 2)])}),
    ],
)
@pytest.mark.parametrize("hint", ["dataclass", "optional", "pydantic"])
def test_bind_dict_of_structured_type_from_keys(app, cmd_str, expected, hint):
    """``--d.<key>.<field>`` sets a field of the class under ``<key>``."""
    from dataclasses import dataclass, field

    from pydantic import BaseModel, Field

    @dataclass
    class Options:
        a: int = 1
        user_name: str = ""
        inner: dict[str, int] = field(default_factory=dict)

    class Model(BaseModel):
        a: int = 1
        user_name: str = ""
        inner: dict[str, int] = Field(default_factory=dict)

    value_type = {"dataclass": Options, "optional": Options | None, "pydantic": Model}[hint]

    @app.default
    def main(d: dict[str, value_type]):  # pyright: ignore[reportInvalidTypeForm]
        return {k: (v.a, v.user_name, sorted(v.inner.items())) for k, v in d.items()}

    assert app(cmd_str, exit_on_error=False) == expected


def test_bind_kwargs_of_dataclass_from_keys(app, assert_parse_args):
    from dataclasses import dataclass

    @dataclass
    class Options:
        a: int = 1

    @app.default
    def main(**kwargs: Options):
        pass

    assert_parse_args(main, "--k.a=2", k=Options(a=2))


@pytest.mark.parametrize("source", ["cli", "config"])
def test_bind_dataclass_with_dict_of_dataclass_field(app, tmp_path, source):
    """The value of a ``dict[str, Dataclass]`` field can come from a JSON object or a config file."""
    import json
    from dataclasses import dataclass, field

    from cyclopts.config import Json

    @dataclass
    class Server:
        host: str
        ports: list[int] = field(default_factory=list)

    @dataclass
    class Config:
        servers: dict[str, Server]

    @app.default
    def main(*, config: Config):
        return config

    value = {"servers": {"web": {"host": "a.com", "ports": [80, 443]}}}
    if source == "config":
        path = tmp_path / "config.json"
        path.write_text(json.dumps({"config": value}))
        app.config = Json(path)
    tokens = ["--config", json.dumps(value)] if source == "cli" else []
    actual = app(tokens, exit_on_error=False)
    assert actual == Config({"web": Server("a.com", [80, 443])})


@pytest.mark.parametrize("source", ["cli", "config"])
@pytest.mark.parametrize(
    "keys, expected",
    [
        ("alt", {"a": 5}),
        ("a", {"a": 5}),  # The python field name, like a config accepts for a top-level parameter.
        ("sub-group.alt", {"sub_group": 5}),
        ("x", {"flat": 5}),
        ("map.x-y", {"mapping": {"x-y": 5}}),
        ("last-one", {"first_one": 5}),
        ("first-one", {"last_one": 5}),
    ],
)
def test_bind_dict_of_dataclass_with_renamed_fields(app, source, keys, expected):
    """Fields below a key go by the names on the help page."""
    from dataclasses import dataclass, field

    from cyclopts.config import Dict

    @dataclass
    class Sub:
        a: Annotated[int, Parameter(name="alt")] = 0

    @dataclass
    class Flat:
        x: int = 0

    @dataclass
    class Options:
        a: Annotated[int, Parameter(name="alt")] = 0
        sub_group: Sub = field(default_factory=Sub)
        flat: Annotated[Flat, Parameter(name="*")] = field(default_factory=Flat)
        mapping: Annotated[dict[str, int], Parameter(name="map")] = field(default_factory=dict)
        first_one: Annotated[int, Parameter(name="last-one")] = 0
        last_one: Annotated[int, Parameter(name="first-one")] = 0

    @app.default
    def main(*, d: dict[str, Options]):
        o = d["k"]
        values = {
            "a": o.a,
            "sub_group": o.sub_group.a,
            "flat": o.flat.x,
            "mapping": o.mapping,
            "first_one": o.first_one,
            "last_one": o.last_one,
        }
        return {k: v for k, v in values.items() if v}

    if source == "cli":
        tokens = f"--d.k.{keys}=5"
    else:
        tokens = []
        config = 5
        for key in reversed(keys.split(".")):
            config = {key: config}
        app.config = Dict({"d": {"k": config}})
    assert app(tokens, exit_on_error=False) == expected


@pytest.mark.parametrize(
    "cmd_str, expected, expected_rest",
    [
        ("--d.k.size 1 2 a", {"pair": (1, 2)}, ("a",)),
        ("--d.k.item 1 --d.k.item 2 a", {"items": [1, 2]}, ("a",)),
        ("--d.k.label x y a", {"text": ("x", "y")}, ("a",)),
        ("--d.k.point 1 2 a", {"point": (1, 2)}, ("a",)),
    ],
)
def test_bind_dict_of_dataclass_with_renamed_fields_token_count(app, cmd_str, expected, expected_rest):
    """A renamed field takes as many tokens as its own type needs."""
    from dataclasses import dataclass, field

    @dataclass
    class Flat:
        point: tuple[int, int] = (0, 0)

    @dataclass
    class Options:
        pair: Annotated[tuple[int, int], Parameter(name="size")] = (0, 0)
        items: Annotated[list[int], Parameter(name="item")] = field(default_factory=list)
        text: Annotated[tuple[str, str] | str, Parameter(name="label")] = ""
        flat: Annotated[Flat, Parameter(name="*")] = field(default_factory=Flat)

    @app.default
    def main(*rest: str, d: dict[str, Options]):
        return d["k"], rest

    if "point" in expected:
        expected = {"flat": Flat(**expected)}
    assert app(cmd_str, exit_on_error=False) == (Options(**expected), expected_rest)  # pyright: ignore[reportArgumentType]


def test_bind_renamed_fields_below_dict_in_pydantic_model(app):
    from pydantic import BaseModel

    class Value(BaseModel):
        first_one: Annotated[int, Parameter(name="last-one")] = 0
        last_one: Annotated[int, Parameter(name="first-one")] = 0

    class Model(BaseModel):
        values: dict[str, Value]

    @app.default
    def main(*, d: Model):
        return d.values["k"]

    assert app("--d.values.k.first-one=5", exit_on_error=False) == Value(last_one=5)


def test_bind_config_dotted_keys_with_flattened_fields(app):
    """The keys of a flattened field don't shift which part of a config key is a dictionary key."""
    from dataclasses import dataclass, field

    from cyclopts.config import Dict

    @dataclass
    class Flat:
        mapping: dict[str, int] = field(default_factory=dict)

    @dataclass
    class Options:
        flat: Annotated[Flat, Parameter(name="*")]

    @app.default
    def main(*, d: dict[str, dict[str, Options]]):
        return d

    app.config = Dict({"d": {"j": {"k.1": {"mapping": {"x.y": 5}}}}})
    assert app([], exit_on_error=False) == {"j": {"k.1": Options(Flat({"x.y": 5}))}}


def test_bind_dict_of_pydantic_alias_from_config(app):
    from pydantic import BaseModel, Field

    from cyclopts.config import Dict

    class Inner(BaseModel):
        x: int = Field(alias="xValue")

    class Model(BaseModel):
        inner: Inner = Field(alias="innerModel")

    @app.default
    def main(*, d: dict[str, Model]):
        return d["k"].inner.x

    app.config = Dict({"d": {"k": {"innerModel": {"xValue": 5}}}})
    assert app([], exit_on_error=False) == 5


@pytest.mark.parametrize(
    "cmd_str, match",
    [
        ("--d.k.a=foo", r'Invalid value for --d\.k\.a: unable to convert "foo" into int'),
        ("--d.k.z=1", 'Unknown field "z" for Options'),
        ("--d.k.a.z=1", 'Unknown field "z" for Options'),
        ("--d.k.alt.z=1", 'Unknown field "z" for Options'),
        ("--d.k.no-flag=true", 'Unknown field "no-flag" for Options'),
    ],
)
def test_bind_dict_of_dataclass_from_keys_errors(app, cmd_str, match):
    from dataclasses import dataclass

    @dataclass
    class Options:
        a: int = 1
        b: Annotated[int, Parameter(name="alt")] = 1
        flag: bool = False

    @app.default
    def main(d: dict[str, Options]):
        pass

    with pytest.raises(CoercionError, match=match):
        app(cmd_str, exit_on_error=False)


@pytest.mark.parametrize(
    "hint, cmd_str, name",
    [
        (dict[str, str], "--d.a 1 --d.a.b 2", "--d.a"),
        (dict[str, str], "--d.a.b 2 --d.a 1", "--d.a"),
        (dict[str, str], "--d.z 0 --d.a.b.c 2 --d.a 1", "--d.a"),
        (dict[str, dict[str, int]], """--d.a={"b":1} --d.a.c 2""", "--d.a"),
        (dict[str, dict[str, int]], "--d.a.b.c 2 --d.a.b 1", "--d.a.b"),
    ],
)
def test_bind_dict_value_and_subkeys_of_same_key(app, hint, cmd_str, name):
    """A key can have a value or subkeys, but not both."""

    @app.default
    def main(*, d: hint):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CoercionError) as e:
        app(cmd_str, exit_on_error=False)
    assert str(e.value) == f"Cannot combine a value for {name} with its {name}.<field> options."


@pytest.mark.parametrize("cmd_str", ["--a 1 --a.b 2", "--a.b 2 --a 1"])
def test_bind_kwargs_value_and_subkeys_of_same_key(app, cmd_str):
    @app.default
    def main(**kwargs: str):
        pass

    with pytest.raises(CoercionError, match=r"Cannot combine a value for --a with its --a\.<field> options\."):
        app(cmd_str, exit_on_error=False)


@pytest.mark.parametrize("cmd_str", ["--d.a 1 --d.a.b 2", "--d.a.b 2 --d.a 1"])
def test_bind_dataclass_or_dict_value_and_subkeys_of_same_key(app, cmd_str):
    from dataclasses import dataclass

    @dataclass
    class Options:
        x: int

    @app.default
    def main(*, d: Options | dict[str, int]):
        pass

    with pytest.raises(CoercionError, match=r"Cannot combine a value for --d\.a with"):
        app(cmd_str, exit_on_error=False)


@pytest.mark.parametrize("cmd_str", ["--config.d.a 1 --config.d.a.b 2", "--config.d.a.b 2 --config.d.a 1"])
def test_bind_pydantic_dict_value_and_subkeys_of_same_key(app, cmd_str):
    """Neither value may be dropped."""
    from pydantic import BaseModel

    class Config(BaseModel):
        d: dict[str, Any]

    @app.default
    def main(*, config: Config):
        pass

    with pytest.raises(CoercionError, match=r"Cannot combine a value for --config\.d\.a with"):
        app(cmd_str, exit_on_error=False)


def test_bind_dict_subkeys_below_optional_list_value(app):
    """``--d.a.b`` has no place in an ``a`` that is a list or ``None``; the error must be printable."""

    @app.default
    def main(*, d: dict[str, list[int] | None]):
        pass

    with pytest.raises(CoercionError) as e:
        app("--d.a.b 1", exit_on_error=False)
    assert str(e.value) == "Invalid value for --d: unable to convert value to dict[str, list[int]|None]."
