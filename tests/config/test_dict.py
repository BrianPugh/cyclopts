import json
import sys
import typing
from dataclasses import dataclass
from typing import Annotated, Any, Literal

import pytest

from cyclopts import App, Parameter
from cyclopts.config import Dict
from cyclopts.exceptions import CoercionError, UnknownOptionError


def test_config_dict_basic():
    """Test basic Dict config functionality."""
    app = App(config=Dict({"name": "Alice", "age": 30}), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_with_commands():
    """Test Dict config with commands."""
    config_data = {
        "create": {"name": "Alice", "age": 30},
        "update": {"name": "Bob", "age": 40},
    }
    app = App(config=Dict(config_data), result_action="return_value")

    @app.command
    def create(name: str, age: int):
        return f"Created: {name} is {age} years old."

    @app.command
    def update(name: str, age: int):
        return f"Updated: {name} is {age} years old."

    result = app("create")
    assert result == "Created: Alice is 30 years old."

    result = app("update")
    assert result == "Updated: Bob is 40 years old."


def test_config_dict_with_root_keys():
    """Test Dict config with root_keys navigation."""
    config_data = {
        "production": {
            "database": {
                "host": "prod.example.com",
                "port": 5432,
            }
        }
    }
    app = App(
        config=Dict(config_data, root_keys=["production", "database"]),
        result_action="return_value",
    )

    @app.default
    def main(host: str, port: int):
        return f"Connecting to {host}:{port}"

    result = app([])
    assert result == "Connecting to prod.example.com:5432"


def test_config_dict_use_commands_as_keys_false():
    """Test Dict config with use_commands_as_keys=False."""
    config_data = {"name": "Alice", "age": 30}
    app = App(config=Dict(config_data, use_commands_as_keys=False), result_action="return_value")

    @app.command
    def create(name: str, age: int):
        return f"{name} is {age} years old."

    result = app("create")
    assert result == "Alice is 30 years old."


def test_config_dict_use_commands_as_keys_false_with_sibling_commands():
    """Test Dict config filters sibling command sections when use_commands_as_keys=False.

    Regression test for issue where config filtering used command_app instead of parent app,
    causing sibling command sections in the config to not be properly filtered out.

    This reproduces the bug fixed in core.py where executing "polygon 1 2 3 4" would fail
    because the "line" section in the config wasn't being filtered correctly.
    """
    from dataclasses import KW_ONLY, dataclass
    from typing import Annotated

    from cyclopts import Parameter

    config_data = {
        "units": "meters",
        "line": {"color": "red"},
        "polygon": {"color": "blue"},
        "circle": {"color": "green"},
    }

    app = App(config=Dict(config_data, use_commands_as_keys=False), result_action="return_value")

    @Parameter(name="*")
    @dataclass
    class DrawConfig:
        _: KW_ONLY
        units: str = "meters"
        color: str = "black"

    @app.command
    def line(start: tuple[float, float], end: tuple[float, float], config: DrawConfig | None = None):
        if config is None:
            config = DrawConfig()
        return f"line: {start} to {end} in {config.units}, color={config.color}"

    @app.command
    def polygon(*vertices: Annotated[tuple[float, float], Parameter(required=True)], config: DrawConfig | None = None):
        if config is None:
            config = DrawConfig()
        return f"polygon: {len(vertices)} vertices in {config.units}, color={config.color}"

    @app.command
    def circle(center: tuple[float, float], radius: float, config: DrawConfig | None = None):
        if config is None:
            config = DrawConfig()
        return f"circle: center={center} radius={radius} in {config.units}, color={config.color}"

    result = app("line 0 0 10 10")
    assert result == "line: (0.0, 0.0) to (10.0, 10.0) in meters, color=black"

    result = app("polygon 1 2 3 4 5 6")
    assert result == "polygon: 3 vertices in meters, color=black"

    result = app("circle 0 0 5")
    assert result == "circle: center=(0.0, 0.0) radius=5.0 in meters, color=black"


def test_config_dict_nested_commands_with_use_commands_as_keys_true():
    """Test Dict config with nested commands using default use_commands_as_keys=True.

    Regression test to ensure that when use_commands_as_keys=True (default), the filtering
    uses command_app (not root_app) so that subcommand sections at the command's config level
    are properly filtered out.

    Without the correct fix, this would fail with "Unknown option" errors because cmd1/cmd2
    sections wouldn't be filtered when executing the sub default command.
    """
    config_data = {
        "sub": {
            "shared_param": "shared_value",
            "cmd1": {"cmd1_param": "cmd1_value"},
            "cmd2": {"cmd2_param": "cmd2_value"},
        }
    }

    app = App(config=Dict(config_data), result_action="return_value")
    sub_app = App()
    app.command(sub_app, name="sub")

    @sub_app.default
    def sub_default(shared_param: str):
        return f"sub_default: {shared_param}"

    @sub_app.command
    def cmd1(cmd1_param: str):
        return f"cmd1: {cmd1_param}"

    @sub_app.command
    def cmd2(cmd2_param: str):
        return f"cmd2: {cmd2_param}"

    result = app("sub")
    assert result == "sub_default: shared_value"

    result = app("sub cmd1")
    assert result == "cmd1: cmd1_value"

    result = app("sub cmd2")
    assert result == "cmd2: cmd2_value"


def test_config_dict_nested_commands_with_use_commands_as_keys_false():
    """Test Dict config with nested App commands using use_commands_as_keys=False.

    With use_commands_as_keys=False, config stays at root level and is shared
    across all commands, including nested App commands and their subcommands.
    """
    config_data = {
        "global_setting": "shared_value",
    }

    app = App(config=Dict(config_data, use_commands_as_keys=False), result_action="return_value")
    sub_app = App()
    app.command(sub_app, name="sub")

    @sub_app.default
    def sub_default(global_setting: str):
        return f"sub_default: {global_setting}"

    @sub_app.command
    def cmd1(global_setting: str):
        return f"cmd1: {global_setting}"

    result = app("sub")
    assert result == "sub_default: shared_value"

    result = app("sub cmd1")
    assert result == "cmd1: shared_value"


def test_config_dict_deeply_nested_with_use_commands_as_keys_false():
    """Test Dict config with deeply nested commands and use_commands_as_keys=False.

    Ensures that even with multiple levels of nesting, flat config is shared
    across all command levels.
    """
    config_data = {
        "shared": "value",
        "another": 42,
    }

    app = App(config=Dict(config_data, use_commands_as_keys=False), result_action="return_value")
    level1_app = App()
    level2_app = App()

    app.command(level1_app, name="level1")
    level1_app.command(level2_app, name="level2")

    @level2_app.default
    def deeply_nested(shared: str, another: int):
        return f"deeply_nested: {shared}, {another}"

    result = app("level1 level2")
    assert result == "deeply_nested: value, 42"


def test_config_dict_mixed_nested_and_flat_commands():
    """Test Dict config with mix of nested apps and flat config.

    This tests that both simple commands and nested App commands can share
    the same flat config when use_commands_as_keys=False.
    """
    config_data = {
        "base_value": "base",
        "count": 10,
    }

    app = App(config=Dict(config_data, use_commands_as_keys=False), result_action="return_value")

    @app.command
    def simple(base_value: str, count: int):
        return f"simple: {base_value}, count={count}"

    nested_app = App()
    app.command(nested_app, name="nested")

    @nested_app.default
    def nested_default(base_value: str, count: int):
        return f"nested: {base_value}, count={count}"

    result = app("simple")
    assert result == "simple: base, count=10"

    result = app("nested")
    assert result == "nested: base, count=10"


def test_config_dict_use_commands_as_keys_true_filters_subcommands():
    """Test that use_commands_as_keys=True correctly filters sibling subcommands.

    When navigating into a command's config section, sibling command sections at that
    level should be filtered using the command's app (not root app). This ensures
    that "create" and "delete" sections are filtered when executing each other.
    """
    config_data = {
        "db": {
            "timeout": 30,
            "create": {"timeout": 10, "operation": "create_op"},
            "delete": {"timeout": 20, "operation": "delete_op"},
        }
    }

    app = App(config=Dict(config_data, use_commands_as_keys=True), result_action="return_value")
    db_app = App()
    app.command(db_app, name="db")

    @db_app.default
    def db_default(timeout: int):
        return f"db: timeout={timeout}"

    @db_app.command
    def create(timeout: int, operation: str):
        return f"create: timeout={timeout}, operation={operation}"

    @db_app.command
    def delete(timeout: int, operation: str):
        return f"delete: timeout={timeout}, operation={operation}"

    result = app("db")
    assert result == "db: timeout=30"

    result = app("db create")
    assert result == "create: timeout=10, operation=create_op"

    result = app("db delete")
    assert result == "delete: timeout=20, operation=delete_op"


def test_config_dict_allow_unknown():
    """Test Dict config with allow_unknown=True."""
    config_data = {
        "name": "Alice",
        "age": 30,
        "unknown_field": "should_be_ignored",
    }
    app = App(config=Dict(config_data, allow_unknown=True), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_allow_unknown_nested_user_class():
    """Test that unknown nested keys are ignored with user classes when allow_unknown=True.

    Regression test for https://github.com/BrianPugh/cyclopts/issues/731
    """
    from dataclasses import dataclass

    @dataclass
    class ConnectionParameter:
        timeout: float

    config_data = {
        "p": {"timeout": 3},
        "np": {"timeout": 4},  # Unknown, should be ignored
    }
    app = App(
        config=Dict(config_data, allow_unknown=True, use_commands_as_keys=False),
        result_action="return_value",
    )

    @app.default
    def connect(*, p: ConnectionParameter):
        return p.timeout

    result = app([])
    assert result == 3.0


@pytest.mark.parametrize(
    "config_data",
    [
        {"p": {"timeout": 5}},
        {"timeout": 5},
    ],
)
def test_config_dict_remapped_nested_parameter(config_data):
    """Test that nested config paths don't match remapped parameters.

    When a nested parameter has Parameter(name="--timeout") (remapped to root level),
    config should use {"timeout": 5}, not {"p": {"timeout": 5}}. The nested path
    should raise UnknownOptionError because it doesn't match the remapped CLI name.
    """
    from dataclasses import dataclass
    from typing import Annotated

    from cyclopts import Parameter

    @dataclass
    class ConnectionParameter:
        timeout: Annotated[float, Parameter(name="--timeout")]

    app = App(
        config=Dict(config_data, use_commands_as_keys=False),
        result_action="return_value",
    )

    @app.default
    def connect(*, p: ConnectionParameter):
        return p.timeout

    app([], exit_on_error=False)


def test_config_dict_partial_override():
    """Test that CLI args override Dict config values."""
    config_data = {"name": "Alice", "age": 30}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app("--name Bob")
    assert result == "Bob is 30 years old."


def test_config_dict_empty():
    """Test Dict config with empty dict."""
    app = App(config=Dict({}), result_action="return_value")

    @app.default
    def main(name: str = "Default", age: int = 0):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Default is 0 years old."


def test_config_dict_empty_dict_value():
    """An empty dict config value binds as ``{}`` instead of raising MissingArgumentError, like an empty list does."""
    app = App(config=Dict({"x": {}}), result_action="return_value")

    @app.default
    def main(x: dict):
        return x

    assert app([]) == {}


def test_config_dict_empty_dict_value_dataclass():
    """An empty dict config value constructs an all-defaults dataclass."""
    from dataclasses import dataclass

    @dataclass
    class Options:
        threshold: int = 5

    app = App(config=Dict({"options": {}}), result_action="return_value")

    @app.default
    def main(options: Options):
        return options

    assert app([]) == Options(threshold=5)


def test_config_dict_root_keys_non_mapping_node():
    """A non-mapping value where ``root_keys`` expects a table raises a clean CycloptsError, not AttributeError."""
    from cyclopts import CycloptsError

    app = App(config=Dict({"tool": 5}, root_keys=("tool",)), result_action="return_value")

    @app.default
    def main(x: int = 0):
        return x

    with pytest.raises(CycloptsError, match=r"\[tool\].*mapping.*int"):
        app([], exit_on_error=False)


def test_config_dict_root_keys_non_mapping_intermediate_node():
    """A non-mapping partway through the ``root_keys`` path raises a clean CycloptsError, not TypeError."""
    from cyclopts import CycloptsError

    app = App(config=Dict({"tool": [1, 2]}, root_keys=("tool", "cyclopts")), result_action="return_value")

    @app.default
    def main(x: int = 0):
        return x

    with pytest.raises(CycloptsError, match=r"\[tool\].*mapping.*list"):
        app([], exit_on_error=False)


def test_config_dict_command_key_non_mapping_node():
    """A non-mapping value at a command's key raises a clean CycloptsError, not AttributeError."""
    from cyclopts import CycloptsError

    app = App(config=Dict({"sub": 5}), result_action="return_value")

    @app.command
    def sub(x: int = 0):
        return x

    with pytest.raises(CycloptsError, match=r"\[sub\].*mapping.*int"):
        app(["sub"], exit_on_error=False)


def test_config_dict_nested_structure():
    """Test Dict config with nested dataclass-like structures."""
    from dataclasses import dataclass

    @dataclass
    class Database:
        host: str
        port: int

    config_data = {
        "database": {
            "host": "localhost",
            "port": 5432,
        }
    }
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(database: Database):
        return f"{database.host}:{database.port}"

    result = app([])
    assert result == "localhost:5432"


def test_config_dict_source():
    """Test that Dict.source returns 'dict' by default."""
    config = Dict({"key": "value"})
    assert config.source == "dict"


def test_config_dict_custom_source():
    """Test that Dict.source can be customized."""
    config = Dict({"key": "value"}, source="api")
    assert config.source == "api"

    config_network = Dict({"key": "value"}, source="network")
    assert config_network.source == "network"


def test_config_dict_source_setter():
    """Test that Dict.source can be modified via setter."""
    config = Dict({"key": "value"})
    assert config.source == "dict"

    config.source = "api"
    assert config.source == "api"

    config.source = "network-response"
    assert config.source == "network-response"


def test_config_dict_with_subcommands():
    """Test that Dict config correctly filters out subcommand keys."""
    config_data = {
        "global_flag": True,
        "subcommand": {
            "sub_value": 123,
        },
    }
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(global_flag: bool = False):
        return f"global_flag={global_flag}"

    @app.command
    def subcommand(sub_value: int):
        return f"sub_value={sub_value}"

    result = app([])
    assert result == "global_flag=True"

    result = app("subcommand")
    assert result == "sub_value=123"


def test_config_dict_unknown_field_error():
    """Test that unknown fields raise error when allow_unknown=False."""
    import pytest

    from cyclopts.exceptions import UnknownOptionError

    config_data = {
        "name": "Alice",
        "age": 30,
        "unknown_field": "should_error",
    }
    app = App(config=Dict(config_data, allow_unknown=False), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    with pytest.raises(UnknownOptionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize("root_keys", [(), ("tool", "app")])
def test_config_dict_error_names_command_keys(root_keys):
    """Errors name the full key path, including the command keys under the root keys."""

    def nest(data):
        for key in reversed(root_keys):
            data = {key: data}
        return data

    prefix = "".join(f"[{k}]" for k in root_keys)

    def build(data):
        app = App(config=Dict(nest(data), root_keys=root_keys), result_action="return_value")
        db_app = App(name="db")
        app.command(db_app)

        @db_app.command
        def create(*, size: int = 0):
            return size

        return app

    with pytest.raises(CoercionError) as exc_info:
        build({"db": {"create": {"size": "big"}}})("db create", exit_on_error=False)
    assert f"{prefix}[db][create][size]" in str(exc_info.value)

    with pytest.raises(UnknownOptionError) as exc_info:
        build({"db": {"create": {"extra": 1}}})("db create", exit_on_error=False)
    assert f'"{prefix}[db][create][extra]"' in str(exc_info.value)


def test_config_dict_multiple_configs():
    """Test using multiple Dict configs in a list."""
    config1 = Dict({"name": "Alice"})
    config2 = Dict({"age": 30})

    app = App(config=[config1, config2], result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_with_env():
    """Test combining Dict config with Env config."""
    import os

    from cyclopts.config import Env

    config_data = {"name": "Alice"}
    app = App(config=[Dict(config_data), Env("TEST_")], result_action="return_value")

    @app.default
    def main(name: str, age: int = 0):
        return f"{name} is {age} years old."

    os.environ["TEST_AGE"] = "30"
    try:
        result = app([])
        assert result == "Alice is 30 years old."
    finally:
        del os.environ["TEST_AGE"]


def test_config_dict_modification_after_creation():
    """Test modifying Dict config after app creation."""
    config = Dict({"name": "Alice", "age": 30})
    app = App(config=config, result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."

    config.data["name"] = "Bob"
    result = app([])
    assert result == "Bob is 30 years old."


def test_config_dict_with_meta_app():
    """Test Dict config with meta app."""
    from typing import Annotated

    from cyclopts import Parameter

    app = App(result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)], config_source: str = "dict"):
        app.config = Dict({"name": "Alice", "age": 30}, source=config_source)
        return app(tokens)

    result = app.meta([])
    assert result == "Alice is 30 years old."


def _meta_param_app():
    app = App(result_action="return_value", exit_on_error=False)

    @app.command
    def run(count: int = 1):
        return count

    @app.meta.default
    def meta(
        *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
        verbose: bool = False,
        level: int = 0,
    ):
        return verbose, level, app(tokens)

    return app


@pytest.mark.parametrize("on_meta", [True, False])
def test_config_dict_binds_meta_param(on_meta):
    app = _meta_param_app()
    (app.meta if on_meta else app).config = Dict({"verbose": True})
    assert app.meta(["run"]) == (True, 0, 1)


@pytest.mark.parametrize("on_meta", [True, False])
def test_config_dict_meta_param_cli_beats_config(on_meta):
    app = _meta_param_app()
    (app.meta if on_meta else app).config = Dict({"verbose": True, "level": 5})
    assert app.meta(["--no-verbose", "--level", "2", "run"]) == (False, 2, 1)


def test_config_dict_meta_and_command_params_from_same_config():
    app = _meta_param_app()
    app.config = Dict({"verbose": True, "run": {"count": 7}})
    assert app.meta(["run"]) == (True, 0, 7)


@pytest.mark.parametrize("on_meta", [True, False])
def test_config_dict_meta_param_shadows_inner_param(on_meta):
    app = App(result_action="return_value", exit_on_error=False)

    @app.default
    def main(verbose: bool = False):
        return verbose

    @app.meta.default
    def meta(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)], verbose: bool = False):
        return verbose, app(tokens)

    (app.meta if on_meta else app).config = Dict({"verbose": True})
    assert app.meta([]) == (True, False)


def test_config_dict_binds_nested_meta_params():
    app = _meta_param_app()

    @app.meta.meta.default
    def meta_meta(*tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)], debug: bool = False):
        return debug, app.meta(tokens)

    app.config = Dict({"verbose": True, "debug": True})
    assert app.meta.meta(["run"]) == (True, (True, 0, 1))


