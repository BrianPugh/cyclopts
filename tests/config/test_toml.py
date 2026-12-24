from pathlib import Path
from textwrap import dedent
from typing import Annotated

import pytest

from cyclopts import App, CycloptsError, Parameter
from cyclopts.config import Toml


def test_config_toml(tmp_path):
    fn = tmp_path / "test.toml"
    fn.write_text(
        dedent(
            """\
            [foo]
            key1 = "foo1"
            key2 = "foo2"

            [foo.function1]
            key1 = "bar1"
            key2 = "bar2"
            """
        )
    )
    config = Toml(fn)
    assert config.config == {
        "foo": {
            "key1": "foo1",
            "key2": "foo2",
            "function1": {
                "key1": "bar1",
                "key2": "bar2",
            },
        }
    }


@pytest.fixture
def config_path(tmp_path):
    """Path to JSON configuration file in tmp_path"""
    return tmp_path / "config.toml"  # same name that was provided to cyclopts.config.Json


def test_duplicate_config_toml_with_meta(config_path):
    config_path.write_text(
        dedent(
            """\
            [this-test]
            name = "Alice"
            """
        )
    )
    app = App(
        config=(
            Toml("config.toml", root_keys=("this-test",)),
            Toml("config.toml", root_keys=("this-test",)),  # Duplicate configs should still work.
        ),
        result_action="return_value",
    )

    @app.meta.default
    def meta(
        *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    ):
        return app(tokens, exit_on_error=False)

    @app.default
    def main(name: str):
        return name

    assert app.meta([], exit_on_error=False) == "Alice"


def test_config_toml_path_is_directory(tmp_path):
    """An unreadable config path raises a CycloptsError, not a TypeError from message building."""
    path = tmp_path / "config.toml"
    path.mkdir()
    app = App(config=Toml(path))

    @app.default
    def default(foo: str = "bar"):
        pass

    with pytest.raises(CycloptsError) as e:
        app([], exit_on_error=False)
    assert str(e.value).startswith(("IsADirectoryError: ", "PermissionError: "))


def test_config_toml_permission_error(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text('foo = "baz"\n')

    def raise_permission_error(*args, **kwargs):
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(Path, "open", raise_permission_error)
    with pytest.raises(CycloptsError) as e:
        _ = Toml(path).config
    assert str(e.value) == f"PermissionError: [Errno 13] Permission denied: {str(path)!r}"


def test_config_toml_quoted_key_with_dot(tmp_path):
    """A quoted TOML key containing a "." is one dictionary key."""
    fn = tmp_path / "test.toml"
    fn.write_text('[versions]\n"3.11" = "a"\n')

    app = App(config=Toml(fn), result_action="return_value")

    @app.default
    def main(versions: dict[str, str]):
        return versions

    assert app([], exit_on_error=False) == {"3.11": "a"}