@pytest.mark.parametrize("config", [{"run": {"bogus": 1}}, {"verbose": True, "run": {"bogus": 1}}])
def test_config_dict_unknown_key_with_meta_app(config):
    from cyclopts.exceptions import UnknownOptionError

    app = _meta_param_app()
    app.config = Dict(config)
    with pytest.raises(UnknownOptionError, match="bogus"):
        app.meta(["run"])


def test_config_dict_deep_nesting():
    """Test Dict config with deep root_keys nesting."""
    config_data = {"level1": {"level2": {"level3": {"level4": {"name": "Alice", "age": 30}}}}}
    app = App(
        config=Dict(config_data, root_keys=["level1", "level2", "level3", "level4"]),
        result_action="return_value",
    )

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_cli_priority():
    """Test that CLI arguments have priority over Dict config."""
    config_data = {"name": "Alice", "age": 30}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app("--name Bob --age 40")
    assert result == "Bob is 40 years old."


def test_config_dict_with_optional():
    """Test Dict config with Optional parameters."""
    from typing import Any

    config_data: dict[str, Any] = {"name": "Alice"}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(name: str, age: int | None = None):
        if age is None:
            return f"{name} has no age"
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice has no age"

    config_data["age"] = 30
    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_with_list():
    """Test Dict config with list parameters."""
    config_data = {"names": ["Alice", "Bob", "Charlie"]}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(names: list[str]):
        return ", ".join(names)

    result = app([])
    assert result == "Alice, Bob, Charlie"


def test_config_dict_with_typed_dict():
    """Test Dict config with TypedDict."""
    from typing import TypedDict

    class UserConfig(TypedDict):
        name: str
        age: int

    config_data = {"user": {"name": "Alice", "age": 30}}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(user: UserConfig):
        return f"{user['name']} is {user['age']} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_immutability():
    """Test that Dict.config returns the actual data (not a copy)."""
    config_data = {"name": "Alice", "age": 30}
    config = Dict(config_data)

    assert config.config is config.data
    config.config["name"] = "Bob"
    assert config.data["name"] == "Bob"


def test_config_dict_missing_root_key():
    """Test Dict config when root_keys don't exist in data."""
    config_data = {"production": {"name": "Alice"}}
    app = App(
        config=Dict(config_data, root_keys=["development", "database"]),
        result_action="return_value",
    )

    @app.default
    def main(name: str = "Default", age: int = 0):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Default is 0 years old."


def test_config_dict_reassignment():
    """Test reassigning app.config with new Dict."""
    app = App(config=Dict({"name": "Alice", "age": 30}), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."

    app.config = Dict({"name": "Bob", "age": 40})
    result = app([])
    assert result == "Bob is 40 years old."


def test_config_dict_with_boolean_flags():
    """Test Dict config with boolean flags."""
    config_data = {"verbose": True, "quiet": False, "debug": True}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(verbose: bool = False, quiet: bool = False, debug: bool = False):
        flags = []
        if verbose:
            flags.append("verbose")
        if quiet:
            flags.append("quiet")
        if debug:
            flags.append("debug")
        return ", ".join(flags) if flags else "no flags"

    result = app([])
    assert result == "verbose, debug"


def test_config_dict_nested_commands():
    """Test Dict config with nested command structure."""
    config_data = {
        "db": {
            "create": {"name": "testdb", "size": 100},
            "delete": {"name": "olddb", "force": True},
        }
    }
    app = App(config=Dict(config_data), result_action="return_value")

    db_app = App()
    app.command(db_app, name="db")

    @db_app.command
    def create(name: str, size: int):
        return f"Creating {name} with size {size}"

    @db_app.command
    def delete(name: str, force: bool = False):
        return f"Deleting {name} (force={force})"

    result = app("db create")
    assert result == "Creating testdb with size 100"

    result = app("db delete")
    assert result == "Deleting olddb (force=True)"


def test_config_dict_error_message_with_custom_source():
    """Test that custom source appears in error messages."""
    import pytest

    from cyclopts.exceptions import MissingArgumentError

    config_data = {"age": 30}
    app = App(config=Dict(config_data, source="api-response"), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    with pytest.raises(MissingArgumentError) as exc_info:
        app([], exit_on_error=False)

    assert "name" in str(exc_info.value).lower()


def test_config_dict_with_default_values():
    """Test Dict config interacts correctly with function default values."""
    config_data = {"name": "Alice"}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(name: str = "Default", age: int = 99, city: str = "Unknown"):
        return f"{name}, {age}, {city}"

    result = app([])
    assert result == "Alice, 99, Unknown"


def test_config_dict_with_enum():
    """Test Dict config with Enum parameters."""
    from enum import Enum

    class Color(Enum):
        RED = "red"
        GREEN = "green"
        BLUE = "blue"

    config_data = {"color": "red"}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(color: Color):
        return f"Color is {color.value}"

    result = app([])
    assert result == "Color is red"


def test_config_dict_with_complex_types():
    """Test Dict config with complex nested types."""
    from dataclasses import dataclass

    @dataclass
    class Address:
        street: str
        city: str

    @dataclass
    class Person:
        name: str
        address: Address

    config_data = {
        "person": {
            "name": "Alice",
            "address": {"street": "123 Main St", "city": "Springfield"},
        }
    }
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(person: Person):
        return f"{person.name} lives at {person.address.street}, {person.address.city}"

    result = app([])
    assert result == "Alice lives at 123 Main St, Springfield"


def test_config_dict_with_union_types():
    """Test Dict config with Union types."""
    from typing import Any

    config_data: dict[str, Any] = {"value": 42}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(value: int | str):
        return f"Value is {value} (type: {type(value).__name__})"

    result = app([])
    assert result == "Value is 42 (type: int)"

    config_data["value"] = "hello"
    result = app([])
    assert result == "Value is hello (type: str)"


def test_config_dict_empty_root_keys():
    """Test Dict config with empty root_keys tuple."""
    config_data = {"name": "Alice", "age": 30}
    app = App(config=Dict(config_data, root_keys=()), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_single_root_key():
    """Test Dict config with single root_key."""
    config_data = {"production": {"name": "Alice", "age": 30}}
    app = App(config=Dict(config_data, root_keys=["production"]), result_action="return_value")

    @app.default
    def main(name: str, age: int):
        return f"{name} is {age} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_with_attrs_class():
    """Test Dict config with attrs class."""
    from attrs import define

    @define
    class User:
        name: str
        age: int

    config_data = {"user": {"name": "Alice", "age": 30}}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(user: User):
        return f"{user.name} is {user.age} years old."

    result = app([])
    assert result == "Alice is 30 years old."


def test_config_dict_comparison_with_json_file():
    """Test that Dict produces same result as Json for equivalent data."""
    import json
    from pathlib import Path

    from cyclopts.config import Json

    config_data = {"count": {"character": "t"}}

    dict_app = App(config=Dict(config_data), result_action="return_value")

    @dict_app.command
    def count(character: str):  # noqa: F811  # pyright: ignore[reportRedeclaration]
        return f"Character: {character}"

    dict_result = dict_app("count")

    json_app = App(result_action="return_value")

    @json_app.command
    def count(character: str):  # noqa: F811  # pyright: ignore[reportRedeclaration]
        return f"Character: {character}"

    tmp_file = Path("temp_test.json")
    tmp_file.write_text(json.dumps(config_data))
    try:
        json_app.config = Json(tmp_file)
        json_result = json_app("count")
        assert dict_result == json_result
    finally:
        tmp_file.unlink()


def test_config_dict_repr():
    """Test Dict has a useful repr."""
    config = Dict({"key": "value"}, source="api")
    repr_str = repr(config)
    assert "Dict" in repr_str
    assert "key" in repr_str or "value" in repr_str


def test_config_dict_with_tuple_type():
    """Test Dict config with tuple parameters."""
    config_data = {"coordinates": [1, 2, 3]}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(coordinates: tuple[int, int, int]):
        return f"Coordinates: {coordinates}"

    result = app([])
    assert result == "Coordinates: (1, 2, 3)"


@pytest.mark.parametrize("points", [[[1, 2], [3]], [[1, 2], [3, 4, 5]], [[1]]])
def test_config_dict_with_list_of_tuple_incomplete_element(points):
    """An element of the wrong length is reported, not silently dropped or truncated."""
    app = App(config=Dict({"points": points}), result_action="return_value")

    @app.default
    def main(points: list[tuple[int, int]]):
        return points

    with pytest.raises(CoercionError, match="expected multiple of 2"):
        app([], exit_on_error=False, print_error=False)


@dataclass
class _Segment:
    start: tuple[int, int]
    length: int


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (tuple[tuple[int, int], tuple[int, int]], [[0, 1], [2, 3]], ((0, 1), (2, 3))),
        (tuple[tuple[int, int], tuple[int, int]] | None, [[0, 1], [2, 3]], ((0, 1), (2, 3))),
        (tuple[str, tuple[int, int]], ["[0, 1]", [2, 3]], ("[0, 1]", (2, 3))),
        (tuple[tuple[tuple[int, int], str], int | None], [[[0, 1], "a"], None], (((0, 1), "a"), None)),
        (tuple[tuple[int | None, int], int], [[None, 1], 2], ((None, 1), 2)),
        (tuple[_Segment, int], [[[1, 2], 3], 4], (_Segment((1, 2), 3), 4)),
        (
            dict[str, tuple[tuple[int, int], str]],
            {"a": [[0, 1], "x"], "b": [[2, 3], "y"]},
            {"a": ((0, 1), "x"), "b": ((2, 3), "y")},
        ),
    ],
)
def test_config_dict_with_nested_tuple(hint, value, expected):
    """The nested tuples of a config array are populated like from the command line."""
    app = App(config=Dict({"box": value}), result_action="return_value")

    @app.default
    def main(*, box: hint):  # pyright: ignore[reportInvalidTypeForm]
        return box

    assert app([], exit_on_error=False, print_error=False) == expected


@pytest.mark.parametrize("box", [[[0, 1], [2]], [[0, 1, 2], [3]], [[0, 1]]])
def test_config_dict_with_nested_tuple_wrong_length(box):
    """Values don't move from one nested tuple to another."""
    app = App(config=Dict({"box": box}), result_action="return_value")

    @app.default
    def main(box: tuple[tuple[int, int], tuple[int, int]]):
        return box

    with pytest.raises(CoercionError, match="expected 4"):
        app([], exit_on_error=False, print_error=False)


def test_config_dict_with_list_of_nested_tuple_wrong_length():
    """Values don't move from one nested tuple of an element to another."""
    app = App(config=Dict({"boxes": [[[0, 1, 2], [3]]]}), result_action="return_value")

    @app.default
    def main(boxes: list[tuple[tuple[int, int], tuple[int, int]]]):
        return boxes

    with pytest.raises(CoercionError, match="expected multiple of 4"):
        app([], exit_on_error=False, print_error=False)


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (tuple[int, int], [1], "expected 2 but got 1"),
        (tuple[int, int], [1, 2, 3], "expected 2 but got 3"),
        (tuple[tuple[int, int], ...], [1, 2, 3], "expected multiple of 2 but got 3"),
        (list[tuple[int, int]], [[1, 2], [3]], "expected multiple of 2 but got 3"),
        (tuple[int, int], [], "expected 2 but got 0"),
    ],
)
def test_config_dict_tuple_wrong_length_names_key(app, hint, value, expected):
    app.config = Dict({"size": value})

    @app.default
    def main(size: hint = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CoercionError, match=rf"\[size\]: Incorrect number of arguments: {expected}"):
        app([], exit_on_error=False)


def test_config_dict_of_tuples_wrong_length_names_key(app):
    app.config = Dict({"boxes": {"a": [1, 2], "b": [3]}})

    @app.default
    def main(*, boxes: dict[str, tuple[int, int]]):
        pass

    with pytest.raises(CoercionError, match=r"\[boxes\]\[b\]: Incorrect number of arguments: expected 2 but got 1"):
        app([], exit_on_error=False)


def test_config_dict_var_keyword_tuple_wrong_length_names_key(app):
    app.config = Dict({"a": [1, 2], "b": [3]})

    @app.default
    def main(**boxes: tuple[int, int]):
        pass

    with pytest.raises(CoercionError, match=r"\[b\]: Incorrect number of arguments: expected 2 but got 1"):
        app([], exit_on_error=False)


def test_config_dict_with_nested_tuple_value_converter():
    """The converter of a dict's values gets one token per config element."""

    def convert_box(type_, tokens):
        inner, last = (json.loads(token.value) for token in tokens)
        return tuple(inner), last

    app = App(config=Dict({"boxes": {"a": [[0, 1], 2]}}), result_action="return_value")

    @app.default
    def main(*, boxes: dict[str, Annotated[tuple[tuple[int, int], int], Parameter(converter=convert_box)]]):
        return boxes

    assert app([], exit_on_error=False, print_error=False) == {"a": ((0, 1), 2)}


def test_config_dict_with_set_type():
    """Test Dict config with set parameters."""
    config_data = {"tags": ["python", "cli", "config"]}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(tags: set[str]):
        return f"Tags: {sorted(tags)}"

    result = app([])
    assert result == "Tags: ['cli', 'config', 'python']"


def test_config_dict_with_negative_numbers():
    """Test Dict config with negative numbers."""
    config_data = {"offset": -10, "temperature": -5.5}
    app = App(config=Dict(config_data), result_action="return_value")

    @app.default
    def main(offset: int, temperature: float):
        return f"offset={offset}, temperature={temperature}"

    result = app([])
    assert result == "offset=-10, temperature=-5.5"


def test_config_dict_root_non_mapping_node():
    """A non-mapping document root raises a clean CycloptsError, not AttributeError."""
    from cyclopts import CycloptsError

    app = App(config=Dict([1, 2], source="dict"), result_action="return_value")  # pyright: ignore[reportArgumentType]

    @app.default
    def main(x: int = 0):
        return x

    with pytest.raises(CycloptsError) as e:
        app([], exit_on_error=False)

    assert str(e.value) == 'Configuration in "dict" must be a mapping, but got list.'


def test_config_dict_root_non_mapping_node_with_root_keys():
    """A non-mapping document root is reported before ``root_keys`` are descended."""
    from cyclopts import CycloptsError

    app = App(config=Dict(5, root_keys=("tool",), source="dict"), result_action="return_value")  # pyright: ignore[reportArgumentType]

    @app.default
    def main(x: int = 0):
        return x

    with pytest.raises(CycloptsError) as e:
        app([], exit_on_error=False)

    assert str(e.value) == 'Configuration in "dict" must be a mapping, but got int.'


@pytest.mark.parametrize(
    "hint, value",
    [
        (dict[str, dict[str, int]], {"k": {}}),
        (dict[str, list[int]], {"k": []}),
        (dict[str, dict[str, int]], {"k": {"a": 1}, "j": {}}),
    ],
)
def test_config_dict_empty_container_inside_dict(hint, value):
    """An empty container under a key binds as that key's value instead of replacing the whole dict."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == value


def test_config_dict_empty_dict_inside_dict_of_scalars():
    """An empty dict where a dict value must be a scalar is a clean coercion error."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": {"k": 1, "j": {}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, int]):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_config_dict_empty_dict_value_list_of_dataclass():
    """``x = {}`` on a list of dataclasses binds a single all-defaults element, like ``--x={}`` does."""
    from dataclasses import dataclass

    @dataclass
    class Options:
        threshold: int = 5

    app = App(config=Dict({"x": {}}), result_action="return_value")

    @app.default
    def main(x: list[Options]):
        return x

    assert app([]) == [Options()]


def test_config_dict_empty_dict_value_list_of_pydantic():
    """``x = {}`` on a list of pydantic models binds a single all-defaults element, like ``--x={}`` does."""
    pydantic = pytest.importorskip("pydantic")

    class Options(pydantic.BaseModel):
        threshold: int = 5

    app = App(config=Dict({"x": {}}), result_action="return_value")

    @app.default
    def main(x: list[Options]):
        return x

    assert app([]) == [Options()]


@pytest.mark.parametrize("first_field", [int, str])
@pytest.mark.parametrize("nested", [False, True])
def test_config_dict_empty_list_value_dataclass(first_field, nested):
    """``x = []`` on a dataclass is an error instead of being bound into the first field."""
    from dataclasses import make_dataclass

    from cyclopts import CoercionError

    Options = make_dataclass("Options", [("first", first_field), ("threshold", int, 5)])
    hint = dict[str, Options] if nested else Options

    app = App(config=Dict({"x": {"k": []} if nested else []}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value",
    [
        (str, []),
        (str, {}),
        (list[str], {}),
        (dict[str, str], {"k": []}),
        (dict[str, str], {"k": {}}),
        (list, {}),
        (dict[str, list], {"k": {}}),
    ],
)
def test_config_dict_empty_container_into_str(hint, value):
    """An empty container is an error for a ``str`` instead of binding as the text ``"[]"``/``"{}"``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value",
    [
        (dict[str, dict[str, int] | list[int]], {"k": {}}),
        (dict[str, dict[str, int] | list[int]], {"k": []}),
        (dict[str, list[int] | None], {"k": []}),
    ],
)
def test_config_dict_empty_container_union(hint, value):
    """An empty container binds through whichever union member can hold it."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == value


def test_config_dict_empty_dict_union_str_first():
    """``{}`` for ``str | Options`` builds ``Options`` instead of binding the text ``"{}"`` into ``str``."""
    from dataclasses import dataclass

    @dataclass
    class Options:
        threshold: int = 5

    app = App(config=Dict({"x": {"k": {}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, str | Options]):
        return x

    assert app([]) == {"k": Options()}


def test_config_dict_empty_dict_union_bare_list_first():
    """``{}`` for ``list | Options`` skips the bare ``list`` (whose elements are ``str``) and builds ``Options``."""
    from dataclasses import dataclass

    @dataclass
    class Options:
        threshold: int = 5

    app = App(config=Dict({"x": {"k": {}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, list | Options]):
        return x

    assert app([]) == {"k": Options()}


def test_config_dict_empty_dict_union_required_class_first():
    """``{}`` skips a union's class member that has a missing required field, falling back to ``dict``."""
    from dataclasses import dataclass

    @dataclass
    class Options:
        threshold: int

    app = App(config=Dict({"x": {"k": {}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Options | dict[str, int]]):
        return x

    assert app([]) == {"k": {}}


def test_config_dict_empty_dict_optional_required_class():
    """With no fallback member, ``{}`` for ``Options | None`` reports the missing field itself."""
    from dataclasses import dataclass

    from cyclopts import MissingArgumentError

    @dataclass
    class Options:
        threshold: int

    app = App(config=Dict({"x": {"k": {}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Options | None]):
        return x

    with pytest.raises(MissingArgumentError, match=r"--x\.k\.threshold"):
        app([], exit_on_error=False)


def test_config_dict_empty_dict_annotated_union_validator():
    """``{}`` for an ``Annotated`` union still runs the annotation's validator, like ``--x.k {}`` does."""
    from dataclasses import dataclass
    from typing import Annotated

    from cyclopts import Parameter

    @dataclass
    class Options:
        threshold: int = 5

    validated = []
    app = App(config=Dict({"x": {"k": {}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Annotated[Options | None, Parameter(validator=lambda _, v: validated.append(v))]]):
        return x

    assert app([]) == {"k": Options()}
    assert validated == [Options()]


def test_config_dict_empty_dict_missing_field_names_key():
    """A required field missing from ``k = {}`` is reported under the dict key, like ``--x.k {}`` does."""
    from dataclasses import dataclass

    from cyclopts import MissingArgumentError

    @dataclass
    class Options:
        threshold: int

    app = App(config=Dict({"x": {"k": {}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Options]):
        return x

    with pytest.raises(MissingArgumentError, match=r"--x\.k\.threshold"):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value",
    [
        (dict[str, int | None], {"k": []}),
        (dict[str, int | list[int]], {"k": {}}),
    ],
)
def test_config_dict_empty_container_union_no_member(hint, value):
    """An empty container is an error when no union member can hold it."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, expected",
    [
        (tuple[int, ...], ()),
        (set[int], set()),
        (frozenset[int], frozenset()),
    ],
)
def test_config_dict_empty_list_value_iterables(hint, expected):
    """``x = []`` binds an empty container for every iterable kind, like it does for ``list``."""
    app = App(config=Dict({"x": []}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == expected


@pytest.mark.parametrize(
    "element, expected_name",
    [
        ({"port": 1}, "--servers.host"),
        ({"host": "a", "port": "abc"}, "[servers][port]"),
    ],
)
def test_config_dict_list_of_dataclass_error_names_parameter(element, expected_name):
    """An error inside a list element from config names the real parameter, not a placeholder."""
    from dataclasses import dataclass

    from cyclopts import CycloptsError

    @dataclass
    class Server:
        host: str
        port: int = 80

    app = App(config=Dict({"servers": [element]}), result_action="return_value")

    @app.default
    def main(servers: list[Server]):
        return servers

    with pytest.raises(CycloptsError) as e:
        app([], exit_on_error=False)

    assert expected_name in str(e.value)
    assert "json" not in str(e.value)


@pytest.mark.parametrize(
    "hint, value",
    [
        (int, None),
        (str, None),
        (dict[str, int], {"k": None}),
        (dict[str, str], {"k": None}),
        (list[int], [None]),
    ],
)
def test_config_dict_null_non_nullable(hint, value):
    """A config ``null`` is an error for a type that doesn't allow ``None``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_config_dict_null_non_nullable_dataclass_field():
    """A config ``null`` for a required non-nullable dataclass field is an error."""
    from dataclasses import dataclass

    from cyclopts import CoercionError

    @dataclass
    class Options:
        n: int

    app = App(config=Dict({"x": {"n": None}}), result_action="return_value")

    @app.default
    def main(x: Options):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (int | None, None, None),
        (Any | None, None, None),
        (Any, None, None),
        (dict[str, int | None], {"k": None}, {"k": None}),
        (dict[str, Any | None], {"k": None}, {"k": None}),
        (dict[str, Any], {"k": None}, {"k": None}),
        (list[int | None], [1, None], [1, None]),
        (Any | int, None, None),
        (dict[str, Any | int], {"k": None}, {"k": None}),
        (list[Any], [None], [None]),
        (tuple[Any, ...], [None], (None,)),
    ],
)
def test_config_dict_null_nullable(hint, value, expected):
    """A config ``null`` binds ``None`` when the type allows it."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == expected


@pytest.mark.parametrize("hint", [dict, dict | None, dict[str, Any], dict[str, Any] | None])
def test_config_dict_nested_table_untyped_values(hint):
    """A nested config table binds as a ``dict`` when the values are untyped."""
    config = {"x": {"a": 1, "n": None, "l": [], "b": {"c": 2, "d": {"e": ["f", "g"], "h": {}}}}}
    app = App(config=Dict(config), result_action="return_value")

    @app.default
    def main(*, x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == {"a": "1", "n": None, "l": [], "b": {"c": "2", "d": {"e": ["f", "g"], "h": {}}}}


@pytest.mark.parametrize("hint", [dict, dict | None, dict[str, Any], dict[str, Any] | None, dict[str, Any | None]])
def test_config_dict_untyped_one_element_list(hint):
    """A list with one element stays a list when the values are untyped, like a longer one."""
    config = {"x": {"a": ["b"], "c": [None], "d": {"e": [1]}, "f": [["g"]], "h": "i"}}
    app = App(config=Dict(config), result_action="return_value")

    @app.default
    def main(*, x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == {"a": ["b"], "c": [None], "d": {"e": ["1"]}, "f": ['["g"]'], "h": "i"}


@pytest.mark.parametrize("value", [["a"], ["a", "b"], [None, "a"], [], "a"])
def test_config_list_for_any(value):
    """``Any`` keeps a config list a list, whatever its length."""
    app = App(config=Dict({"x": value, "obj": {"y": value}}), result_action="return_value")

    @dataclass
    class Obj:
        y: Any = None

    @app.default
    def main(*, x: Any, obj: Obj):
        return x, obj.y

    assert app([]) == (value, value)


@pytest.mark.parametrize("hint, type_", [(Any, str), (Any | None, Any)])
def test_config_dict_untyped_list_converter(hint, type_):
    """A converter for an ``Any`` dict value gets each element of a list, and the same type as for a lone value."""

    def converter(type_, tokens):
        return type_, tokens[0].value

    app = App(config=Dict({"x": {"a": ["b"], "c": ["d", "e"], "f": "g"}}), result_action="return_value")

    @app.default
    def main(*, x: dict[str, Annotated[hint, Parameter(converter=converter)]]):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == {"a": [(type_, "b")], "c": [(type_, "d"), (type_, "e")], "f": (type_, "g")}


def test_config_dict_nested_table_str_values():
    """A nested config table does not bind to a ``str`` value."""
    app = App(config=Dict({"x": {"a": {"b": "c"}}}), result_action="return_value")

    @app.default
    def main(*, x: dict[str, str]):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_config_dict_null_annotated_any_validator():
    """A config ``null`` for an ``Annotated[Any, ...]`` dict value still runs its validator."""
    from typing import Annotated

    from cyclopts import Parameter

    validated = []
    app = App(config=Dict({"x": {"k": None}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Annotated[Any, Parameter(validator=lambda _, v: validated.append(v))]]):
        return x

    assert app([]) == {"k": None}
    assert validated == [None]


def test_config_dict_null_none_default(monkeypatch):
    """A config ``null`` for ``x: int = None`` binds the ``None`` default, as when the key is absent."""
    monkeypatch.delitem(sys.modules, "pydantic", raising=False)  # Pydantic rejects the ``None`` default itself.
    app = App(config=Dict({"x": None}), result_action="return_value")

    @app.default
    def main(x: int = None):  # pyright: ignore[reportArgumentType]
        return x

    assert app([], exit_on_error=False) is None


def test_config_dict_null_none_default_dataclass_field(monkeypatch):
    """A config ``null`` for a dataclass field ``n: int = None`` binds the ``None`` default."""
    monkeypatch.delitem(sys.modules, "pydantic", raising=False)

    @dataclass
    class Options:
        n: int = None  # pyright: ignore[reportAssignmentType]

    app = App(config=Dict({"x": {"n": None}}), result_action="return_value")

    @app.default
    def main(x: Options):
        return x

    assert app([], exit_on_error=False) == Options(n=None)  # pyright: ignore[reportArgumentType]


def test_config_dict_null_non_none_default():
    """Only a ``None`` default makes a config ``null`` acceptable for ``x: int``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": None}), result_action="return_value")

    @app.default
    def main(x: int = 5):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize("value", [{"k": None}, {"a": 1, "k": None}])
def test_config_dict_null_keyed_in_optional_dict(value):
    """A keyed ``null`` for a non-nullable value is an error instead of replacing the whole ``dict | None``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: dict[str, int] | None = None):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_config_dict_null_keyed_nullable_in_optional_dict():
    """A keyed ``null`` binds ``None`` under its key when the value type allows it."""
    app = App(config=Dict({"x": {"a": 1, "k": None}}), result_action="return_value")

    @app.default
    def main(x: dict[str, int | None] | None = None):
        return x

    assert app([]) == {"a": 1, "k": None}


def test_config_dict_null_unannotated():
    """A config ``null`` binds ``None`` for an unannotated parameter, like ``Any``."""
    app = App(config=Dict({"x": None}), result_action="return_value")

    @app.default
    def main(x):
        return x

    assert app([]) is None


def test_config_dict_null_any_dataclass_field():
    """A config ``null`` binds ``None`` for an ``Any`` dataclass field."""
    from dataclasses import dataclass

    @dataclass
    class Options:
        a: Any

    app = App(config=Dict({"x": {"a": None}}), result_action="return_value")

    @app.default
    def main(x: Options):
        return x

    assert app([]) == Options(a=None)


def test_config_dict_null_unannotated_typed_default():
    """An unannotated parameter is typed by its default, so ``null`` errors for ``x=0`` like for ``x: int = 0``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": None}), result_action="return_value")

    @app.default
    def main(x=0):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_config_dict_null_any_typed_default():
    """``x: Any = 5`` is typed by its default (see rules.rst), so ``null`` errors like for ``x: int = 5``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": None}), result_action="return_value")

    @app.default
    def main(x: Any = 5):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@dataclass
class _NullFirstStr:
    first: str
    n: int = 0


@pytest.mark.parametrize(
    "hint, value",
    [
        (dict[str, _NullFirstStr], {"k": None}),
        (list[_NullFirstStr], [None]),
        (_NullFirstStr, None),
    ],
)
def test_config_dict_null_non_nullable_class(hint, value):
    """A config ``null`` for a non-nullable class is an error instead of constructing it from an empty value."""
    from cyclopts import CycloptsError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    with pytest.raises(CycloptsError):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (dict[str, _NullFirstStr | None], {"k": None}, {"k": None}),
        (_NullFirstStr | None, None, None),
        (_NullFirstStr | Literal[None], None, None),
        (Literal[None] | _NullFirstStr, None, None),
        (_NullFirstStr | Literal["null-first-str", None], None, None),
        (dict[str, _NullFirstStr | Literal[None]], {"k": None}, {"k": None}),
    ],
)
def test_config_dict_null_optional_class(hint, value, expected):
    """A config ``null`` for an optional class binds ``None`` instead of an instance or a missing-field error."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == expected


@pytest.mark.parametrize(
    "hint, value",
    [
        (Any, []),
        (Any, {}),
        (Any | None, []),
        (dict[str, Any], {"k": []}),
        (dict[str, Any], {"k": {}}),
    ],
)
def test_config_dict_empty_container_any(hint, value):
    """An empty container binds as-is for ``Any``."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == value


@pytest.mark.parametrize("value", [[], {}])
def test_config_dict_empty_container_unannotated(value):
    """An empty container binds as-is for an unannotated parameter, like ``Any``."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x):
        return x

    assert app([]) == value


@pytest.mark.parametrize("value", [[], {}])
def test_config_dict_empty_container_unannotated_typed_default(value):
    """An unannotated parameter is typed by its default, so an empty container errors for ``x=0``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x=0):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize("value", [[], {}])
def test_config_dict_empty_container_any_typed_default(value):
    """``x: Any = 5`` is typed by its default (see rules.rst), so an empty container errors like for ``x: int = 5``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: Any = 5):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize("value", [[], {}])
def test_config_dict_empty_container_any_none_default(value):
    """``x: Any = None`` takes any value, so an empty container binds as-is."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: Any = None):
        return x

    assert app([]) == value


@pytest.mark.parametrize("value", [[], {}])
def test_config_dict_empty_container_any_value_validator(value):
    """An empty container for an ``Annotated[Any, ...]`` dict value still runs that value's validator."""
    validated = []

    def validator(type_, v):
        validated.append(v)

    app = App(config=Dict({"x": {"k": value}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Annotated[Any, Parameter(validator=validator)]]):
        return x

    assert app([]) == {"k": value}
    assert validated == [value]


@pytest.mark.parametrize("value", [[], {}])
def test_config_dict_empty_container_any_converter(value):
    """A ``converter`` on an ``Any`` parameter still receives an empty container."""

    def converter(type_, tokens):
        return "converted"

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: Annotated[Any, Parameter(converter=converter)] = None):
        return x

    assert app([]) == "converted"


def test_config_dict_value_container_validator():
    """A ``Parameter`` validator on a dict's container value type runs for that value."""
    validated = []

    def reject_empty(type_, value):
        validated.append(value)
        if not value:
            raise ValueError("must not be empty")

    app = App(config=Dict({"x": {"k": [1]}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Annotated[list[int], Parameter(validator=reject_empty)]]):
        return x

    assert app([]) == {"k": [1]}
    assert validated == [[1]]


def test_config_dict_value_container_validator_rejects_empty():
    """A dict value's container validator also runs for an empty container value."""
    from cyclopts import ValidationError

    def reject_empty(type_, value):
        if not value:
            raise ValueError("must not be empty")

    app = App(config=Dict({"x": {"k": []}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Annotated[list[int], Parameter(validator=reject_empty)]]):
        return x

    with pytest.raises(ValidationError):
        app([], exit_on_error=False)


def test_config_dict_value_container_converter():
    """A ``Parameter`` converter on a dict's container value type converts that value."""

    def double(type_, tokens):
        return [2 * int(t.value) for t in tokens]

    app = App(config=Dict({"x": {"k": [1, 2]}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Annotated[list[int], Parameter(converter=double)]]):
        return x

    assert app([]) == {"k": [2, 4]}


def test_config_dict_value_dict_validator():
    """A ``Parameter`` validator on a nested dict value type runs for that value."""
    validated = []

    def validator(type_, value):
        validated.append(value)

    app = App(config=Dict({"x": {"k": {"a": 1}}}), result_action="return_value")

    @app.default
    def main(x: dict[str, Annotated[dict[str, int], Parameter(validator=validator)]]):
        return x

    assert app([]) == {"k": {"a": 1}}
    assert validated == [{"a": 1}]


def _kwargs_unannotated(**kwargs):
    return kwargs


def _kwargs_any(**kwargs: Any):
    return kwargs


@pytest.mark.parametrize("main", [_kwargs_unannotated, _kwargs_any])
@pytest.mark.parametrize("value", [[], {}, None])
def test_config_dict_kwargs_any_passthrough(main, value):
    """``**kwargs`` values take any value like ``Any``: empty containers and ``null`` bind as-is."""
    app = App(config=Dict({"k": value}), result_action="return_value")
    app.default(main)

    assert app([]) == {"k": value}


@pytest.mark.parametrize(
    "hint, value",
    [
        (int, [1]),
        (int, [1, 2]),
        (str, ["a"]),
        (bool, [True]),
        (int | None, [1]),
        (dict[str, int], {"k": [1]}),
        (dict[str, int], {"k": [1, 2]}),
        (dict[str, dict[str, int]], {"k": {"j": [1]}}),
    ],
)
def test_config_dict_array_for_scalar(hint, value):
    """A config array for a scalar type is an error instead of binding its first element or a list."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def test_config_dict_array_for_scalar_dataclass_field():
    """A config array for a scalar dataclass field is an error."""
    from dataclasses import dataclass

    from cyclopts import CoercionError

    @dataclass
    class Options:
        n: int

    app = App(config=Dict({"x": {"n": [1]}}), result_action="return_value")

    @app.default
    def main(x: Options):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (list[int], [1, 2], [1, 2]),
        (tuple[int], [1], (1,)),
        (tuple[int, int], [1, 2], (1, 2)),
        (int | list[int], [1, 2], [1, 2]),
        (dict[str, list[int]], {"k": [1, 2]}, {"k": [1, 2]}),
        (dict[str, int | list[int]], {"k": [1, 2]}, {"k": [1, 2]}),
        (Any, [1, 2], ["1", "2"]),
        (dict[str, Any], {"k": [1, 2]}, {"k": ["1", "2"]}),
    ],
)
def test_config_dict_array_for_sequence(hint, value, expected):
    """A config array still binds for types that take a sequence (and for ``Any``)."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == expected


@pytest.mark.parametrize("main", [_kwargs_unannotated, _kwargs_any])
def test_config_dict_array_for_kwargs_any(main):
    """A config array binds for ``**kwargs`` values, which take any value like ``Any``."""
    app = App(config=Dict({"k": [1, 2]}), result_action="return_value")
    app.default(main)

    assert app([]) == {"k": ["1", "2"]}


def test_config_dict_array_for_unannotated():
    """A config array binds for an unannotated parameter, like ``Any``."""
    app = App(config=Dict({"x": [1, 2]}), result_action="return_value")

    @app.default
    def main(x=None):
        return x

    assert app([]) == ["1", "2"]


@pytest.mark.parametrize("value", [[1], [1, 2]])
def test_config_dict_array_for_any_typed_default(value):
    """``x: Any = 5`` is typed by its default (see rules.rst), so an array errors like for ``x: int = 5``."""
    from cyclopts import CoercionError

    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: Any = 5):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (dict, {"k": [1, 2]}, {"k": ["1", "2"]}),
        (typing.Dict, {"k": [1, 2]}, {"k": ["1", "2"]}),  # noqa: UP006
        (dict | None, {"k": [1, 2]}, {"k": ["1", "2"]}),
        (dict[str, dict], {"a": {"b": [1, 2]}}, {"a": {"b": ["1", "2"]}}),
    ],
)
def test_config_dict_array_for_bare_dict_value(hint, value, expected):
    """A config array binds for a bare ``dict`` value, like ``dict[str, Any]``."""
    app = App(config=Dict({"x": value}), result_action="return_value")

    @app.default
    def main(x: hint):  # pyright: ignore[reportInvalidTypeForm]
        return x

    assert app([]) == expected


def test_config_dict_array_for_scalar_with_converter():
    """A converter doesn't make a single-value type take a config array."""
    from cyclopts import CoercionError

    def converter(type_, tokens):
        return ",".join(t.value for t in tokens)

    app = App(config=Dict({"x": ["a", "b"]}), result_action="return_value")

    @app.default
    def main(x: Annotated[str, Parameter(converter=converter)] = ""):
        return x

    with pytest.raises(CoercionError):
        app([], exit_on_error=False)


def _join_tokens(type_, tokens):
    return "+".join(t.value for t in tokens)


def test_config_dict_array_for_n_tokens_parameter():
    """A config array binds for a parameter whose own ``Parameter(n_tokens=...)`` takes several tokens."""
    app = App(config=Dict({"x": ["p", "q"]}), result_action="return_value")

    @app.default
    def main(x: Annotated[str, Parameter(n_tokens=2, converter=_join_tokens)] = ""):
        return x

    assert app([], exit_on_error=False) == "p+q"


def test_config_dict_array_for_n_tokens_kwargs():
    """A config array binds for ``**kwargs`` values whose ``Parameter(n_tokens=...)`` takes several tokens."""
    app = App(config=Dict({"k": ["p", "q"]}), result_action="return_value")

    @app.default
    def main(**kwargs: Annotated[str, Parameter(n_tokens=2, converter=_join_tokens)]):
        return kwargs

    assert app([], exit_on_error=False) == {"k": "p+q"}


@pytest.mark.parametrize(
    "config, expected",
    [
        ({"no-flag": True}, (False, ["a"])),
        ({"no_flag": True}, (False, ["a"])),
        ({"no-flag": "yes"}, (False, ["a"])),
        ({"no-flag": False}, (True, ["a"])),
        ({"empty-items": True}, (True, [])),
        ({"empty-items": False}, (True, ["a"])),
    ],
)
def test_config_dict_negative_name(config, expected):
    """A negative name's value has the same meaning as on the CLI, e.g. ``--no-flag=true``."""
    app = App(config=Dict(config), result_action="return_value")

    @app.default
    def main(*, flag: bool = True, items: list[str] = ["a"]):  # noqa: B006
        return flag, items

    ((key, value),) = config.items()
    assert app([], exit_on_error=False) == expected
    assert app([f"--{key}={value}"], exit_on_error=False) == expected


def test_config_dict_custom_negative_name():
    app = App(config=Dict({"quiet": True}), result_action="return_value")

    @app.default
    def main(*, verbose: Annotated[bool, Parameter(negative="--quiet")] = True):
        return verbose

    assert app([], exit_on_error=False) is False
    assert app(["--verbose"], exit_on_error=False) is True


def test_config_dict_negative_name_invalid_value():
    app = App(config=Dict({"no-flag": "maybe"}), result_action="return_value")

    @app.default
    def main(*, flag: bool = True):
        return flag

    with pytest.raises(CoercionError) as e:
        app([], exit_on_error=False, print_error=False)
    assert str(e.value) == 'Invalid value for [no-flag] from dict: unable to convert "maybe" into bool.'


@dataclass
class _Versions:
    versions: dict[str, str]


@pytest.mark.parametrize(
    "hint, value, expected",
    [
        (dict[str, str], {"3.11": "a"}, {"3.11": "a"}),
        (dict[str, dict[str, int]], {"3.11": {"k": 1}}, {"3.11": {"k": 1}}),
        (dict[str, list[int]], {"3.11": [1, 2]}, {"3.11": [1, 2]}),
        (_Versions, {"versions": {"3.11": "a"}}, _Versions({"3.11": "a"})),
    ],
)
def test_config_dict_key_with_dot(hint, value, expected):
    """A "." inside a dictionary key of a config is part of the key."""
    app = App(config=Dict({"v": value}), result_action="return_value")

    @app.default
    def main(v: hint):  # pyright: ignore[reportInvalidTypeForm]
        return v

    assert app([], exit_on_error=False) == expected


def test_json_dataclass_dict_key_with_dot():
    """A "." inside a dictionary key of a CLI JSON object is part of the key."""
    app = App(result_action="return_value")

    @app.default
    def main(v: _Versions):
        return v

    assert app(["--v", '{"versions": {"3.11": "a"}}'], exit_on_error=False) == _Versions({"3.11": "a"})


@dataclass
class _Point:
    x: int = 0
    y: int = 0


@dataclass
class _RequiredPoint:
    x: int
    y: int


@pytest.mark.parametrize("hint", [_Point, _Point | None, _Point | int, _RequiredPoint])
def test_config_dict_array_builds_one_dataclass(app, hint):
    """An array is one dataclass, like positional CLI values, not one per element."""
    app.config = Dict({"point": [1, 2]})

    @app.default
    def main(point: hint = None):  # pyright: ignore[reportInvalidTypeForm]
        return point

    result = app([], exit_on_error=False)
    assert (result.x, result.y) == (1, 2)


@pytest.mark.parametrize("hint", [_Point, _RequiredPoint])
def test_config_dict_array_too_long_for_dataclass(app, hint):
    app.config = Dict({"point": [1, 2, 3]})

    @app.default
    def main(point: hint = None):  # pyright: ignore[reportInvalidTypeForm]
        pass

    with pytest.raises(CoercionError, match=r"\[point\]: Incorrect number of values for .*: expected 2 but got 3"):
        app([], exit_on_error=False)


def test_config_dict_array_builds_one_dataclass_per_dict_value(app):
    app.config = Dict({"points": {"a": [1, 2]}})

    @app.default
    def main(points: dict[str, _Point]):
        return points

    assert app([], exit_on_error=False) == {"a": _Point(1, 2)}


def test_config_dict_of_pydantic_models_nested_tuple():
    """The fields of a model below a dict key get whole config elements."""
    pydantic = pytest.importorskip("pydantic")

    class Shape(pydantic.BaseModel):
        segment: tuple[tuple[int, int], int]

    app = App(config=Dict({"shapes": {"x": {"segment": [[1, 2], 3]}}}), result_action="return_value")

    @app.default
    def main(*, shapes: dict[str, Shape]):
        return shapes

    assert app([]) == {"x": Shape(segment=((1, 2), 3))}


def test_config_dict_mapping_for_tuple_value():
    app = App(config=Dict({"boxes": {"a": {"x": 1, "y": 2}}}), result_action="return_value")

    @app.default
    def main(*, boxes: dict[str, tuple[tuple[int, int], int]]):
        return boxes

    with pytest.raises(CoercionError):
        app([], exit_on_error=False, print_error=False)
